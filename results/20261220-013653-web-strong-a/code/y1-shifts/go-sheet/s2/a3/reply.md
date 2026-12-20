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
	"regexp"
	"runtime/debug"
	"slices"
	"sort"
	"strconv"
	"strings"
	"time"
	"unicode/utf8"

	"golang.org/x/crypto/bcrypt"
	_ "modernc.org/sqlite"
)

const schema = `
CREATE TABLE IF NOT EXISTS users (
	id INTEGER PRIMARY KEY,
	name TEXT NOT NULL UNIQUE,
	password TEXT NOT NULL,
	role TEXT NOT NULL,
	skills TEXT NOT NULL,
	active INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS tokens (
	hash TEXT PRIMARY KEY,
	user_id INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS shifts (
	id INTEGER PRIMARY KEY,
	starts_at TEXT NOT NULL,
	ends_at TEXT NOT NULL,
	skill TEXT NOT NULL,
	places INTEGER NOT NULL,
	published INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS assignments (
	shift_id INTEGER NOT NULL,
	user_id INTEGER NOT NULL,
	PRIMARY KEY (shift_id, user_id));
CREATE TABLE IF NOT EXISTS offers (
	id INTEGER PRIMARY KEY,
	shift_id INTEGER NOT NULL,
	from_id INTEGER NOT NULL,
	to_id INTEGER,
	status TEXT NOT NULL);
`

const (
	layoutTime = "2006-01-02T15:04"
	layoutDay  = "2006-01-02"
	maxBody    = 1 << 20
	restGap    = 8 * time.Hour
	maxWeek    = 40 * time.Hour
	personCols = "SELECT id, name, role, skills, active FROM users"
	shiftCols  = "SELECT id, starts_at, ends_at, skill, places, published FROM shifts"
	offerCols  = `SELECT o.id, o.shift_id, o.from_id, o.to_id, f.name, t.name, o.status
FROM offers o JOIN users f ON f.id = o.from_id LEFT JOIN users t ON t.id = o.to_id`
)

var (
	db          *sql.DB
	dummyHash   string
	usernameRe  = regexp.MustCompile(`^[A-Za-z0-9]{3,30}$`)
	stampRe     = regexp.MustCompile(`^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$`)
	validSkills = []string{"bar", "kitchen", "till"}
)

// --- helpers

type apiError struct {
	status  int
	message string
}

type errorBody struct {
	Error string `json:"error"`
}

func fail(status int, message string) {
	panic(apiError{status, message})
}

func require(ok bool, status int, message string) {
	if !ok {
		fail(status, message)
	}
}

func check(err error) {
	if err != nil {
		panic(err)
	}
}

func sha(s string) string {
	sum := sha256.Sum256([]byte(s))
	return hex.EncodeToString(sum[:])
}

func hashPassword(password string) string {
	b, err := bcrypt.GenerateFromPassword([]byte(sha(password)), bcrypt.DefaultCost)
	check(err)
	return string(b)
}

func length(s string, lo, hi int) bool {
	n := utf8.RuneCountInString(s)
	return lo <= n && n <= hi
}

func boolInt(b bool) int {
	if b {
		return 1
	}
	return 0
}

func validSkill(s string) bool {
	return slices.Contains(validSkills, s)
}

// parseSkills reads the optional skills field: missing gives none, null or
// wrong types give 400. The result is sorted and unique.
func parseSkills(raw json.RawMessage) []string {
	out := []string{}
	if len(raw) == 0 {
		return out
	}
	var list []string
	require(json.Unmarshal(raw, &list) == nil && list != nil, 400, "skills: a list of bar, kitchen, till")
	for _, s := range list {
		require(validSkill(s), 400, "skills: bar, kitchen or till")
		if !slices.Contains(out, s) {
			out = append(out, s)
		}
	}
	sort.Strings(out)
	return out
}

func splitSkills(s string) []string {
	if s == "" {
		return []string{}
	}
	return strings.Split(s, ",")
}

// parseQuarter parses a time given by the client; it must be at a full quarter of an hour.
func parseQuarter(s string) (time.Time, bool) {
	if !stampRe.MatchString(s) {
		return time.Time{}, false
	}
	t, err := time.Parse(layoutTime, s)
	return t, err == nil && t.Minute()%15 == 0
}

// stamp reads a time stored by us.
func stamp(s string) time.Time {
	t, _ := time.Parse(layoutTime, s)
	return t
}

func parseDay(s string) time.Time {
	t, err := time.Parse(layoutDay, s)
	require(err == nil && len(s) == 10, 400, "dates look like 2031-05-20")
	return t
}

// weekStart returns the Monday of the week containing t, at midnight.
func weekStart(t time.Time) time.Time {
	day := time.Date(t.Year(), t.Month(), t.Day(), 0, 0, 0, 0, time.UTC)
	return day.AddDate(0, 0, -((int(day.Weekday()) + 6) % 7))
}

// --- request handling

type Req struct {
	r         *http.Request
	tx        *sql.Tx
	body      []byte
	User      int64
	Role      string
	tokenHash string
}

type handler func(c *Req) (int, any)

// handle registers a route. role "" is public, "any" is any logged-in user,
// otherwise only that role may call it.
func handle(pattern, role string, f handler) {
	http.HandleFunc(pattern, func(w http.ResponseWriter, r *http.Request) {
		status, out := serve(r, role, f)
		if out == nil {
			w.WriteHeader(status)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(status)
		json.NewEncoder(w).Encode(out)
	})
}

// serve runs one request in one transaction. Handlers stop by panicking.
func serve(r *http.Request, role string, f handler) (status int, out any) {
	var tx *sql.Tx
	defer func() {
		if tx != nil {
			tx.Rollback()
		}
		if e := recover(); e != nil {
			if ae, ok := e.(apiError); ok {
				status, out = ae.status, errorBody{ae.message}
			} else {
				log.Println(r.Method, r.URL.Path, e, string(debug.Stack()))
				status, out = 500, errorBody{"internal error"}
			}
		}
	}()
	body, err := io.ReadAll(io.LimitReader(r.Body, maxBody+1))
	check(err)
	require(len(body) <= maxBody, 413, "body over 1 MB")
	tx, err = db.Begin()
	check(err)
	c := &Req{r: r, tx: tx, body: body}
	if role != "" {
		token, ok := strings.CutPrefix(r.Header.Get("Authorization"), "Bearer ")
		require(ok, 401, "log in first")
		c.tokenHash = sha(token)
		var userRole string
		err := tx.QueryRow(`SELECT u.id, u.role FROM tokens t JOIN users u ON u.id = t.user_id
			WHERE t.hash = ? AND u.active = 1`, c.tokenHash).Scan(&c.User, &userRole)
		if err == sql.ErrNoRows {
			fail(401, "log in first")
		}
		check(err)
		c.Role = userRole
		require(role == "any" || role == userRole, 403, "your role may not do this")
	}
	status, out = f(c)
	check(tx.Commit())
	return status, out
}

// read decodes the body; an empty body counts as {}.
func (c *Req) read(v any) {
	if len(c.body) == 0 {
		c.body = []byte("{}")
	}
	require(json.Unmarshal(c.body, v) == nil, 400, "invalid JSON or wrong type")
}

func (c *Req) id() int64 {
	n, err := strconv.ParseInt(c.r.PathValue("id"), 10, 64)
	if err != nil {
		return -1
	}
	return n
}

func (c *Req) flag(name string) bool {
	switch c.r.URL.Query().Get(name) {
	case "", "false":
		return false
	case "true":
		return true
	}
	fail(400, name+" must be true or false")
	return false
}

func (c *Req) exec(query string, args ...any) int64 {
	res, err := c.tx.Exec(query, args...)
	check(err)
	n, _ := res.RowsAffected()
	return n
}

func (c *Req) insertID(query string, args ...any) int64 {
	res, err := c.tx.Exec(query, args...)
	check(err)
	id, err := res.LastInsertId()
	check(err)
	return id
}

func (c *Req) count(query string, args ...any) int {
	var n int
	check(c.tx.QueryRow(query, args...).Scan(&n))
	return n
}

func (c *Req) names(query string, args ...any) []string {
	rows, err := c.tx.Query(query, args...)
	check(err)
	defer rows.Close()
	out := []string{}
	for rows.Next() {
		var s string
		check(rows.Scan(&s))
		out = append(out, s)
	}
	check(rows.Err())
	return out
}

// --- people

type person struct {
	ID       int64
	Username string
	Role     string
	Skills   string
	Active   bool
}

type personOut struct {
	ID       int64    `json:"id"`
	Username string   `json:"username"`
	Role     string   `json:"role"`
	Skills   []string `json:"skills"`
	Active   bool     `json:"active"`
}

func (p person) out() personOut {
	return personOut{p.ID, p.Username, p.Role, splitSkills(p.Skills), p.Active}
}

func scanPerson(s interface{ Scan(...any) error }) (person, error) {
	var p person
	var active int
	err := s.Scan(&p.ID, &p.Username, &p.Role, &p.Skills, &active)
	p.Active = active == 1
	return p, err
}

func (c *Req) personByID(id int64) person {
	p, err := scanPerson(c.tx.QueryRow(personCols+" WHERE id = ?", id))
	if err == sql.ErrNoRows {
		fail(404, "not found")
	}
	check(err)
	return p
}

func login(c *Req) (int, any) {
	var in struct {
		Username *string `json:"username"`
		Password *string `json:"password"`
	}
	c.read(&in)
	require(in.Username != nil && in.Password != nil, 400, "username and password are required")
	var id int64
	var stored, role string
	var active int
	err := c.tx.QueryRow("SELECT id, password, role, active FROM users WHERE name = ?", *in.Username).
		Scan(&id, &stored, &role, &active)
	found := err == nil
	if !found && err != sql.ErrNoRows {
		check(err)
	}
	if !found {
		stored = dummyHash
	}
	match := bcrypt.CompareHashAndPassword([]byte(stored), []byte(sha(*in.Password))) == nil
	require(found && match && active == 1, 401, "wrong username or password")
	token := rand.Text()
	c.exec("INSERT INTO tokens (hash, user_id) VALUES (?, ?)", sha(token), id)
	return 200, map[string]any{"token": token, "role": role}
}

func logout(c *Req) (int, any) {
	c.exec("DELETE FROM tokens WHERE hash = ?", c.tokenHash)
	return 204, nil
}

func createPerson(c *Req) (int, any) {
	var in struct {
		Username *string         `json:"username"`
		Password *string         `json:"password"`
		Role     *string         `json:"role"`
		Skills   json.RawMessage `json:"skills"`
	}
	c.read(&in)
	require(in.Username != nil && usernameRe.MatchString(*in.Username), 400, "username: 3 to 30 letters or digits")
	require(in.Password != nil && length(*in.Password, 8, 100), 400, "password: 8 to 100 characters")
	require(in.Role != nil && (*in.Role == "manager" || *in.Role == "employee"), 400, "role: manager or employee")
	skills := parseSkills(in.Skills)
	require(c.count("SELECT count(*) FROM users WHERE name = ?", *in.Username) == 0, 409, "username is taken")
	id := c.insertID("INSERT INTO users (name, password, role, skills, active) VALUES (?, ?, ?, ?, 1)",
		*in.Username, hashPassword(*in.Password), *in.Role, strings.Join(skills, ","))
	return 201, c.personByID(id).out()
}

func listPeople(c *Req) (int, any) {
	rows, err := c.tx.Query(personCols + " ORDER BY name")
	check(err)
	defer rows.Close()
	out := []personOut{}
	for rows.Next() {
		p, err := scanPerson(rows)
		check(err)
		out = append(out, p.out())
	}
	check(rows.Err())
	return 200, out
}

func patchPerson(c *Req) (int, any) {
	var in struct {
		Active *bool `json:"active"`
	}
	c.read(&in)
	require(in.Active != nil, 400, "active is required")
	p := c.personByID(c.id())
	if p.Active == *in.Active {
		return 200, p.out()
	}
	if !*in.Active && p.Role == "manager" {
		require(c.count("SELECT count(*) FROM users WHERE role = 'manager' AND active = 1") > 1,
			409, "the last active manager cannot be deactivated")
	}
	c.exec("UPDATE users SET active = ? WHERE id = ?", boolInt(*in.Active), p.ID)
	if !*in.Active {
		c.exec("DELETE FROM tokens WHERE user_id = ?", p.ID)
		c.exec("DELETE FROM assignments WHERE user_id = ?", p.ID)
		c.exec("DELETE FROM offers WHERE status = 'open' AND (from_id = ? OR to_id = ?)", p.ID, p.ID)
	}
	p.Active = *in.Active
	return 200, p.out()
}

// --- shifts

type shiftOut struct {
	ID        int64    `json:"id"`
	Start     string   `json:"start"`
	End       string   `json:"end"`
	Skill     string   `json:"skill"`
	Places    int      `json:"places"`
	Published bool     `json:"published"`
	People    []string `json:"people"`
}

type span struct {
	start, end time.Time
}

func (c *Req) shiftRows(query string, args ...any) []shiftOut {
	rows, err := c.tx.Query(query, args...)
	check(err)
	defer rows.Close()
	out := []shiftOut{}
	for rows.Next() {
		var s shiftOut
		var published int
		check(rows.Scan(&s.ID, &s.Start, &s.End, &s.Skill, &s.Places, &published))
		s.Published = published == 1
		out = append(out, s)
	}
	check(rows.Err())
	return out
}

// shifts loads shifts with their people. Rows are closed before the people queries run.
func (c *Req) shifts(query string, args ...any) []shiftOut {
	out := c.shiftRows(query, args...)
	for i := range out {
		out[i].People = c.names("SELECT u.name FROM assignments a JOIN users u ON u.id = a.user_id WHERE a.shift_id = ? ORDER BY u.name", out[i].ID)
	}
	return out
}

func (c *Req) loadShift(id int64) shiftOut {
	out := c.shifts(shiftCols+" WHERE id = ?", id)
	require(len(out) > 0, 404, "not found")
	return out[0]
}

// visibleShift: employees do not see unpublished shifts.
func (c *Req) visibleShift(id int64) shiftOut {
	s := c.loadShift(id)
	require(c.Role != "employee" || s.Published, 404, "not found")
	return s
}

func (c *Req) spans(user int64) []span {
	rows, err := c.tx.Query("SELECT s.starts_at, s.ends_at FROM shifts s JOIN assignments a ON a.shift_id = s.id WHERE a.user_id = ?", user)
	check(err)
	defer rows.Close()
	var out []span
	for rows.Next() {
		var a, b string
		check(rows.Scan(&a, &b))
		out = append(out, span{stamp(a), stamp(b)})
	}
	check(rows.Err())
	return out
}

// take makes the user work the shift, under the rules shared by take and accept.
func (c *Req) take(user, shiftID int64) {
	s := c.loadShift(shiftID)
	var skills string
	check(c.tx.QueryRow("SELECT skills FROM users WHERE id = ?", user).Scan(&skills))
	require(slices.Contains(splitSkills(skills), s.Skill), 403, "you lack the skill "+s.Skill)
	require(c.count("SELECT count(*) FROM assignments WHERE shift_id = ? AND user_id = ?", s.ID, user) == 0,
		409, "you already work this shift")
	require(len(s.People) < s.Places, 409, "no free place")

	start, end := stamp(s.Start), stamp(s.End)
	week := weekStart(start)
	total := end.Sub(start)
	for _, o := range c.spans(user) {
		var gap time.Duration
		switch {
		case !o.end.After(start):
			gap = start.Sub(o.end)
		case !end.After(o.start):
			gap = o.start.Sub(end)
		default:
			gap = -1 // overlapping
		}
		require(gap >= restGap, 409, "less than 8 hours between your shifts")
		if weekStart(o.start).Equal(week) {
			total += o.end.Sub(o.start)
		}
	}
	require(total <= maxWeek, 409, "more than 40 hours in a week")
	c.exec("INSERT INTO assignments (shift_id, user_id) VALUES (?, ?)", shiftID, user)
}

func createShift(c *Req) (int, any) {
	var in struct {
		Start  *string `json:"start"`
		End    *string `json:"end"`
		Skill  *string `json:"skill"`
		Places *int    `json:"places"`
	}
	c.read(&in)
	require(in.Start != nil && in.End != nil && in.Skill != nil && in.Places != nil,
		400, "start, end, skill and places are required")
	start, ok1 := parseQuarter(*in.Start)
	end, ok2 := parseQuarter(*in.End)
	require(ok1 && ok2, 400, "start and end: times at full quarters of an hour")
	d := end.Sub(start)
	require(d >= time.Hour && d <= 12*time.Hour, 400, "a shift lasts 1 to 12 hours")
	require(validSkill(*in.Skill), 400, "skill: bar, kitchen or till")
	require(*in.Places >= 1 && *in.Places <= 20, 400, "places: 1 to 20")
	id := c.insertID("INSERT INTO shifts (starts_at, ends_at, skill, places, published) VALUES (?, ?, ?, ?, 0)",
		start.Format(layoutTime), end.Format(layoutTime), *in.Skill, *in.Places)
	return 201, c.loadShift(id)
}

func getShift(c *Req) (int, any) {
	return 200, c.visibleShift(c.id())
}

func listShifts(c *Req) (int, any) {
	q := c.r.URL.Query()
	where := ""
	args := []any{}
	if c.Role == "employee" {
		where += " AND published = 1"
	}
	if v := q.Get("from"); v != "" {
		where += " AND substr(starts_at, 1, 10) >= ?"
		args = append(args, parseDay(v).Format(layoutDay))
	}
	if v := q.Get("to"); v != "" {
		where += " AND substr(starts_at, 1, 10) <= ?"
		args = append(args, parseDay(v).Format(layoutDay))
	}
	if v := q.Get("skill"); v != "" {
		require(validSkill(v), 400, "skill: bar, kitchen or till")
		where += " AND skill = ?"
		args = append(args, v)
	}
	if c.flag("free") {
		where += " AND (SELECT count(*) FROM assignments a WHERE a.shift_id = shifts.id) < shifts.places"
	}
	if c.flag("mine") {
		where += " AND EXISTS (SELECT 1 FROM assignments a WHERE a.shift_id = shifts.id AND a.user_id = ?)"
		args = append(args, c.User)
	}
	order := "starts_at, id"
	switch q.Get("sort") {
	case "", "start":
	case "-start":
		order = "starts_at DESC, id DESC"
	default:
		fail(400, "sort: start or -start")
	}
	return 200, c.shifts(shiftCols+" WHERE 1=1"+where+" ORDER BY "+order, args...)
}

func publishShift(c *Req) (int, any) {
	s := c.loadShift(c.id())
	c.exec("UPDATE shifts SET published = 1 WHERE id = ?", s.ID)
	s.Published = true
	return 200, s
}

func deleteShift(c *Req) (int, any) {
	id := c.id()
	c.loadShift(id)
	c.exec("DELETE FROM offers WHERE shift_id = ?", id)
	c.exec("DELETE FROM assignments WHERE shift_id = ?", id)
	c.exec("DELETE FROM shifts WHERE id = ?", id)
	return 204, nil
}

func takeShift(c *Req) (int, any) {
	id := c.id()
	c.visibleShift(id)
	c.take(c.User, id)
	return 200, c.loadShift(id)
}

type hoursOut struct {
	Username string  `json:"username"`
	Shifts   int     `json:"shifts"`
	Hours    float64 `json:"hours"`
}

func hours(c *Req) (int, any) {
	raw := c.r.URL.Query().Get("week")
	require(raw != "", 400, "week is required")
	monday := weekStart(parseDay(raw))
	sunday := monday.AddDate(0, 0, 7)
	type employee struct {
		id   int64
		name string
	}
	rows, err := c.tx.Query("SELECT id, name FROM users WHERE role = 'employee' AND active = 1 ORDER BY name")
	check(err)
	var employees []employee
	for rows.Next() {
		var e employee
		check(rows.Scan(&e.id, &e.name))
		employees = append(employees, e)
	}
	check(rows.Err())
	rows.Close()
	out := []hoursOut{}
	for _, e := range employees {
		h := hoursOut{Username: e.name}
		var total time.Duration
		for _, s := range c.spans(e.id) {
			start := s.start
			if !start.Before(monday) && start.Before(sunday) {
				h.Shifts++
				total += s.end.Sub(s.start)
			}
		}
		h.Hours = total.Hours()
		out = append(out, h)
	}
	return 200, out
}

// --- offers

type offer struct {
	ID      int64   `json:"id"`
	ShiftID int64   `json:"shift_id"`
	From    string  `json:"from"`
	To      *string `json:"to"`
	Status  string  `json:"status"`
	fromID  int64
	toID    sql.NullInt64
}

func scanOffer(s interface{ Scan(...any) error }) (offer, error) {
	var o offer
	var to sql.NullString
	err := s.Scan(&o.ID, &o.ShiftID, &o.fromID, &o.toID, &o.From, &to, &o.Status)
	if to.Valid {
		o.To = &to.String
	}
	return o, err
}

func (c *Req) offerRow(id int64) offer {
	o, err := scanOffer(c.tx.QueryRow(offerCols+" WHERE o.id = ?", id))
	if err == sql.ErrNoRows {
		fail(404, "not found")
	}
	check(err)
	return o
}

// visibleOffer: offers are visible to their maker and to the addressee, and to everybody if open to all.
func (c *Req) visibleOffer(id int64) offer {
	o := c.offerRow(id)
	require(o.fromID == c.User || !o.toID.Valid || o.toID.Int64 == c.User, 404, "not found")
	return o
}

func createOffer(c *Req) (int, any) {
	var in struct {
		To *string `json:"to"`
	}
	c.read(&in)
	s := c.visibleShift(c.id())
	toID := sql.NullInt64{}
	if in.To != nil {
		var uid int64
		err := c.tx.QueryRow("SELECT id FROM users WHERE name = ? AND role = 'employee' AND active = 1 AND id <> ?",
			*in.To, c.User).Scan(&uid)
		if err == sql.ErrNoRows {
			fail(400, "to: another active employee")
		}
		check(err)
		toID = sql.NullInt64{Int64: uid, Valid: true}
	}
	require(c.count("SELECT count(*) FROM assignments WHERE shift_id = ? AND user_id = ?", s.ID, c.User) == 1,
		409, "you are not in this shift")
	require(c.count("SELECT count(*) FROM offers WHERE shift_id = ? AND from_id = ? AND status = 'open'", s.ID, c.User) == 0,
		409, "you already have an open offer for this shift")
	id := c.insertID("INSERT INTO offers (shift_id, from_id, to_id, status) VALUES (?, ?, ?, 'open')", s.ID, c.User, toID)
	return 201, c.offerRow(id)
}

func listOffers(c *Req) (int, any) {
	rows, err := c.tx.Query(offerCols+
		" WHERE o.status = 'open' AND (o.from_id = ? OR o.to_id IS NULL OR o.to_id = ?) ORDER BY o.id",
		c.User, c.User)
	check(err)
	defer rows.Close()
	out := []offer{}
	for rows.Next() {
		o, err := scanOffer(rows)
		check(err)
		out = append(out, o)
	}
	check(rows.Err())
	return 200, out
}

func acceptOffer(c *Req) (int, any) {
	o := c.visibleOffer(c.id())
	require(o.fromID != c.User, 409, "you cannot accept your own offer")
	require(o.Status == "open", 409, "offer is not open")
	c.exec("DELETE FROM assignments WHERE shift_id = ? AND user_id = ?", o.ShiftID, o.fromID)
	c.take(c.User, o.ShiftID)
	c.exec("UPDATE offers SET status = 'accepted' WHERE id = ?", o.ID)
	o.Status = "accepted"
	return 200, o
}

func deleteOffer(c *Req) (int, any) {
	o := c.visibleOffer(c.id())
	require(o.fromID == c.User, 403, "not your offer")
	require(o.Status == "open", 409, "offer is not open")
	c.exec("DELETE FROM offers WHERE id = ?", o.ID)
	return 204, nil
}

// --- main

func main() {
	if len(os.Args) != 3 {
		log.Fatal("usage: service PORT DATADIR")
	}
	port, dir := os.Args[1], os.Args[2]
	if err := os.MkdirAll(dir, 0o755); err != nil {
		log.Fatal(err)
	}
	var err error
	db, err = sql.Open("sqlite", "file:"+dir+"/data.db?_txlock=immediate&_pragma=busy_timeout(20000)"+
		"&_pragma=journal_mode(WAL)&_pragma=synchronous(NORMAL)")
	if err != nil {
		log.Fatal(err)
	}
	db.SetMaxOpenConns(1)
	if _, err := db.Exec(schema); err != nil {
		log.Fatal(err)
	}
	dummyHash = hashPassword("nobody")
	var n int
	if err := db.QueryRow("SELECT count(*) FROM users WHERE name = 'admin'").Scan(&n); err != nil {
		log.Fatal(err)
	}
	if n == 0 {
		_, err := db.Exec("INSERT INTO users (name, password, role, skills, active) VALUES ('admin', ?, 'manager', '', 1)",
			hashPassword(os.Getenv("ADMIN_PASSWORD")))
		if err != nil {
			log.Fatal(err)
		}
	}

	handle("/", "", func(c *Req) (int, any) {
		panic(apiError{404, "not found"})
	})
	handle("GET /health", "", func(c *Req) (int, any) { return 200, "ok" })
	handle("POST /login", "", login)
	handle("POST /logout", "any", logout)
	handle("POST /people", "manager", createPerson)
	handle("GET /people", "manager", listPeople)
	handle("PATCH /people/{id}", "manager", patchPerson)
	handle("POST /shifts", "manager", createShift)
	handle("GET /shifts", "any", listShifts)
	handle("GET /shifts/{id}", "any", getShift)
	handle("POST /shifts/{id}/publish", "manager", publishShift)
	handle("DELETE /shifts/{id}", "manager", deleteShift)
	handle("POST /shifts/{id}/take", "employee", takeShift)
	handle("GET /hours", "manager", hours)
	handle("POST /shifts/{id}/offer", "employee", createOffer)
	handle("GET /offers", "employee", listOffers)
	handle("POST /offers/{id}/accept", "employee", acceptOffer)
	handle("DELETE /offers/{id}", "employee", deleteOffer)

	log.Fatal((&http.Server{Addr: "127.0.0.1:" + port, ReadTimeout: time.Minute}).ListenAndServe())
}
```