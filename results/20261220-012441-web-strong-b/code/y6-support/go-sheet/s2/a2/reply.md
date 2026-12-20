```go
package main

import (
	"crypto/rand"
	"crypto/sha256"
	"crypto/subtle"
	"database/sql"
	"database/sql/driver"
	"encoding/json/v2"
	"fmt"
	"io"
	"log"
	"math"
	"net/http"
	"os"
	"regexp"
	"runtime/debug"
	"strconv"
	"strings"
	"time"
	"unicode/utf8"

	"golang.org/x/crypto/bcrypt"
	"modernc.org/sqlite"
)

const schema = `
CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, password TEXT NOT NULL,
	role TEXT NOT NULL, deleted BOOLEAN NOT NULL DEFAULT FALSE);
CREATE TABLE IF NOT EXISTS tokens (hash TEXT PRIMARY KEY, user_id INTEGER REFERENCES users ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS tickets (id INTEGER PRIMARY KEY, subject TEXT NOT NULL, priority TEXT NOT NULL,
	status TEXT NOT NULL, customer_id INTEGER NOT NULL REFERENCES users, agent_id INTEGER REFERENCES users);
CREATE TABLE IF NOT EXISTS messages (id INTEGER PRIMARY KEY, ticket_id INTEGER NOT NULL REFERENCES tickets ON DELETE CASCADE,
	author_id INTEGER NOT NULL REFERENCES users, text TEXT NOT NULL, internal BOOLEAN NOT NULL);
CREATE TABLE IF NOT EXISTS ratings (ticket_id INTEGER PRIMARY KEY REFERENCES tickets ON DELETE CASCADE,
	stars INTEGER NOT NULL, comment TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS tickets_agent ON tickets (agent_id);
CREATE INDEX IF NOT EXISTS tickets_customer ON tickets (customer_id);
CREATE INDEX IF NOT EXISTS messages_ticket ON messages (ticket_id);`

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
	Role string
	Name string
	Body []byte
}

var db *sql.DB

// handle runs f inside one transaction. Handlers stop by panicking with Error.
func handle(pattern string, status int, auth bool, f func(c *Req) any) {
	http.HandleFunc(pattern, func(w http.ResponseWriter, r *http.Request) {
		send := func(status int, v any) {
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
		body, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 1<<20))
		if err != nil {
			io.CopyN(io.Discard, r.Body, 32<<20)
			panic(Error{413, "body over 1 MB"})
		}
		c := &Req{Request: r, Body: body}
		c.Tx = must(db.BeginTx(r.Context(), &sql.TxOptions{ReadOnly: r.Method == http.MethodGet}))
		defer c.Rollback()
		if auth {
			err := c.QueryRow(`SELECT u.id, u.name, u.role FROM tokens t JOIN users u ON u.id = t.user_id
				WHERE t.hash = ? AND NOT u.deleted`, sha(bearer(r))).Scan(&c.User, &c.Name, &c.Role)
			if err == sql.ErrNoRows {
				panic(Error{401, "log in first"})
			}
			check(err)
		}
		out := f(c)
		check(c.Commit())
		if status == http.StatusNoContent {
			w.WriteHeader(status)
			return
		}
		send(status, out)
	})
}

func bearer(r *http.Request) string {
	return strings.TrimPrefix(r.Header.Get("Authorization"), "Bearer ")
}

func (c *Req) read(v any) {
	err := json.Unmarshal(c.Body, v)
	require(err == nil, 400, "invalid JSON or wrong type")
}

func (c *Req) id() int64 {
	n, _ := strconv.ParseInt(c.PathValue("id"), 10, 64)
	return n
}

// insert returns the new rowid; a UNIQUE conflict gives 409.
func (c *Req) insert(conflict, query string, args ...any) (id int64) {
	err := c.QueryRow(query+" ON CONFLICT DO NOTHING RETURNING rowid", args...).Scan(&id)
	require(err != sql.ErrNoRows, 409, conflict)
	check(err)
	return id
}

func (c *Req) exec(query string, args ...any) {
	_, err := c.Exec(query, args...)
	check(err)
}

func (c *Req) count(query string, args ...any) (n int64) {
	check(c.QueryRow(query, args...).Scan(&n))
	return n
}

func (c *Req) need(role string) {
	require(c.Role == role, 403, "only "+role+"s can do this")
}

func (c *Req) admin() {
	key := os.Getenv("ADMIN_KEY")
	got := c.Header.Get("X-Admin-Key")
	require(key != "" && subtle.ConstantTimeCompare([]byte(got), []byte(key)) == 1, 403, "admin key required")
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

func asText(v driver.Value) string {
	switch v := v.(type) {
	case string:
		return v
	case []byte:
		return string(v)
	}
	return ""
}

func round2(v *float64) *float64 {
	if v == nil {
		return nil
	}
	r := math.Round(*v*100) / 100
	return &r
}

// --- types

var (
	usernameRE = regexp.MustCompile(`^[A-Za-z0-9_-]{3,30}$`)
	nobody     = hash("nobody")
	statuses   = map[string]bool{"open": true, "waiting": true, "solved": true, "closed": true}
	priorities = map[string]bool{"low": true, "normal": true, "high": true}
	orders     = map[string]string{
		"newest":   "t.id DESC",
		"priority": "CASE t.priority WHEN 'high' THEN 0 WHEN 'normal' THEN 1 ELSE 2 END, t.id",
	}
)

type Account struct {
	ID       int64  `json:"id"`
	Username string `json:"username"`
	Role     string `json:"role"`
}

type TokenOut struct {
	Token string `json:"token"`
}

type creds struct {
	Username *string `json:"username"`
	Password *string `json:"password"`
}

type Ticket struct {
	ID           int64   `json:"id"`
	Subject      string  `json:"subject"`
	Priority     string  `json:"priority"`
	Status       string  `json:"status"`
	Customer     string  `json:"customer"`
	Agent        *string `json:"agent"`
	MessageCount int64   `json:"message_count"`
	CustomerID   int64   `json:"-"`
}

type TicketView struct {
	ID           int64     `json:"id"`
	Subject      string    `json:"subject"`
	Priority     string    `json:"priority"`
	Status       string    `json:"status"`
	Customer     string    `json:"customer"`
	Agent        *string   `json:"agent"`
	MessageCount int64     `json:"message_count"`
	Messages     []Message `json:"messages"`
}

func (t Ticket) withMessages(m []Message) TicketView {
	return TicketView{
		ID:           t.ID,
		Subject:      t.Subject,
		Priority:     t.Priority,
		Status:       t.Status,
		Customer:     t.Customer,
		Agent:        t.Agent,
		MessageCount: t.MessageCount,
		Messages:     m,
	}
}

type Message struct {
	ID       int64  `json:"id"`
	Author   string `json:"author"`
	Text     string `json:"text"`
	Internal bool   `json:"internal"`
}

type ListOut struct {
	Total   int64    `json:"total"`
	Tickets []Ticket `json:"tickets"`
}

type Rating struct {
	Stars   int64  `json:"stars"`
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

// --- ticket queries

const ticketFrom = " FROM tickets t JOIN users cu ON cu.id = t.customer_id LEFT JOIN users au ON au.id = t.agent_id"

// visible: customers never see internal notes, not in counts, not in search, not in messages.
func (c *Req) visible() string {
	if c.Role == "agent" {
		return ""
	}
	return " AND NOT m.internal"
}

func (c *Req) selectCols() string {
	return "SELECT t.id, t.subject, t.priority, t.status, t.customer_id, cu.name, au.name, " +
		"(SELECT count(*) FROM messages m WHERE m.ticket_id = t.id" + c.visible() + ")"
}

func (c *Req) queryTickets(query string, args ...any) []Ticket {
	rows := must(c.Query(query, args...))
	defer rows.Close()
	out := []Ticket{}
	for rows.Next() {
		var t Ticket
		check(rows.Scan(&t.ID, &t.Subject, &t.Priority, &t.Status, &t.CustomerID, &t.Customer, &t.Agent, &t.MessageCount))
		out = append(out, t)
	}
	check(rows.Err())
	return out
}

// ticket loads a ticket visible to the caller; otherwise 404.
func (c *Req) ticket(id int64) Ticket {
	rows := c.queryTickets(c.selectCols()+ticketFrom+" WHERE t.id = ?", id)
	require(len(rows) == 1 && (c.Role == "agent" || rows[0].CustomerID == c.User), 404, "not found")
	return rows[0]
}

func (c *Req) messages(ticketID int64) []Message {
	rows := must(c.Query(`SELECT m.id, u.name, m.text, m.internal FROM messages m
		JOIN users u ON u.id = m.author_id WHERE m.ticket_id = ?`+c.visible()+` ORDER BY m.id`, ticketID))
	defer rows.Close()
	out := []Message{}
	for rows.Next() {
		var m Message
		check(rows.Scan(&m.ID, &m.Author, &m.Text, &m.Internal))
		out = append(out, m)
	}
	check(rows.Err())
	return out
}

// --- accounts

func (c *Req) credentials() (string, string) {
	var in creds
	c.read(&in)
	require(in.Username != nil && in.Password != nil, 400, "username and password are required")
	require(usernameRE.MatchString(*in.Username) && length(*in.Password, 8, 100), 400,
		"username: 3-30 letters, digits, _ or -; password: 8-100 characters")
	return *in.Username, *in.Password
}

func (c *Req) account(role string) Account {
	username, password := c.credentials()
	id := c.insert("username is taken", "INSERT INTO users (name, password, role) VALUES (?, ?, ?)",
		username, hash(password), role)
	return Account{ID: id, Username: username, Role: role}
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
	id := c.id()
	require(c.count("SELECT count(*) FROM users WHERE id = ? AND role = 'agent' AND NOT deleted", id) == 1,
		404, "not found")
	c.exec("UPDATE tickets SET agent_id = NULL WHERE agent_id = ?", id)
	c.exec("DELETE FROM tokens WHERE user_id = ?", id)
	c.exec("UPDATE users SET deleted = TRUE WHERE id = ?", id)
	return nil
}

func login(c *Req) any {
	var in creds
	c.read(&in)
	require(in.Username != nil && in.Password != nil, 400, "username and password are required")
	var id int64
	stored := nobody
	found := true
	err := c.QueryRow("SELECT id, password FROM users WHERE name = ? AND NOT deleted", *in.Username).Scan(&id, &stored)
	if err == sql.ErrNoRows {
		found = false
		stored = nobody
	} else {
		check(err)
	}
	ok := bcrypt.CompareHashAndPassword([]byte(stored), []byte(sha(*in.Password))) == nil
	require(found && ok, 401, "wrong username or password")
	token := rand.Text()
	c.exec("INSERT INTO tokens (hash, user_id) VALUES (?, ?)", sha(token), id)
	return TokenOut{Token: token}
}

func logout(c *Req) any {
	c.exec("DELETE FROM tokens WHERE hash = ?", sha(bearer(c.Request)))
	return nil
}

// --- tickets

func createTicket(c *Req) any {
	c.need("customer")
	priority := "normal"
	var in struct {
		Subject  *string `json:"subject"`
		Text     *string `json:"text"`
		Priority *string `json:"priority"`
	}
	in.Priority = &priority
	c.read(&in)
	require(in.Subject != nil && in.Text != nil, 400, "subject and text are required")
	require(length(*in.Subject, 1, 120), 400, "subject: 1 to 120 characters")
	require(length(*in.Text, 1, 5000), 400, "text: 1 to 5000 characters")
	require(in.Priority != nil && priorities[*in.Priority], 400, "priority: low, normal or high")
	id := c.insert("", "INSERT INTO tickets (subject, priority, status, customer_id) VALUES (?, ?, 'open', ?)",
		*in.Subject, *in.Priority, c.User)
	c.insert("", "INSERT INTO messages (ticket_id, author_id, text, internal) VALUES (?, ?, ?, FALSE)",
		id, c.User, *in.Text)
	return c.ticket(id)
}

func listTickets(c *Req) any {
	q := c.URL.Query()
	var where []string
	var args []any
	if c.Role != "agent" {
		where = append(where, "t.customer_id = ?")
		args = append(args, c.User)
	}
	if v := q.Get("status"); v != "" {
		require(statuses[v], 400, "status: open, waiting, solved or closed")
		where = append(where, "t.status = ?")
		args = append(args, v)
	}
	if v := q.Get("priority"); v != "" {
		require(priorities[v], 400, "priority: low, normal or high")
		where = append(where, "t.priority = ?")
		args = append(args, v)
	}
	if v := q.Get("agent"); v != "" {
		where = append(where, "au.name = ?")
		args = append(args, v)
	}
	if v := q.Get("q"); v != "" {
		where = append(where, "(contains(t.subject, ?) OR EXISTS (SELECT 1 FROM messages m WHERE m.ticket_id = t.id AND contains(m.text, ?)"+c.visible()+"))")
		args = append(args, v, v)
	}
	sortBy := q.Get("sort")
	if sortBy == "" {
		sortBy = "newest"
	}
	order, ok := orders[sortBy]
	require(ok, 400, "sort: newest or priority")
	limit, offset := 20, 0
	if v := q.Get("limit"); v != "" {
		n, err := strconv.Atoi(v)
		require(err == nil && n >= 1 && n <= 100, 400, "limit: 1 to 100")
		limit = n
	}
	if v := q.Get("offset"); v != "" {
		n, err := strconv.Atoi(v)
		require(err == nil && n >= 0, 400, "offset: 0 or more")
		offset = n
	}
	w := ""
	if len(where) > 0 {
		w = " WHERE " + strings.Join(where, " AND ")
	}
	total := c.count("SELECT count(*)"+ticketFrom+w, args...)
	tickets := c.queryTickets(c.selectCols()+ticketFrom+w+" ORDER BY "+order+" LIMIT ? OFFSET ?",
		append(args, limit, offset)...)
	return ListOut{Total: total, Tickets: tickets}
}

func getTicket(c *Req) any {
	t := c.ticket(c.id())
	return t.withMessages(c.messages(t.ID))
}

func postMessage(c *Req) any {
	t := c.ticket(c.id())
	internal := false
	var in struct {
		Text     *string `json:"text"`
		Internal *bool   `json:"internal"`
	}
	in.Internal = &internal
	c.read(&in)
	require(in.Text != nil && length(*in.Text, 1, 5000), 400, "text: 1 to 5000 characters")
	require(in.Internal != nil, 400, "internal: true or false")
	require(!*in.Internal || c.Role == "agent", 403, "only agents can write internal notes")
	require(t.Status != "closed", 409, "ticket is closed")
	msgID := c.insert("", "INSERT INTO messages (ticket_id, author_id, text, internal) VALUES (?, ?, ?, ?)",
		t.ID, c.User, *in.Text, *in.Internal)
	if !*in.Internal {
		status := "open"
		if c.Role == "agent" {
			status = "waiting"
		}
		c.exec("UPDATE tickets SET status = ? WHERE id = ?", status, t.ID)
	}
	return Message{ID: msgID, Author: c.Name, Text: *in.Text, Internal: *in.Internal}
}

func claim(c *Req) any {
	c.need("agent")
	t := c.ticket(c.id())
	require(t.Agent == nil, 409, "ticket already has an agent")
	require(t.Status == "open" || t.Status == "waiting", 409, "ticket is solved or closed")
	require(c.count("SELECT count(*) FROM tickets WHERE agent_id = ? AND status IN ('open', 'waiting')", c.User) < 5,
		409, "you already have 5 open or waiting tickets")
	c.exec("UPDATE tickets SET agent_id = ? WHERE id = ?", c.User, t.ID)
	return c.ticket(t.ID)
}

func solve(c *Req) any {
	c.need("agent")
	t := c.ticket(c.id())
	require(t.Status == "open" || t.Status == "waiting", 409, "only open or waiting tickets can be solved")
	c.exec("UPDATE tickets SET status = 'solved' WHERE id = ?", t.ID)
	return c.ticket(t.ID)
}

func closeTicket(c *Req) any {
	t := c.ticket(c.id())
	require(t.Status != "closed", 409, "ticket is already closed")
	c.exec("UPDATE tickets SET status = 'closed' WHERE id = ?", t.ID)
	return c.ticket(t.ID)
}

func rate(c *Req) any {
	c.need("customer")
	t := c.ticket(c.id())
	comment := ""
	var in struct {
		Stars   *int64  `json:"stars"`
		Comment *string `json:"comment"`
	}
	in.Comment = &comment
	c.read(&in)
	require(in.Stars != nil && *in.Stars >= 1 && *in.Stars <= 5, 400, "stars: 1 to 5")
	require(in.Comment != nil && length(*in.Comment, 0, 500), 400, "comment: up to 500 characters")
	require(t.Status == "solved" || t.Status == "closed", 409, "ticket is not solved or closed")
	c.insert("you have rated this ticket", "INSERT INTO ratings (ticket_id, stars, comment) VALUES (?, ?, ?)",
		t.ID, *in.Stars, *in.Comment)
	return Rating{Stars: *in.Stars, Comment: *in.Comment}
}

// --- report

func report(c *Req) any {
	c.need("agent")
	out := Report{Agents: []AgentStat{}}
	counts := map[string]int64{}
	func() {
		rows := must(c.Query("SELECT status, count(*) FROM tickets GROUP BY status"))
		defer rows.Close()
		for rows.Next() {
			var status string
			var n int64
			check(rows.Scan(&status, &n))
			counts[status] = n
		}
		check(rows.Err())
	}()
	out.Open, out.Waiting, out.Solved, out.Closed = counts["open"], counts["waiting"], counts["solved"], counts["closed"]

	var avg *float64
	check(c.QueryRow("SELECT avg(stars) FROM ratings").Scan(&avg))
	out.AverageStars = round2(avg)

	func() {
		rows := must(c.Query(`SELECT u.name,
			(SELECT count(*) FROM tickets t WHERE t.agent_id = u.id),
			(SELECT avg(r.stars) FROM ratings r JOIN tickets t ON t.id = r.ticket_id WHERE t.agent_id = u.id)
			FROM users u WHERE u.role = 'agent' AND NOT u.deleted ORDER BY u.name`))
		defer rows.Close()
		for rows.Next() {
			var a AgentStat
			var agentAvg *float64
			check(rows.Scan(&a.Agent, &a.Tickets, &agentAvg))
			a.AverageStars = round2(agentAvg)
			out.Agents = append(out.Agents, a)
		}
		check(rows.Err())
	}()
	return out
}

func main() {
	sqlite.MustRegisterDeterministicScalarFunction("contains", 2, func(_ *sqlite.FunctionContext, a []driver.Value) (driver.Value, error) {
		return strings.Contains(strings.ToLower(asText(a[0])), strings.ToLower(asText(a[1]))), nil
	})
	check(os.MkdirAll(os.Args[2], 0o755))
	db = must(sql.Open("sqlite", "file:"+os.Args[2]+"/data.db?_txlock=immediate&_pragma=busy_timeout(20000)"+
		"&_pragma=journal_mode(WAL)&_pragma=synchronous(NORMAL)&_pragma=foreign_keys(1)"))
	db.SetMaxIdleConns(64)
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