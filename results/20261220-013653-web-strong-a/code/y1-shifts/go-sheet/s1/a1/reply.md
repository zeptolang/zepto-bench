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
	require(err != sql.ErrNo