```go
package main

import (
	"crypto/rand"
	"crypto/sha256"
	"database/sql"
	"encoding/hex"
	"encoding/json"
	"io"
	"log"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"runtime/debug"
	"slices"
	"strconv"
	"strings"
	"time"
	"unicode/utf8"

	"golang.org/x/crypto/bcrypt"
	_ "modernc.org/sqlite"
)

const schema = `
CREATE TABLE IF NOT EXISTS people (
	id INTEGER PRIMARY KEY,
	username TEXT NOT NULL UNIQUE,
	password TEXT NOT NULL,
	role TEXT NOT NULL,
	skills TEXT NOT NULL,
	active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS tokens (
	hash TEXT PRIMARY KEY,
	person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS shifts (
	id INTEGER PRIMARY KEY,
	starts_at TEXT NOT NULL,
	ends_at TEXT NOT NULL,
	skill TEXT NOT NULL,
	places INTEGER NOT NULL,
	published INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS assignments (
	shift_id INTEGER NOT NULL REFERENCES shifts(id) ON DELETE CASCADE,
	person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
	PRIMARY KEY (shift_id, person_id)
);
CREATE TABLE IF NOT EXISTS offers (
	id INTEGER PRIMARY KEY,
	shift_id INTEGER NOT NULL REFERENCES shifts(id) ON DELETE CASCADE,
	maker_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
	to_id INTEGER REFERENCES people(id) ON DELETE CASCADE,
	status TEXT NOT NULL
);`

const (
	timeLayout = "2006-01-02T15:04"
	dayLayout  = "2006-01-02"
	restGap    = 8 * time.Hour
	maxWeek    = 40.0
	anyone     = ""
	authed     = "any"
	shiftCols  = "id, starts_at, ends_at, skill, places, published"
)

var skillNames = []string{"bar", "kitchen", "till"}
var usernamePattern = regexp.MustCompile(`^[A-Za-z0-9]{3,30}$`)

var db *sql.DB
var dummyHash string

// --- errors and helpers

type Error struct {
	Status  int    `json:"-"`
	Message string `json:"error"`
}

func require(ok bool, status int, message string) {
	if !ok {
		panic(Error{status, message})
	}
}

func check(err error) {
	if err != nil {
		panic(err)
	}
}

func must[T any](v T, err error) T {
	check(err)
	return v
}

func sha(s string) string {
	h := sha256.Sum256([]byte(s))
	return hex.EncodeToString(h[:])
}

// bcrypt refuses over 72 bytes, hence sha.
func hash(password string) string {
	return string(must(bcrypt.GenerateFromPassword([]byte(sha(password)), bcrypt.DefaultCost)))
}

func length(s string, lo, hi int) bool {
	n := utf8.RuneCountInString(s)
	return lo <= n && n <= hi
}

func validSkill(s string) bool { return slices.Contains(skillNames, s) }

func normalizeSkills(in []string) []string {
	out := []string{}
	for _, s := range in {
		require(validSkill(s), 400, "skills: bar, kitchen or till")
		if !slices.Contains(out, s) {
			out = append(out, s)
		}
	}
	slices.Sort(out)
	return out
}

func splitSkills(s string) []string {
	if s == "" {
		return []string{}
	}
	return strings.Split(s, ",")
}

func parseTime(s string) (time.Time, bool) {
	t, err := time.Parse(timeLayout, s)
	return t, err == nil && t.Format(timeLayout) == s
}

func parseDay(s string) (time.Time, bool) {
	t, err := time.Parse(dayLayout, s)
	return t, err == nil && t.Format(dayLayout) == s
}

// mondayOf returns Monday 00:00 of the week containing t.
func mondayOf(t time.Time) time.Time {
	y, m, d := t.Date()
	off := (int(t.Weekday()) + 6) % 7
	return time.Date(y, m, d-off, 0, 0, 0, 0, time.UTC)
}

func writeJSON(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	json.NewEncoder(w).Encode(v)
}

// --- request context

type Person struct {
	ID       int64    `json:"id"`
	Username string   `json:"username"`
	Role     string   `json:"role"`
	Skills   []string `json:"skills"`
	Active   bool     `json:"active"`
}

type Shift struct {
	ID        int64    `json:"id"`
	Start     string   `json:"start"`
	End       string   `json:"end"`
	Skill     string   `json:"skill"`
	Places    int      `json:"places"`
	Published bool     `json:"published"`
	People    []string `json:"people"`
}

func (s Shift) span() (time.Time, time.Time) {
	a, _ := parseTime(s.Start)
	b, _ := parseTime(s.End)
	return a, b
}

type Offer struct {
	ID      int64   `json:"id"`
	ShiftID int64   `json:"shift_id"`
	From    string  `json:"from"`
	To      *string `json:"to"`
	Status  string  `json:"status"`
	maker   int64
	toID    sql.NullInt64
}

func (o Offer) visibleTo(p Person) bool {
	return o.maker == p.ID || !o.toID.Valid || o.toID.Int64 == p.ID
}

type span struct{ start, end time.Time }

type Req struct {
	r     *http.Request
	tx    *sql.Tx
	raw   []byte
	me    Person
	token string
}

func (c *Req) read(v any) {
	require(json.Unmarshal(c.raw, v) == nil, 400, "invalid JSON or wrong type")
}

func (c *Req) id(name string) int64 {
	n, err := strconv.ParseInt(c.r.PathValue(name), 10, 64)
	require(err == nil, 404, "not found")
	return n
}

func (c *Req) flag(name string) bool {
	switch v := c.r.URL.Query().Get(name); v {
	case "", "false":
		return false
	case "true":
		return true
	default:
		panic(Error{400, name + ": true or false"})
	}
}

func (c *Req) exec(q string, args ...any) {
	_, err := c.tx.Exec(q, args...)
	check(err)
}

func (c *Req) insert(q string, args ...any) int64 {
	res, err := c.tx.Exec(q, args...)
	check(err)
	id, err := res.LastInsertId()
	check(err)
	return id
}

func (c *Req) count(q string, args ...any) int {
	var n int
	check(c.tx.QueryRow(q, args...).Scan(&n))
	return n
}

func (c *Req) authenticate() {
	token, ok := strings.CutPrefix(c.r.Header.Get("Authorization"), "Bearer ")
	require(ok && token != "", 401, "log in first")
	c.token = sha(token)
	var p Person
	var skills string
	err := c.tx.QueryRow(`SELECT p.id, p.username, p.role, p.skills FROM tokens t
		JOIN people p ON p.id = t.person_id WHERE t.hash = ? AND p.active = 1`, c.token).
		Scan(&p.ID, &p.Username, &p.Role, &skills)
	require(err != sql.ErrNoRows, 401, "log in first")
	check(err)
	p.Skills = splitSkills(skills)
	p.Active = true
	c.me = p
}

func (c *Req) queryPeople(q string, args ...any) []Person {
	rows, err := c.tx.Query(q, args...)
	check(err)
	defer rows.Close()
	out := []Person{}
	for rows.Next() {
		var p Person
		var skills string
		var active int
		check(rows.Scan(&p.ID, &p.Username, &p.Role, &skills, &active))
		p.Skills = splitSkills(skills)
		p.Active = active == 1
		out = append(out, p)
	}
	check(rows.Err())
	return out
}

func (c *Req) person(id int64) Person {
	ps := c.queryPeople("SELECT id, username, role, skills, active FROM people WHERE id = ?", id)
	require(len(ps) == 1, 404, "not found")
	return ps[0]
}

func (c *Req) attendees(shift int64) []string {
	rows, err := c.tx.Query(`SELECT p.username FROM assignments a
		JOIN people p ON p.id = a.person_id WHERE a.shift_id = ? ORDER BY p.username`, shift)
	check(err)
	defer rows.Close()
	names := []string{}
	for rows.Next() {
		var n string
		check(rows.Scan(&n))
		names = append(names, n)
	}
	check(rows.Err())
	return names
}

func (c *Req) queryShifts(q string, args ...any) []Shift {
	rows, err := c.tx.Query(q, args...)
	check(err)
	out := []Shift{}
	for rows.Next() {
		var s Shift
		var pub int
		check(rows.Scan(&s.ID, &s.Start, &s.End, &s.Skill, &s.Places, &pub))
		s.Published = pub == 1
		out = append(out, s)
	}
	check(rows.Err())
	rows.Close()
	for i := range out {
		out[i].People = c.attendees(out[i].ID)
	}
	return out
}

func (c *Req) shift(id int64) Shift {
	s := c.queryShifts("SELECT "+shiftCols+" FROM shifts WHERE id = ?", id)
	require(len(s) == 1, 404, "not found")
	return s[0]
}

// visibleShift: employees do not see unpublished shifts.
func (c *Req) visibleShift(id int64) Shift {
	s := c.shift(id)
	require(s.Published || c.me.Role == "manager", 404, "not found")
	return s
}

func (c *Req) offer(id int64) Offer {
	var o Offer
	var to sql.NullString
	err := c.tx.QueryRow(`SELECT o.id, o.shift_id, o.maker_id, m.username, o.to_id, t.username, o.status
		FROM offers o JOIN people m ON m.id = o.maker_id
		LEFT JOIN people t ON t.id = o.to_id WHERE o.id = ?`, id).
		Scan(&o.ID, &o.ShiftID, &o.maker, &o.From, &o.toID, &to, &o.Status)
	require(err != sql.ErrNoRows, 404, "not found")
	check(err)
	if to.Valid {
		name := to.String
		o.To = &name
	}
	return o
}

func (c *Req) spans(person int64, lo, hi string) []span {
	q := `SELECT s.starts_at, s.ends_at FROM shifts s
		JOIN assignments a ON a.shift_id = s.id WHERE a.person_id = ?`
	args := []any{person}
	if lo != "" {
		q += " AND s.starts_at >= ? AND s.starts_at < ?"
		args = append(args, lo, hi)
	}
	rows, err := c.tx.Query(q, args...)
	check(err)
	defer rows.Close()
	var out []span
	for rows.Next() {
		var a, b string
		check(rows.Scan(&a, &b))
		s, _ := parseTime(a)
		e, _ := parseTime(b)
		out = append(out, span{s, e})
	}
	check(rows.Err())
	return out
}

// checkRules enforces 8 hours rest between shifts and at most 40 hours per week.
func (c *Req) checkRules(person int64, s Shift) {
	start, end := s.span()
	for _, o := range c.spans(person, "", "") {
		require(!(start.Before(o.end.Add(restGap)) && o.start.Before(end.Add(restGap))),
			409, "fewer than 8 hours between two shifts")
	}
	mon := mondayOf(start)
	total := end.Sub(start).Hours()
	for _, o := range c.spans(person, mon.Format(timeLayout), mon.AddDate(0, 0, 7).Format(timeLayout)) {
		total += o.end.Sub(o.start).Hours()
	}
	require(total <= maxWeek, 409, "more than 40 hours in a week")
}

// enlist puts a person into a shift under the rules for taking a shift.
func (c *Req) enlist(p Person, s Shift) {
	require(slices.Contains(p.Skills, s.Skill), 403, "you lack the skill "+s.Skill)
	require(c.count("SELECT count(*) FROM assignments WHERE shift_id = ? AND person_id = ?", s.ID, p.ID) == 0,
		409, "you are already in this shift")
	require(c.count("SELECT count(*) FROM assignments WHERE shift_id = ?", s.ID) < s.Places,
		409, "no place is free")
	c.checkRules(p.ID, s)
	c.exec("INSERT INTO assignments (shift_id, person_id) VALUES (?, ?)", s.ID, p.ID)
}

// --- handler plumbing

func handle(pattern, role string, f func(c *Req) (int, any)) {
	http.HandleFunc(pattern, func(w http.ResponseWriter, r *http.Request) {
		defer func() {
			e := recover()
			if e == nil {
				return
			}
			if err, ok := e.(Error); ok {
				writeJSON(w, err.Status, err)
				return
			}
			log.Printf("%s %s: %v\n%s", r.Method, r.URL.Path, e, debug.Stack())
			writeJSON(w, http.StatusInternalServerError, Error{500, "internal error"})
		}()
		raw, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 1<<20))
		if err != nil {
			io.CopyN(io.Discard, r.Body, 32<<20)
			panic(Error{413, "body over 1 MB"})
		}
		tx, err := db.BeginTx(r.Context(), nil)
		check(err)
		defer tx.Rollback()
		c := &Req{r: r, tx: tx, raw: raw}
		if role != anyone {
			c.authenticate()
			require(role == authed || c.me.Role == role, 403, "your role may not do this")
		}
		status, out := f(c)
		check(tx.Commit())
		if status == http.StatusNoContent {
			w.WriteHeader(status)
			return
		}
		writeJSON(w, status, out)
	})
}

// --- people and login

func login(c *Req) (int, any) {
	var in struct{ Username, Password *string }
	c.read(&in)
	require(in.Username != nil && in.Password != nil, 400, "username and password are required")
	var id int64
	var role, stored string
	var active int
	err := c.tx.QueryRow("SELECT id, role, password, active FROM people WHERE username = ?", *in.Username).
		Scan(&id, &role, &stored, &active)
	if err != nil && err != sql.ErrNoRows {
		panic(err)
	}
	if err == sql.ErrNoRows {
		stored = dummyHash
	}
	matches := bcrypt.CompareHashAndPassword([]byte(stored), []byte(sha(*in.Password))) == nil
	require(matches && err == nil && active == 1, 401, "wrong username or password")
	token := rand.Text()
	c.exec("INSERT INTO tokens (hash, person_id) VALUES (?, ?)", sha(token), id)
	return 200, map[string]any{"token": token, "role": role}
}

func logout(c *Req) (int, any) {
	c.exec("DELETE FROM tokens WHERE hash = ?", c.token)
	return 204, nil
}

func createPerson(c *Req) (int, any) {
	var in struct {
		Username, Password, Role *string
		// RawMessage keeps "null" distinguishable from a missing field.
		Skills json.RawMessage
	}
	c.read(&in)
	require(in.Username != nil && in.Password != nil && in.Role != nil, 400,
		"username, password and role are required")
	require(usernamePattern.MatchString(*in.Username), 400, "username: 3-30 letters or digits")
	require(length(*in.Password, 8, 100), 400, "password: 8-100 characters")
	require(*in.Role == "manager" || *in.Role == "employee", 400, "role: manager or employee")
	var skillList []string
	if in.Skills != nil {
		require(string(in.Skills) != "null", 400, "skills: a list, not null")
		require(json.Unmarshal(in.Skills, &skillList) == nil, 400, "skills: a list of skill names")
	}
	skills := normalizeSkills(skillList)
	require(c.count("SELECT count(*) FROM people WHERE username = ?", *in.Username) == 0,
		409, "username is taken")
	id := c.insert("INSERT INTO people (username, password, role, skills, active) VALUES (?, ?, ?, ?, 1)",
		*in.Username, hash(*in.Password), *in.Role, strings.Join(skills, ","))
	return 201, c.person(id)
}

func listPeople(c *Req) (int, any) {
	return 200, c.queryPeople("SELECT id, username, role, skills, active FROM people ORDER BY username")
}

func patchPerson(c *Req) (int, any) {
	id := c.id("id")
	var in struct{ Active *bool }
	c.read(&in)
	require(in.Active != nil, 400, "active: true or false")
	p := c.person(id)
	if *in.Active == p.Active {
		return 200, p
	}
	if *in.Active {
		c.exec("UPDATE people SET active = 1 WHERE id = ?", id)
	} else {
		if p.Role == "manager" {
			require(c.count("SELECT count(*) FROM people WHERE role = 'manager' AND active = 1 AND id <> ?", id) > 0,
				409, "the last active manager cannot be deactivated")
		}
		c.exec("UPDATE people SET active = 0 WHERE id = ?", id)
		c.exec("DELETE FROM assignments WHERE person_id = ?", id)
		c.exec("DELETE FROM offers WHERE status = 'open' AND (maker_id = ? OR to_id = ?)", id, id)
		c.exec("DELETE FROM tokens WHERE person_id = ?", id)
	}
	return 200, c.person(id)
}

// --- shifts

func createShift(c *Req) (int, any) {
	var in struct {
		Start, End, Skill *string
		Places            *int
	}
	c.read(&in)
	require(in.Start != nil && in.End != nil && in.Skill != nil && in.Places != nil, 400,
		"start, end, skill and places are required")
	start, ok1 := parseTime(*in.Start)
	end, ok2 := parseTime(*in.End)
	require(ok1 && ok2, 400, "start and end look like 2031-05-20T09:30")
	require(start.Minute()%15 == 0 && end.Minute()%15 == 0, 400, "start and end: full quarters of an hour")
	d := end.Sub(start)
	require(d >= time.Hour && d <= 12*time.Hour, 400, "a shift lasts 1 to 12 hours")
	require(validSkill(*in.Skill), 400, "skill: bar, kitchen or till")
	require(*in.Places >= 1 && *in.Places <= 20, 400, "places: 1 to 20")
	id := c.insert("INSERT INTO shifts (starts_at, ends_at, skill, places, published) VALUES (?, ?, ?, ?, 0)",
		*in.Start, *in.End, *in.Skill, *in.Places)
	return 201, c.shift(id)
}

func listShifts(c *Req) (int, any) {
	q := c.r.URL.Query()
	var conds []string
	var args []any
	if c.me.Role != "manager" {
		conds = append(conds, "published = 1")
	}
	if v := q.Get("from"); v != "" {
		_, ok := parseDay(v)
		require(ok, 400, "from: a day like 2031-05-20")
		conds = append(conds, "substr(starts_at, 1, 10) >= ?")
		args = append(args, v)
	}
	if v := q.Get("to"); v != "" {
		_, ok := parseDay(v)
		require(ok, 400, "to: a day like 2031-05-20")
		conds = append(conds, "substr(starts_at, 1, 10) <= ?")
		args = append(args, v)
	}
	if v := q.Get("skill"); v != "" {
		require(validSkill(v), 400, "skill: bar, kitchen or till")
		conds = append(conds, "skill = ?")
		args = append(args, v)
	}
	if c.flag("free") {
		conds = append(conds, "places > (SELECT count(*) FROM assignments a WHERE a.shift_id = shifts.id)")
	}
	if c.flag("mine") {
		conds = append(conds, "EXISTS (SELECT 1 FROM assignments a WHERE a.shift_id = shifts.id AND a.person_id = ?)")
		args = append(args, c.me.ID)
	}
	order := "starts_at, id"
	switch q.Get("sort") {
	case "", "start":
	case "-start":
		order = "starts_at DESC, id DESC"
	default:
		panic(Error{400, "sort: start or -start"})
	}
	query := "SELECT " + shiftCols + " FROM shifts"
	if len(conds) > 0 {
		query += " WHERE " + strings.Join(conds, " AND ")
	}
	query += " ORDER BY " + order
	return 200, c.queryShifts(query, args...)
}

func getShift(c *Req) (int, any) {
	return 200, c.visibleShift(c.id("id"))
}

func publish(c *Req) (int, any) {
	s := c.shift(c.id("id"))
	c.exec("UPDATE shifts SET published = 1 WHERE id = ?", s.ID)
	s.Published = true
	return 200, s
}

func deleteShift(c *Req) (int, any) {
	s := c.shift(c.id("id"))
	c.exec("DELETE FROM offers WHERE shift_id = ?", s.ID)
	c.exec("DELETE FROM assignments WHERE shift_id = ?", s.ID)
	c.exec("DELETE FROM shifts WHERE id = ?", s.ID)
	return 204, nil
}

func take(c *Req) (int, any) {
	s := c.visibleShift(c.id("id"))
	c.enlist(c.me, s)
	return 200, c.shift(s.ID)
}

type hoursOut struct {
	Username string  `json:"username"`
	Shifts   int     `json:"shifts"`
	Hours    float64 `json:"hours"`
}

func hours(c *Req) (int, any) {
	day, ok := parseDay(c.r.URL.Query().Get("week"))
	require(ok, 400, "week: a day like 2031-05-20")
	mon := mondayOf(day)
	lo := mon.Format(timeLayout)
	hi := mon.AddDate(0, 0, 7).Format(timeLayout)
	people := c.queryPeople("SELECT id, username, role, skills, active FROM people WHERE role = 'employee' AND active = 1 ORDER BY username")
	out := []hoursOut{}
	for _, p := range people {
		var h float64
		sp := c.spans(p.ID, lo, hi)
		for _, x := range sp {
			h += x.end.Sub(x.start).Hours()
		}
		out = append(out, hoursOut{p.Username, len(sp), h})
	}
	return 200, out
}

// --- offers

func createOffer(c *Req) (int, any) {
	s := c.visibleShift(c.id("id"))
	var in struct{ To *string }
	if strings.TrimSpace(string(c.raw)) != "" {
		c.read(&in)
	}
	var to sql.NullInt64
	if in.To != nil {
		var tid int64
		err := c.tx.QueryRow("SELECT id FROM people WHERE username = ? AND role = 'employee' AND active = 1", *in.To).Scan(&tid)
		require(err != sql.ErrNoRows, 400, "to: an active employee")
		check(err)
		require(tid != c.me.ID, 400, "to: an active employee")
		to = sql.NullInt64{Int64: tid, Valid: true}
	}
	require(c.count("SELECT count(*) FROM assignments WHERE shift_id = ? AND person_id = ?", s.ID, c.me.ID) > 0,
		409, "you are not in this shift")
	require(c.count("SELECT count(*) FROM offers WHERE shift_id = ? AND maker_id = ? AND status = 'open'", s.ID, c.me.ID) == 0,
		409, "you already have an open offer for this shift")
	id := c.insert("INSERT INTO offers (shift_id, maker_id, to_id, status) VALUES (?, ?, ?, 'open')", s.ID, c.me.ID, to)
	return 201, c.offer(id)
}

func listOffers(c *Req) (int, any) {
	rows, err := c.tx.Query(`SELECT id FROM offers WHERE status = 'open'
		AND (maker_id = ? OR to_id IS NULL OR to_id = ?) ORDER BY id`, c.me.ID, c.me.ID)
	check(err)
	var ids []int64
	for rows.Next() {
		var id int64
		check(rows.Scan(&id))
		ids = append(ids, id)
	}
	check(rows.Err())
	rows.Close()
	out := []Offer{}
	for _, id := range ids {
		out = append(out, c.offer(id))
	}
	return 200, out
}

func accept(c *Req) (int, any) {
	o := c.offer(c.id("id"))
	require(o.visibleTo(c.me), 404, "not found")
	require(o.maker != c.me.ID, 409, "you cannot accept your own offer")
	require(o.Status == "open", 409, "offer is not open")
	s := c.shift(o.ShiftID)
	c.exec("DELETE FROM assignments WHERE shift_id = ? AND person_id = ?", s.ID, o.maker)
	c.enlist(c.me, s)
	c.exec("UPDATE offers SET status = 'accepted' WHERE id = ?", o.ID)
	o.Status = "accepted"
	return 200, o
}

func deleteOffer(c *Req) (int, any) {
	o := c.offer(c.id("id"))
	require(o.visibleTo(c.me), 404, "not found")
	require(o.maker == c.me.ID, 403, "not your offer")
	require(o.Status == "open", 409, "offer is not open")
	c.exec("DELETE FROM offers WHERE id = ?", o.ID)
	return 204, nil
}

func main() {
	if len(os.Args) != 3 {
		log.Fatal("usage: service PORT DATADIR")
	}
	port, dir := os.Args[1], os.Args[2]
	check(os.MkdirAll(dir, 0o755))

	var err error
	db, err = sql.Open("sqlite", "file:"+filepath.Join(dir, "data.db")+
		"?_txlock=immediate&_pragma=busy_timeout(20000)&_pragma=journal_mode(WAL)"+
		"&_pragma=synchronous(NORMAL)&_pragma=foreign_keys(1)")
	check(err)
	_, err = db.Exec(schema)
	check(err)

	dummyHash = hash("nobody")

	var n int
	check(db.QueryRow("SELECT count(*) FROM people WHERE username = 'admin'").Scan(&n))
	if n == 0 {
		_, err := db.Exec("INSERT INTO people (username, password, role, skills, active) VALUES ('admin', ?, 'manager', '', 1)",
			hash(os.Getenv("ADMIN_PASSWORD")))
		check(err)
	}

	handle("/", anyone, func(c *Req) (int, any) { panic(Error{404, "not found"}) })
	handle("GET /health", anyone, func(c *Req) (int, any) { return 200, map[string]string{"status": "ok"} })
	handle("POST /login", anyone, login)
	handle("POST /logout", authed, logout)
	handle("POST /people", "manager", createPerson)
	handle("GET /people", "manager", listPeople)
	handle("PATCH /people/{id}", "manager", patchPerson)
	handle("POST /shifts", "manager", createShift)
	handle("GET /shifts", authed, listShifts)
	handle("GET /shifts/{id}", authed, getShift)
	handle("POST /shifts/{id}/publish", "manager", publish)
	handle("DELETE /shifts/{id}", "manager", deleteShift)
	handle("POST /shifts/{id}/take", "employee", take)
	handle("POST /shifts/{id}/offer", "employee", createOffer)
	handle("GET /offers", "employee", listOffers)
	handle("POST /offers/{id}/accept", "employee", accept)
	handle("DELETE /offers/{id}", "employee", deleteOffer)
	handle("GET /hours", "manager", hours)

	log.Fatal((&http.Server{Addr: "127.0.0.1:" + port, ReadTimeout: time.Minute}).ListenAndServe())
}
```