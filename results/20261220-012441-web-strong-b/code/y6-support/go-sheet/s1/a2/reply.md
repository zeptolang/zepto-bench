```go
package main

import (
	"cmp"
	"crypto/rand"
	"crypto/sha256"
	"crypto/subtle"
	"database/sql"
	"database/sql/driver"
	"encoding/json/v2"
	"fmt"
	"io"
	"log"
	"net/http"
	"net/url"
	"os"
	"reflect"
	"regexp"
	"runtime/debug"
	"slices"
	"strconv"
	"strings"
	"time"
	"unicode/utf8"

	"golang.org/x/crypto/bcrypt"
	"modernc.org/sqlite"
)

const schema = `
CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, password TEXT NOT NULL, role TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tokens (hash TEXT PRIMARY KEY, user_id INTEGER REFERENCES users ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS tickets (id INTEGER PRIMARY KEY,
	customer_id INTEGER NOT NULL REFERENCES users ON DELETE CASCADE,
	agent_id INTEGER REFERENCES users ON DELETE SET NULL,
	subject TEXT NOT NULL, priority TEXT NOT NULL, status TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS messages (id INTEGER PRIMARY KEY,
	ticket_id INTEGER NOT NULL REFERENCES tickets ON DELETE CASCADE,
	author TEXT NOT NULL, text TEXT NOT NULL, internal BOOLEAN NOT NULL);
CREATE TABLE IF NOT EXISTS ratings (ticket_id INTEGER PRIMARY KEY REFERENCES tickets ON DELETE CASCADE,
	stars INTEGER NOT NULL, comment TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS messages_ticket ON messages (ticket_id);
CREATE INDEX IF NOT EXISTS tickets_agent ON tickets (agent_id);
CREATE INDEX IF NOT EXISTS tokens_user ON tokens (user_id);`

const selectTickets = `SELECT t.id, t.subject, t.priority, t.status, cu.name, au.name,
	(SELECT count(*) FROM messages m WHERE m.ticket_id = t.id AND (m.internal = 0 OR ?))
	FROM tickets t JOIN users cu ON cu.id = t.customer_id LEFT JOIN users au ON au.id = t.agent_id `

// --- helpers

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

type Req struct {
	*http.Request
	*sql.Tx
	User int64
	Name string
	Role string
	Hash string
	Raw  []byte
}

var db *sql.DB
var adminKey string
var nobody = hash("nobody")
var username = regexp.MustCompile(`^[A-Za-z0-9_-]{3,30}$`)

// handle runs f in one transaction. Handlers stop by panicking; handle recovers and answers.
func handle(pattern string, status int, login bool, f func(c *Req) any) {
	http.HandleFunc(pattern, func(w http.ResponseWriter, r *http.Request) {
		send := func(status int, v any) {
			if status == http.StatusNoContent {
				w.WriteHeader(status)
				return
			}
			w.Header().Set("Content-Type", "application/json")
			w.WriteHeader(status)
			json.MarshalWrite(w, v)
		}
		defer func() {
			e := recover()
			if err, ok := e.(Error); ok {
				send(err.Status, err)
			} else if e != nil {
				log.Println(pattern, e, string(debug.Stack()))
				send(500, Error{Message: "internal error"})
			}
		}()
		raw, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 1<<20))
		if err != nil {
			io.CopyN(io.Discard, r.Body, 32<<20)
			panic(Error{413, "body over 1 MB"})
		}
		c := &Req{Request: r, Raw: raw}
		c.Tx = must(db.BeginTx(r.Context(), nil))
		defer c.Rollback()
		if login {
			token, ok := strings.CutPrefix(r.Header.Get("Authorization"), "Bearer ")
			require(ok && token != "", 401, "log in first")
			c.Hash = sha(token)
			err := c.QueryRow("SELECT u.id, u.name, u.role FROM tokens t JOIN users u ON u.id = t.user_id WHERE t.hash = ?",
				c.Hash).Scan(&c.User, &c.Name, &c.Role)
			if err == sql.ErrNoRows {
				panic(Error{401, "log in first"})
			}
			check(err)
		}
		out := f(c)
		check(c.Commit())
		send(status, out)
	})
}

// read fills v from the body. Missing fields keep their value; null anywhere is 400.
func (c *Req) read(v any) {
	var fields map[string]any
	err := json.Unmarshal(c.Raw, &fields)
	require(err == nil, 400, "invalid JSON or wrong type")
	for _, value := range fields {
		require(value != nil, 400, "null is not allowed")
	}
	err = json.Unmarshal(c.Raw, v, json.MatchCaseInsensitiveNames(true))
	require(err == nil, 400, "invalid JSON or wrong type")
}

func (c *Req) id(name string) int64 {
	n, _ := strconv.ParseInt(c.PathValue(name), 10, 64)
	return n
}

// insert returns the new rowid; a UNIQUE conflict gives 409.
func (c *Req) insert(conflict, query string, args ...any) (id int64) {
	err := c.QueryRow(query+" ON CONFLICT DO NOTHING RETURNING rowid", args...).Scan(&id)
	require(err != sql.ErrNoRows, 409, conflict)
	check(err)
	return id
}

// add inserts a row and returns its id.
func (c *Req) add(query string, args ...any) int64 {
	return must(must(c.Exec(query, args...)).LastInsertId())
}

// list reads rows into structs, columns in field order.
func list[T any](c *Req, query string, args ...any) (out []T) {
	out = []T{}
	rows := must(c.Query(query, args...))
	defer rows.Close()
	for rows.Next() {
		var item T
		v := reflect.ValueOf(&item).Elem()
		var targets []any
		for i := range v.NumField() {
			targets = append(targets, v.Field(i).Addr().Interface())
		}
		check(rows.Scan(targets...))
		out = append(out, item)
	}
	check(rows.Err())
	return out
}

func one[T any](c *Req, query string, args ...any) T {
	rows := list[T](c, query, args...)
	require(len(rows) > 0, 404, "not found")
	return rows[0]
}

func length(s string, lo, hi int) bool {
	n := utf8.RuneCountInString(s)
	return lo <= n && n <= hi
}

func sha(s string) string {
	return fmt.Sprintf("%x", sha256.Sum256([]byte(s)))
}

// bcrypt refuses over 72 bytes, hence sha.
func hash(password string) string {
	return string(must(bcrypt.GenerateFromPassword([]byte(sha(password)), bcrypt.DefaultCost)))
}

func b2i(b bool) int64 {
	if b {
		return 1
	}
	return 0
}

func intParam(q url.Values, name string, def, lo, hi int) int {
	s := q.Get(name)
	if s == "" {
		return def
	}
	n, err := strconv.Atoi(s)
	require(err == nil && n >= lo && n <= hi, 400, name+" out of range")
	return n
}

func (c *Req) need(role string) {
	require(c.Role == role, 403, role+" only")
}

func (c *Req) admin() {
	got := []byte(c.Header.Get("X-Admin-Key"))
	require(adminKey != "" && subtle.ConstantTimeCompare(got, []byte(adminKey)) == 1, 403, "admin key required")
}

// viewer is 1 for agents (who see internal notes), 0 for customers.
func (c *Req) viewer() int64 {
	if c.Role == "agent" {
		return 1
	}
	return 0
}

func (c *Req) countStatus(status string) int64 {
	var n int64
	check(c.QueryRow("SELECT count(*) FROM tickets WHERE status = ?", status).Scan(&n))
	return n
}

// --- types

type Account struct {
	ID       int64  `json:"id"`
	Username string `json:"username"`
	Role     string `json:"role"`
}

type Ticket struct {
	ID           int64   `json:"id"`
	Subject      string  `json:"subject"`
	Priority     string  `json:"priority"`
	Status       string  `json:"status"`
	Customer     string  `json:"customer"`
	Agent        *string `json:"agent"`
	MessageCount int64   `json:"message_count"`
}

type Message struct {
	ID       int64  `json:"id"`
	Author   string `json:"author"`
	Text     string `json:"text"`
	Internal bool   `json:"internal"`
}

type Rating struct {
	Stars   int    `json:"stars"`
	Comment string `json:"comment"`
}

type AgentStat struct {
	Agent        string   `json:"agent"`
	Tickets      int64    `json:"tickets"`
	AverageStars *float64 `json:"average_stars"`
}

type Report struct {
	Open         int64       `json:"open"`
	Waiting      int64       `json:"waiting"`
	Solved       int64       `json:"solved"`
	Closed       int64       `json:"closed"`
	AverageStars *float64    `json:"average_stars"`
	Agents       []AgentStat `json:"agents"`
}

// --- ticket loading

func (c *Req) ticket(id int64) Ticket {
	query := selectTickets + "WHERE t.id = ?"
	args := []any{c.viewer(), id}
	if c.Role != "agent" {
		query += " AND t.customer_id = ?"
		args = append(args, c.User)
	}
	return one[Ticket](c, query, args...)
}

// --- accounts

func (c *Req) account(role string) Account {
	var in struct{ Username, Password string }
	c.read(&in)
	require(username.MatchString(in.Username) && length(in.Password, 8, 100), 400, "invalid username or password")
	id := c.insert("username is taken", "INSERT INTO users (name, password, role) VALUES (?, ?, ?)",
		in.Username, hash(in.Password), role)
	return Account{ID: id, Username: in.Username, Role: role}
}

func register(c *Req) any {
	return c.account("customer")
}

func createAgent(c *Req) any {
	c.admin()
	return c.account("agent")
}

func deleteAgent(c *Req) any {
	c.admin()
	id := c.id("id")
	var n int64
	check(c.QueryRow("SELECT count(*) FROM users WHERE id = ? AND role = 'agent'", id).Scan(&n))
	require(n == 1, 404, "not found")
	must(c.Exec("UPDATE tickets SET agent_id = NULL WHERE agent_id = ?", id))
	must(c.Exec("DELETE FROM tokens WHERE user_id = ?", id))
	must(c.Exec("DELETE FROM users WHERE id = ?", id))
	return nil
}

func login(c *Req) any {
	var in struct{ Username, Password string }
	c.read(&in)
	require(in.Username != "" && in.Password != "", 400, "username and password required")
	var id int64
	stored := nobody
	err := c.QueryRow("SELECT id, password FROM users WHERE name = ?", in.Username).Scan(&id, &stored)
	if err != nil && err != sql.ErrNoRows {
		check(err)
	}
	ok := bcrypt.CompareHashAndPassword([]byte(stored), []byte(sha(in.Password))) == nil
	require(err == nil && ok, 401, "wrong username or password")
	token := rand.Text()
	must(c.Exec("INSERT INTO tokens (hash, user_id) VALUES (?, ?)", sha(token), id))
	return map[string]any{"token": token}
}

func logout(c *Req) any {
	must(c.Exec("DELETE FROM tokens WHERE hash = ?", c.Hash))
	return nil
}

// --- tickets

func createTicket(c *Req) any {
	c.need("customer")
	in := struct{ Subject, Text, Priority string }{Priority: "normal"}
	c.read(&in)
	require(length(in.Subject, 1, 120), 400, "subject: 1 to 120 characters")
	require(length(in.Text, 1, 5000), 400, "text: 1 to 5000 characters")
	require(slices.Contains([]string{"low", "normal", "high"}, in.Priority), 400, "priority: low, normal or high")
	id := c.add("INSERT INTO tickets (customer_id, subject, priority, status) VALUES (?, ?, ?, 'open')",
		c.User, in.Subject, in.Priority)
	c.add("INSERT INTO messages (ticket_id, author, text, internal) VALUES (?, ?, ?, 0)", id, c.Name, in.Text)
	return c.ticket(id)
}

func listTickets(c *Req) any {
	q := c.URL.Query()
	status, priority := q.Get("status"), q.Get("priority")
	require(status == "" || slices.Contains([]string{"open", "waiting", "solved", "closed"}, status), 400, "invalid status")
	require(priority == "" || slices.Contains([]string{"low", "normal", "high"}, priority), 400, "invalid priority")
	order := map[string]string{
		"newest":   "t.id DESC",
		"priority": "CASE t.priority WHEN 'high' THEN 0 WHEN 'normal' THEN 1 ELSE 2 END, t.id",
	}[cmp.Or(q.Get("sort"), "newest")]
	require(order != "", 400, "sort: newest or priority")
	limit := intParam(q, "limit", 20, 1, 100)
	offset := intParam(q, "offset", 0, 0, 1<<30)

	var conds []string
	var args []any
	if c.Role != "agent" {
		conds = append(conds, "t.customer_id = ?")
		args = append(args, c.User)
	}
	if status != "" {
		conds = append(conds, "t.status = ?")
		args = append(args, status)
	}
	if priority != "" {
		conds = append(conds, "t.priority = ?")
		args = append(args, priority)
	}
	if agent := q.Get("agent"); agent != "" {
		conds = append(conds, "au.name = ?")
		args = append(args, agent)
	}
	if text := q.Get("q"); text != "" {
		conds = append(conds, "(contains(t.subject, ?) OR EXISTS (SELECT 1 FROM messages m WHERE m.ticket_id = t.id AND (m.internal = 0 OR ?) AND contains(m.text, ?)))")
		args = append(args, text, c.viewer(), text)
	}
	where := ""
	if len(conds) > 0 {
		where = " WHERE " + strings.Join(conds, " AND ")
	}
	var total int64
	check(c.QueryRow("SELECT count(*) FROM tickets t LEFT JOIN users au ON au.id = t.agent_id"+where, args...).Scan(&total))
	page := append([]any{c.viewer()}, args...)
	page = append(page, limit, offset)
	tickets := list[Ticket](c, selectTickets+where+" ORDER BY "+order+" LIMIT ? OFFSET ?", page...)
	return map[string]any{"total": total, "tickets": tickets}
}

func getTicket(c *Req) any {
	t := c.ticket(c.id("id"))
	messages := list[Message](c,
		"SELECT id, author, text, internal FROM messages WHERE ticket_id = ? AND (internal = 0 OR ?) ORDER BY id",
		t.ID, c.viewer())
	return map[string]any{
		"id":            t.ID,
		"subject":       t.Subject,
		"priority":      t.Priority,
		"status":        t.Status,
		"customer":      t.Customer,
		"agent":         t.Agent,
		"message_count": t.MessageCount,
		"messages":      messages,
	}
}

func postMessage(c *Req) any {
	t := c.ticket(c.id("id"))
	var in struct {
		Text     string
		Internal bool
	}
	c.read(&in)
	require(length(in.Text, 1, 5000), 400, "text: 1 to 5000 characters")
	require(c.Role == "agent" || !in.Internal, 403, "internal notes are for agents")
	require(t.Status != "closed", 409, "ticket is closed")
	id := c.add("INSERT INTO messages (ticket_id, author, text, internal) VALUES (?, ?, ?, ?)",
		t.ID, c.Name, in.Text, b2i(in.Internal))
	if !in.Internal {
		status := "open"
		if c.Role == "agent" {
			status = "waiting"
		}
		must(c.Exec("UPDATE tickets SET status = ? WHERE id = ?", status, t.ID))
	}
	return Message{ID: id, Author: c.Name, Text: in.Text, Internal: in.Internal}
}

func claim(c *Req) any {
	c.need("agent")
	t := c.ticket(c.id("id"))
	require(t.Agent == nil, 409, "ticket already has an agent")
	require(t.Status == "open" || t.Status == "waiting", 409, "ticket is solved or closed")
	var n int64
	check(c.QueryRow("SELECT count(*) FROM tickets WHERE agent_id = ? AND status IN ('open', 'waiting')", c.User).Scan(&n))
	require(n < 5, 409, "you already have 5 open or waiting tickets")
	must(c.Exec("UPDATE tickets SET agent_id = ? WHERE id = ?", c.User, t.ID))
	return c.ticket(t.ID)
}

func solve(c *Req) any {
	c.need("agent")
	t := c.ticket(c.id("id"))
	require(t.Status == "open" || t.Status == "waiting", 409, "ticket is not open or waiting")
	must(c.Exec("UPDATE tickets SET status = 'solved' WHERE id = ?", t.ID))
	return c.ticket(t.ID)
}

func closeTicket(c *Req) any {
	t := c.ticket(c.id("id"))
	require(t.Status != "closed", 409, "ticket is already closed")
	must(c.Exec("UPDATE tickets SET status = 'closed' WHERE id = ?", t.ID))
	return c.ticket(t.ID)
}

func rate(c *Req) any {
	c.need("customer")
	t := c.ticket(c.id("id"))
	var in struct {
		Stars   int
		Comment string
	}
	c.read(&in)
	require(in.Stars >= 1 && in.Stars <= 5, 400, "stars: 1 to 5")
	require(length(in.Comment, 0, 500), 400, "comment: up to 500 characters")
	require(t.Status == "solved" || t.Status == "closed", 409, "ticket is not solved or closed")
	c.insert("you have rated this ticket", "INSERT INTO ratings (ticket_id, stars, comment) VALUES (?, ?, ?)",
		t.ID, in.Stars, in.Comment)
	return Rating{Stars: in.Stars, Comment: in.Comment}
}

// --- report

func report(c *Req) any {
	c.need("agent")
	r := Report{
		Open:    c.countStatus("open"),
		Waiting: c.countStatus("waiting"),
		Solved:  c.countStatus("solved"),
		Closed:  c.countStatus("closed"),
		Agents: list[AgentStat](c, `SELECT u.name, count(t.id), round(avg(r.stars), 2)
			FROM users u
			LEFT JOIN tickets t ON t.agent_id = u.id
			LEFT JOIN ratings r ON r.ticket_id = t.id
			WHERE u.role = 'agent'
			GROUP BY u.id
			ORDER BY u.name`),
	}
	check(c.QueryRow("SELECT round(avg(stars), 2) FROM ratings").Scan(&r.AverageStars))
	return r
}

func main() {
	if len(os.Args) != 3 {
		log.Fatal("usage: service PORT DATADIR")
	}
	adminKey = os.Getenv("ADMIN_KEY")
	sqlite.MustRegisterDeterministicScalarFunction("contains", 2, func(_ *sqlite.FunctionContext, a []driver.Value) (driver.Value, error) {
		return strings.Contains(strings.ToLower(a[0].(string)), strings.ToLower(a[1].(string))), nil
	})
	check(os.MkdirAll(os.Args[2], 0o755))
	db = must(sql.Open("sqlite", "file:"+os.Args[2]+"/data.db?_txlock=immediate&_pragma=busy_timeout(20000)"+
		"&_pragma=journal_mode(WAL)&_pragma=synchronous(NORMAL)&_pragma=foreign_keys(1)"))
	db.SetMaxOpenConns(16)
	db.SetMaxIdleConns(16)
	must(db.Exec(schema))

	handle("/", 404, false, func(c *Req) any { panic(Error{404, "not found"}) })
	handle("GET /health", 200, false, func(c *Req) any { return "ok" })
	handle("POST /register", 201, false, register)
	handle("POST /agents", 201, false, createAgent)
	handle("DELETE /agents/{id}", 204, false, deleteAgent)
	handle("POST /login", 200, false, login)
	handle("POST /logout", 204, true, logout)
	handle("POST /tickets", 201, true, createTicket)
	handle("GET /tickets", 200, true, listTickets)
	handle("GET /tickets/{id}", 200, true, getTicket)
	handle("POST /tickets/{id}/messages", 201, true, postMessage)
	handle("POST /tickets/{id}/claim", 200, true, claim)
	handle("POST /tickets/{id}/solve", 200, true, solve)
	handle("POST /tickets/{id}/close", 200, true, closeTicket)
	handle("POST /tickets/{id}/rating", 201, true, rate)
	handle("GET /report", 200, true, report)

	log.Fatal((&http.Server{Addr: "127.0.0.1:" + os.Args[1], ReadTimeout: time.Minute}).ListenAndServe())
}
```