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
	Places    int      `json:"places