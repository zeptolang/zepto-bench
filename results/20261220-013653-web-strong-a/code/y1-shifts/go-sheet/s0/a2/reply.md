```go
package main

import (
	"crypto/rand"
	"crypto/sha256"
	"database/sql"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"log"
	"net/http"
	"net/url"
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

const (
	dayFmt  = "2006-01-02"
	timeFmt = "2006-01-02T15:04"
	dayMin  = 24 * 60
	restMin = 8 * 60
	weekMax = 40 * 60
	maxBody = 1 << 20
)

var schema = []string{
	`CREATE TABLE IF NOT EXISTS users (
		id INTEGER PRIMARY KEY,
		username TEXT NOT NULL UNIQUE,
		password TEXT NOT NULL,
		role TEXT NOT NULL,
		skills TEXT NOT NULL DEFAULT '[]',
		active INTEGER NOT NULL DEFAULT 1)`,
	`CREATE TABLE IF NOT EXISTS tokens (
		hash TEXT PRIMARY KEY,
		user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE)`,
	`CREATE TABLE IF NOT EXISTS shifts (
		id INTEGER PRIMARY KEY,
		start_min INTEGER NOT NULL,
		end_min INTEGER NOT NULL,
		skill TEXT NOT NULL,
		places INTEGER NOT NULL,
		published INTEGER NOT NULL DEFAULT 0)`,
	`CREATE TABLE IF NOT EXISTS assignments (
		shift_id INTEGER NOT NULL REFERENCES shifts(id) ON DELETE CASCADE,
		user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
		PRIMARY KEY (shift_id, user_id))`,
	`CREATE TABLE IF NOT EXISTS offers (
		id INTEGER PRIMARY KEY,
		shift_id INTEGER NOT NULL REFERENCES shifts(id) ON DELETE CASCADE,
		from_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
		to_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
		status TEXT NOT NULL)`,
}

var (
	db         *sql.DB
	dummyHash  string
	usernameRe = regexp.MustCompile(`^[A-Za-z0-9]{3,30}$`)
	skillNames = map[string]bool{"bar": true, "kitchen": true, "till": true}
)

// --- error handling

type apiError struct {
	status int
	msg    string
}

func fail(status int, msg string) { panic(apiError{status, msg}) }

func require(ok bool, status int, msg string) {
	if !ok {
		fail(status, msg)
	}
}

func check(err error) {
	if err != nil {
		panic(err)
	}
}

// --- request context and dispatch

type handlerFunc func(c *ctx) (int, any)

type ctx struct {
	r     *http.Request
	tx    *sql.Tx
	body  []byte
	token string
	uid   int64
	role  string
}

func serve(w http.ResponseWriter, r *http.Request, auth bool, role string, fn handlerFunc) {
	status, out := http.StatusInternalServerError, any(map[string]string{"error": "internal error"})
	defer func() {
		if e := recover(); e != nil {
			if ae, ok := e.(apiError); ok {
				status, out = ae.status, map[string]string{"error": ae.msg}
			} else {
				log.Printf("%s %s: %v\n%s", r.Method, r.URL.Path, e, debug.Stack())
			}
		}
		if status == http.StatusNoContent {
			w.WriteHeader(status)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(status)
		json.NewEncoder(w).Encode(out)
	}()
	status, out = run(r, auth, role, fn)
}

func run(r *http.Request, auth bool, role string, fn handlerFunc) (int, any) {
	body, err := io.ReadAll(io.LimitReader(r.Body, maxBody+1))
	check(err)
	require(len(body) <= maxBody, 413, "body over 1 MB")
	tx, err := db.Begin()
	check(err)
	defer tx.Rollback()
	c := &ctx{r: r, tx: tx, body: body}
	if auth {
		h := r.Header.Get("Authorization")
		require(strings.HasPrefix(h, "Bearer "), 401, "log in first")
		c.token = strings.TrimPrefix(h, "Bearer ")
		err := tx.QueryRow(`SELECT u.id, u.role FROM tokens t JOIN users u ON u.id = t.user_id
			WHERE t.hash = ? AND u.active = 1`, hashToken(c.token)).Scan(&c.uid, &c.role)
		if errors.Is(err, sql.ErrNoRows) {
			fail(401, "log in first")
		}
		check(err)
		require(role == "" || c.role == role, 403, "forbidden")
	}
	status, out := fn(c)
	check(tx.Commit())
	return status, out
}

func route(pattern string, auth bool, role string, fn handlerFunc) {
	http.HandleFunc(pattern, func(w http.ResponseWriter, r *http.Request) {
		serve(w, r, auth, role, fn)
	})
}

func (c *ctx) read(v any) {
	err := json.Unmarshal(c.body, v)
	require(err == nil, 400, "invalid JSON or wrong type")
}

func (c *ctx) pathID() int64 {
	n, err := strconv.ParseInt(c.r.PathValue("id"), 10, 64)
	require(err == nil, 404, "not found")
	return n
}

func (c *ctx) exec(q string, args ...any) int64 {
	res, err := c.tx.Exec(q, args...)
	check(err)
	n, err := res.RowsAffected()
	check(err)
	return n
}

func (c *ctx) insert(q string, args ...any) int64 {
	res, err := c.tx.Exec(q, args...)
	check(err)
	id, err := res.LastInsertId()
	check(err)
	return id
}

func query[T any](c *ctx, scan func(*sql.Rows) T, q string, args ...any) []T {
	rows, err := c.tx.Query(q, args...)
	check(err)
	defer rows.Close()
	out := []T{}
	for rows.Next() {
		out = append(out, scan(rows))
	}
	check(rows.Err())
	return out
}

// --- helpers

func hashToken(t string) string {
	s := sha256.Sum256([]byte(t))
	return hex.EncodeToString(s[:])
}

func hashPassword(pw string) string {
	b, err := bcrypt.GenerateFromPassword([]byte(hashToken(pw)), bcrypt.DefaultCost)
	check(err)
	return string(b)
}

func randomToken() string {
	b := make([]byte, 32)
	_, err := rand.Read(b)
	check(err)
	return hex.EncodeToString(b)
}

func length(s string, lo, hi int) bool {
	n := utf8.RuneCountInString(s)
	return lo <= n && n <= hi
}

// parseTime accepts YYYY-MM-DDTHH:MM at full quarters of an hour.
func parseTime(s string) (int64, bool) {
	if len(s) != len(timeFmt) {
		return 0, false
	}
	t, err := time.Parse(timeFmt, s)
	if err != nil {
		return 0, false
	}
	m := t.Unix() / 60
	return m, m%15 == 0
}

func parseDay(s string) (int64, bool) {
	if len(s) != len(dayFmt) {
		return 0, false
	}
	t, err := time.Parse(dayFmt, s)
	if err != nil {
		return 0, false
	}
	return t.Unix() / 60, true
}

func formatTime(m int64) string {
	return time.Unix(m*60, 0).UTC().Format(timeFmt)
}

// weekStart returns the minute of Monday 00:00 of the week containing m.
func weekStart(m int64) int64 {
	t := time.Unix(m*60, 0).UTC()
	back := (int(t.Weekday()) + 6) % 7
	return time.Date(t.Year(), t.Month(), t.Day()-back, 0, 0, 0, 0, time.UTC).Unix() / 60
}

func flag(q url.Values, name string) bool {
	if !q.Has(name) {
		return false
	}
	switch q.Get(name) {
	case "true":
		return true
	case "false":
		return false
	}
	fail(400, name+": true or false")
	return false
}

// --- people

type person struct {
	ID       int64    `json:"id"`
	Username string   `json:"username"`
	Role     string   `json:"role"`
	Skills   []string `json:"skills"`
	Active   bool     `json:"active"`
}

const personCols = "id, username, role, skills, active"

func scanPerson(r *sql.Rows) person {
	var p person
	var skills string
	check(r.Scan(&p.ID, &p.Username, &p.Role, &skills, &p.Active))
	check(json.Unmarshal([]byte(skills), &p.Skills))
	if p.Skills == nil {
		p.Skills = []string{}
	}
	return p
}

func (c *ctx) person(id int64) person {
	rows := query(c, scanPerson, "SELECT "+personCols+" FROM users WHERE id = ?", id)
	require(len(rows) == 1, 404, "not found")
	return rows[0]
}

func parseSkills(raw json.RawMessage) []string {
	if len(raw) == 0 {
		return []string{}
	}
	var list []string
	require(json.Unmarshal(raw, &list) == nil && list != nil, 400, "skills: list of bar, kitchen, till")
	set := map[string]bool{}
	for _, s := range list {
		require(skillNames[s], 400, "skills: list of bar, kitchen, till")
		set[s] = true
	}
	out := []string{}
	for s := range set {
		out = append(out, s)
	}
	slices.Sort(out)
	return out
}

func createPerson(c *ctx) (int, any) {
	var in struct {
		Username *string         `json:"username"`
		Password *string         `json:"password"`
		Role     *string         `json:"role"`
		Skills   json.RawMessage `json:"skills"`
	}
	c.read(&in)
	require(in.Username != nil && in.Password != nil && in.Role != nil, 400, "username, password and role are required")
	require(usernameRe.MatchString(*in.Username), 400, "username: 3-30 letters or digits")
	require(length(*in.Password, 8, 100), 400, "password: 8-100 characters")
	require(*in.Role == "manager" || *in.Role == "employee", 400, "role: manager or employee")
	skills := parseSkills(in.Skills)
	var n int
	check(c.tx.QueryRow("SELECT count(*) FROM users WHERE username = ?", *in.Username).Scan(&n))
	require(n == 0, 409, "username is taken")
	raw, err := json.Marshal(skills)
	check(err)
	id := c.insert("INSERT INTO users (username, password, role, skills, active) VALUES (?, ?, ?, ?, 1)",
		*in.Username, hashPassword(*in.Password), *in.Role, string(raw))
	return 201, c.person(id)
}

func listPeople(c *ctx) (int, any) {
	return 200, query(c, scanPerson, "SELECT "+personCols+" FROM users ORDER BY username")
}

func patchPerson(c *ctx) (int, any) {
	id := c.pathID()
	var in struct {
		Active *bool `json:"active"`
	}
	c.read(&in)
	require(in.Active != nil, 400, "active: true or false")
	p := c.person(id)
	if !*in.Active && p.Active && p.Role == "manager" {
		var others int
		check(c.tx.QueryRow("SELECT count(*) FROM users WHERE role = 'manager' AND active = 1 AND id <> ?", id).Scan(&others))
		require(others > 0, 409, "cannot deactivate the last active manager")
	}
	active := 0
	if *in.Active {
		active = 1
	}
	c.exec("UPDATE users SET active = ? WHERE id = ?", active, id)
	if !*in.Active {
		c.exec("DELETE FROM tokens WHERE user_id = ?", id)
		c.exec("DELETE FROM assignments WHERE user_id = ?", id)
		c.exec("DELETE FROM offers WHERE status = 'open' AND (from_id = ? OR to_id = ?)", id, id)
	}
	return 200, c.person(id)
}

// --- login

func login(c *ctx) (int, any) {
	var in struct {
		Username *string `json:"username"`
		Password *string `json:"password"`
	}
	c.read(&in)
	require(in.Username != nil && in.Password != nil, 400, "username and password are required")
	var id int64
	var stored, role string
	var active bool
	err := c.tx.QueryRow("SELECT id, password, role, active FROM users WHERE username = ?", *in.Username).
		Scan(&id, &stored, &role, &active)
	if errors.Is(err, sql.ErrNoRows) {
		stored = dummyHash
		active = false
	} else {
		check(err)
	}
	passOK := bcrypt.CompareHashAndPassword([]byte(stored), []byte(hashToken(*in.Password))) == nil
	require(passOK && active, 401, "wrong username or password")
	token := randomToken()
	c.insert("INSERT INTO tokens (hash, user_id) VALUES (?, ?)", hashToken(token), id)
	return 200, map[string]string{"token": token, "role": role}
}

func logout(c *ctx) (int, any) {
	c.exec("DELETE FROM tokens WHERE hash = ?", hashToken(c.token))
	return 204, nil
}

// --- shifts

type shiftRow struct {
	ID, Start, End int64
	Skill          string
	Places         int
	Published      bool
}

type shiftView struct {
	ID        int64    `json:"id"`
	Start     string   `json:"start"`
	End       string   `json:"end"`
	Skill     string   `json:"skill"`
	Places    int      `json:"places"`
	Published bool     `json:"published"`
	People    []string `json:"people"`
}

const shiftCols = "id, start_min, end_min, skill, places, published"

func scanShift(r *sql.Rows) shiftRow {
	var s shiftRow
	check(r.Scan(&s.ID, &s.Start, &s.End, &s.Skill, &s.Places, &s.Published))
	return s
}

func (c *ctx) shift(id int64) shiftRow {
	rows := query(c, scanShift, "SELECT "+shiftCols+" FROM shifts WHERE id = ?", id)
	require(len(rows) == 1, 404, "not found")
	return rows[0]
}

// visibleShift hides unpublished shifts from employees.
func (c *ctx) visibleShift(id int64) shiftRow {
	s := c.shift(id)
	require(c.role != "employee" || s.Published, 404, "not found")
	return s
}

func (c *ctx) view(s shiftRow) shiftView {
	people := query(c, func(r *sql.Rows) string {
		var n string
		check(r.Scan(&n))
		return n
	}, "SELECT u.username FROM assignments a JOIN users u ON u.id = a.user_id WHERE a.shift_id = ? ORDER BY u.username", s.ID)
	return shiftView{
		ID:        s.ID,
		Start:     formatTime(s.Start),
		End:       formatTime(s.End),
		Skill:     s.Skill,
		Places:    s.Places,
		Published: s.Published,
		People:    people,
	}
}

func createShift(c *ctx) (int, any) {
	var in struct {
		Start  *string `json:"start"`
		End    *string `json:"end"`
		Skill  *string `json:"skill"`
		Places *int    `json:"places"`
	}
	c.read(&in)
	require(in.Start != nil && in.End != nil && in.Skill != nil && in.Places != nil, 400, "start, end, skill and places are required")
	start, ok := parseTime(*in.Start)
	require(ok, 400, "start: YYYY-MM-DDTHH:MM at full quarters")
	end, ok := parseTime(*in.End)
	require(ok, 400, "end: YYYY-MM-DDTHH:MM at full quarters")
	dur := end - start
	require(dur >= 60 && dur <= 720, 400, "a shift lasts 1 to 12 hours")
	require(skillNames[*in.Skill], 400, "skill: bar, kitchen or till")
	require(*in.Places >= 1 && *in.Places <= 20, 400, "places: 1 to 20")
	id := c.insert("INSERT INTO shifts (start_min, end_min, skill, places, published) VALUES (?, ?, ?, ?, 0)",
		start, end, *in.Skill, *in.Places)
	return 201, c.view(c.shift(id))
}

func listShifts(c *ctx) (int, any) {
	q := c.r.URL.Query()
	where := []string{"1 = 1"}
	var args []any
	if c.role == "employee" {
		where = append(where, "published = 1")
	}
	if q.Has("from") {
		day, ok := parseDay(q.Get("from"))
		require(ok, 400, "from: YYYY-MM-DD")
		where = append(where, "start_min >= ?")
		args = append(args, day)
	}
	if q.Has("to") {
		day, ok := parseDay(q.Get("to"))
		require(ok, 400, "to: YYYY-MM-DD")
		where = append(where, "start_min < ?")
		args = append(args, day+dayMin)
	}
	if q.Has("skill") {
		require(skillNames[q.Get("skill")], 400, "skill: bar, kitchen or till")
		where = append(where, "skill = ?")
		args = append(args, q.Get("skill"))
	}
	if flag(q, "free") {
		where = append(where, "(SELECT count(*) FROM assignments a WHERE a.shift_id = shifts.id) < places")
	}
	if flag(q, "mine") {
		where = append(where, "EXISTS (SELECT 1 FROM assignments a WHERE a.shift_id = shifts.id AND a.user_id = ?)")
		args = append(args, c.uid)
	}
	order := "ASC"
	switch q.Get("sort") {
	case "", "start":
	case "-start":
		order = "DESC"
	default:
		fail(400, "sort: start or -start")
	}
	list := query(c, scanShift, "SELECT "+shiftCols+" FROM shifts WHERE "+strings.Join(where, " AND ")+
		" ORDER BY start_min "+order+", id "+order, args...)
	out := []shiftView{}
	for _, s := range list {
		out = append(out, c.view(s))
	}
	return 200, out
}

func getShift(c *ctx) (int, any) {
	s := c.visibleShift(c.pathID())
	return 200, c.view(s)
}

func publishShift(c *ctx) (int, any) {
	s := c.shift(c.pathID())
	c.exec("UPDATE shifts SET published = 1 WHERE id = ?", s.ID)
	s.Published = true
	return 200, c.view(s)
}

func deleteShift(c *ctx) (int, any) {
	s := c.shift(c.pathID())
	c.exec("DELETE FROM offers WHERE shift_id = ?", s.ID)
	c.exec("DELETE FROM assignments WHERE shift_id = ?", s.ID)
	c.exec("DELETE FROM shifts WHERE id = ?", s.ID)
	return 204, nil
}

// join checks the rules for the caller to take a place in s and fails otherwise.
func (c *ctx) join(s shiftRow) {
	require(slices.Contains(c.person(c.uid).Skills, s.Skill), 403, "you lack the skill "+s.Skill)
	var mine, taken int
	check(c.tx.QueryRow("SELECT count(*) FROM assignments WHERE shift_id = ? AND user_id = ?", s.ID, c.uid).Scan(&mine))
	require(mine == 0, 409, "you are already in this shift")
	check(c.tx.QueryRow("SELECT count(*) FROM assignments WHERE shift_id = ?", s.ID).Scan(&taken))
	require(taken < s.Places, 409, "no place is free")
	type span struct{ start, end int64 }
	others := query(c, func(r *sql.Rows) span {
		var sp span
		check(r.Scan(&sp.start, &sp.end))
		return sp
	}, "SELECT s.start_min, s.end_min FROM assignments a JOIN shifts s ON s.id = a.shift_id WHERE a.user_id = ?", c.uid)
	ws := weekStart(s.Start)
	mins := s.End - s.Start
	for _, o := range others {
		if o.start < s.End && s.Start < o.end {
			fail(409, "overlaps one of your shifts")
		}
		if o.end <= s.Start {
			require(s.Start-o.end >= restMin, 409, "less than 8 hours between two shifts")
		} else {
			require(o.start-s.End >= restMin, 409, "less than 8 hours between two shifts")
		}
		if o.start >= ws && o.start < ws+7*dayMin {
			mins += o.end - o.start
		}
	}
	require(mins <= weekMax, 409, "more than 40 hours in a week")
}

func takeShift(c *ctx) (int, any) {
	s := c.visibleShift(c.pathID())
	c.join(s)
	c.insert("INSERT INTO assignments (shift_id, user_id) VALUES (?, ?)", s.ID, c.uid)
	return 200, c.view(s)
}

func hours(c *ctx) (int, any) {
	q := c.r.URL.Query()
	require(q.Has("week"), 400, "week: YYYY-MM-DD is required")
	day, ok := parseDay(q.Get("week"))
	require(ok, 400, "week: YYYY-MM-DD")
	ws := weekStart(day)
	type row struct {
		Username string  `json:"username"`
		Shifts   int     `json:"shifts"`
		Hours    float64 `json:"hours"`
	}
	rows := query(c, func(r *sql.Rows) row {
		var x row
		var mins int64
		check(r.Scan(&x.Username, &x.Shifts, &mins))
		x.Hours = float64(mins) / 60
		return x
	}, `SELECT u.username, count(s.id), COALESCE(sum(s.end_min - s.start_min), 0)
		FROM users u
		LEFT JOIN assignments a ON a.user_id = u.id
		LEFT JOIN shifts s ON s.id = a.shift_id AND s.start_min >= ? AND s.start_min < ?
		WHERE u.role = 'employee' AND u.active = 1
		GROUP BY u.id ORDER BY u.username`, ws, ws+7*dayMin)
	return 200, rows
}

// --- offers

type offerRow struct {
	ID, ShiftID, FromID int64
	From                string
	ToID                sql.NullInt64
	To                  sql.NullString
	Status              string
}

type offerView struct {
	ID      int64   `json:"id"`
	ShiftID int64   `json:"shift_id"`
	From    string  `json:"from"`
	To      *string `json:"to"`
	Status  string  `json:"status"`
}

const offerSelect = `SELECT o.id, o.shift_id, o.from_id, f.username, o.to_id, t.username, o.status
	FROM offers o JOIN users f ON f.id = o.from_id LEFT JOIN users t ON t.id = o.to_id`

func scanOffer(r *sql.Rows) offerRow {
	var o offerRow
	check(r.Scan(&o.ID, &o.ShiftID, &o.FromID, &o.From, &o.ToID, &o.To, &o.Status))
	return o
}

func (o offerRow) view() offerView {
	v := offerView{ID: o.ID, ShiftID: o.ShiftID, From: o.From, Status: o.Status}
	if o.To.Valid {
		s := o.To.String
		v.To = &s
	}
	return v
}

func (o offerRow) visibleTo(uid int64) bool {
	return o.FromID == uid || !o.ToID.Valid || o.ToID.Int64 == uid
}

func (c *ctx) offer(id int64) offerRow {
	rows := query(c, scanOffer, offerSelect+" WHERE o.id = ?", id)
	require(len(rows) == 1, 404, "not found")
	return rows[0]
}

func (c *ctx) inShift(shiftID, uid int64) bool {
	var n int
	check(c.tx.QueryRow("SELECT count(*) FROM assignments WHERE shift_id = ? AND user_id = ?", shiftID, uid).Scan(&n))
	return n > 0
}

func createOffer(c *ctx) (int, any) {
	var in struct {
		To *string `json:"to"`
	}
	c.read(&in)
	s := c.visibleShift(c.pathID())
	var toID any
	if in.To != nil {
		var uid int64
		var role string
		var active bool
		err := c.tx.QueryRow("SELECT id, role, active FROM users WHERE username = ?", *in.To).Scan(&uid, &role, &active)
		if errors.Is(err, sql.ErrNoRows) {
			fail(400, "to: an active employee")
		}
		check(err)
		require(uid != c.uid && role == "employee" && active, 400, "to: an active employee")
		toID = uid
	}
	require(c.inShift(s.ID, c.uid), 409, "you are not in this shift")
	var open int
	check(c.tx.QueryRow("SELECT count(*) FROM offers WHERE shift_id = ? AND from_id = ? AND status = 'open'",
		s.ID, c.uid).Scan(&open))
	require(open == 0, 409, "you already have an open offer for this shift")
	id := c.insert("INSERT INTO offers (shift_id, from_id, to_id, status) VALUES (?, ?, ?, 'open')", s.ID, c.uid, toID)
	return 201, c.offer(id).view()
}

func listOffers(c *ctx) (int, any) {
	rows := query(c, scanOffer, offerSelect+
		" WHERE o.status = 'open' AND (o.from_id = ? OR o.to_id IS NULL OR o.to_id = ?) ORDER BY o.id", c.uid, c.uid)
	out := []offerView{}
	for _, o := range rows {
		out = append(out, o.view())
	}
	return 200, out
}

func acceptOffer(c *ctx) (int, any) {
	o := c.offer(c.pathID())
	require(o.visibleTo(c.uid), 404, "not found")
	require(o.FromID != c.uid, 409, "you cannot accept your own offer")
	require(o.Status == "open", 409, "offer is not open")
	s := c.shift(o.ShiftID)
	c.exec("DELETE FROM assignments WHERE shift_id = ? AND user_id = ?", s.ID, o.FromID)
	c.join(s)
	c.insert("INSERT INTO assignments (shift_id, user_id) VALUES (?, ?)", s.ID, c.uid)
	c.exec("UPDATE offers SET status = 'accepted' WHERE id = ?", o.ID)
	o.Status = "accepted"
	return 200, o.view()
}

func deleteOffer(c *ctx) (int, any) {
	o := c.offer(c.pathID())
	require(o.visibleTo(c.uid), 404, "not found")
	require(o.FromID == c.uid, 403, "not your offer")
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
	check(os.MkdirAll(dir, 0o755))

	var err error
	db, err = sql.Open("sqlite", "file:"+filepath.Join(dir, "data.db")+
		"?_pragma=busy_timeout(20000)&_pragma=journal_mode(WAL)&_pragma=synchronous(NORMAL)&_pragma=foreign_keys(1)")
	check(err)
	db.SetMaxOpenConns(1)

	for _, s := range schema {
		_, err := db.Exec(s)
		check(err)
	}

	dummyHash = hashPassword("dummy password")

	var n int
	check(db.QueryRow("SELECT count(*) FROM users WHERE username = 'admin'").Scan(&n))
	if n == 0 {
		_, err := db.Exec("INSERT INTO users (username, password, role, skills, active) VALUES ('admin', ?, 'manager', '[]', 1)",
			hashPassword(os.Getenv("ADMIN_PASSWORD")))
		check(err)
	}

	route("GET /health", false, "", func(c *ctx) (int, any) { return 200, "ok" })
	route("POST /login", false, "", login)
	route("POST /logout", true, "", logout)
	route("POST /people", true, "manager", createPerson)
	route("GET /people", true, "manager", listPeople)
	route("PATCH /people/{id}", true, "manager", patchPerson)
	route("POST /shifts", true, "manager", createShift)
	route("GET /shifts", true, "", listShifts)
	route("GET /shifts/{id}", true, "", getShift)
	route("POST /shifts/{id}/publish", true, "manager", publishShift)
	route("DELETE /shifts/{id}", true, "manager", deleteShift)
	route("POST /shifts/{id}/take", true, "employee", takeShift)
	route("POST /shifts/{id}/offer", true, "employee", createOffer)
	route("GET /hours", true, "manager", hours)
	route("GET /offers", true, "employee", listOffers)
	route("POST /offers/{id}/accept", true, "employee", acceptOffer)
	route("DELETE /offers/{id}", true, "employee", deleteOffer)
	route("/", false, "", func(c *ctx) (int, any) {
		fail(404, "not found")
		return 0, nil
	})

	log.Fatal(http.ListenAndServe("127.0.0.1:"+port, nil))
}
```