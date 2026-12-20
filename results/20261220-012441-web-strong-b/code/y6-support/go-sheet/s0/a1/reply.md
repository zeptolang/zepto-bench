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
	"slices"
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
	author_id INTEGER NOT NULL REFERENCES users, text TEXT NOT NULL, internal BOOLEAN NOT NULL DEFAULT FALSE);
CREATE TABLE IF NOT EXISTS ratings (ticket_id INTEGER PRIMARY KEY REFERENCES tickets ON DELETE CASCADE,
	stars INTEGER NOT NULL, comment TEXT NOT NULL);`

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

const (
	anyUser      = "any"
	agentRole    = "agent"
	customerRole = "customer"
)

var priorities = []string{"low", "normal", "high"}

const priorityOrder = "CASE t.priority WHEN 'high' THEN 0 WHEN 'normal' THEN 1 ELSE 2 END, t.id"

type Req struct {
	*http.Request
	*sql.Tx
	User  int64
	Name  string
	Role  string
	Token string
	Body  []byte
}

var db *sql.DB

// handle registers a route. role is "" for no login, "any" for any logged-in user,
// or "agent"/"customer" for that role only. f runs in one transaction.
func handle(pattern string, status int, role string, f func(c *Req) any) {
	http.HandleFunc(pattern, func(w http.ResponseWriter, r *http.Request) {
		send := func(code int, v any) {
			if code == http.StatusNoContent {
				w.WriteHeader(code)
				return
			}
			w.Header().Set("Content-Type", "application/json")
			w.WriteHeader(code)
			if err := json.MarshalWrite(w, v); err != nil {
				log.Println(pattern, err)
			}
		}
		defer func() {
			e := recover()
			if err, ok := e.(Error); ok {
				send(err.Status, err)
			} else if e != nil {
				log.Println(pattern, e, string(debug.Stack()))
				send(http.StatusInternalServerError, Error{500, "internal error"})
			}
		}()
		body, err := io.ReadAll(io.LimitReader(r.Body, 1<<20+1))
		require(err == nil, 400, "cannot read body")
		require(len(body) <= 1<<20, 413, "body over 1 MB")

		c := &Req{Request: r, Body: body}
		c.Tx = must(db.BeginTx(r.Context(), &sql.TxOptions{ReadOnly: r.Method == http.MethodGet}))
		defer c.Rollback()
		if role != "" {
			c.Token = sha(strings.TrimPrefix(r.Header.Get("Authorization"), "Bearer "))
			err := c.QueryRow(`SELECT users.id, users.name, users.role FROM tokens
				JOIN users ON users.id = tokens.user_id
				WHERE tokens.hash = ? AND NOT users.deleted`, c.Token).Scan(&c.User, &c.Name, &c.Role)
			if err == sql.ErrNoRows {
				panic(Error{401, "log in first"})
			}
			check(err)
			require(role == anyUser || role == c.Role, 403, "not allowed for your role")
		}
		out := f(c)
		check(c.Commit())
		send(status, out)
	})
}

// read decodes the JSON body. Any top-level null is a 400; unknown fields are ignored.
func (c *Req) read(v any) {
	var raw map[string]any
	require(json.Unmarshal(c.Body, &raw) == nil && raw != nil, 400, "invalid JSON or wrong type")
	for _, value := range raw {
		require(value != nil, 400, "null is not allowed")
	}
	require(json.Unmarshal(c.Body, v, json.MatchCaseInsensitiveNames(true)) == nil, 400, "invalid JSON or wrong type")
}

func (c *Req) id(name string) int64 {
	n, _ := strconv.ParseInt(c.PathValue(name), 10, 64)
	return n
}

func (c *Req) insertID(conflict, query string, args ...any) (id int64) {
	err := c.QueryRow(query+" ON CONFLICT DO NOTHING RETURNING id", args...).Scan(&id)
	require(err != sql.ErrNoRows, 409, conflict)
	check(err)
	return id
}

func (c *Req) exec(query string, args ...any) {
	_, err := c.Exec(query, args...)
	check(err)
}

func (c *Req) admin() {
	key := os.Getenv("ADMIN_KEY")
	got := c.Header.Get("X-Admin-Key")
	require(key != "" && subtle.ConstantTimeCompare([]byte(key), []byte(got)) == 1, 403, "admin key required")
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

func intParam(s string, def int) int {
	if s == "" {
		return def
	}
	n, err := strconv.Atoi(s)
	require(err == nil, 400, "invalid number")
	return n
}

func rounded(n sql.NullFloat64) *float64 {
	if !n.Valid {
		return nil
	}
	v := math.Round(n.Float64*100) / 100
	return &v
}

// --- accounts

var usernamePattern = regexp.MustCompile(`^[A-Za-z0-9_-]{3,30}$`)

// used when the user is unknown, so that login takes the same time
var nobody = hash("nobody")

type Account struct {
	ID       int64  `json:"id"`
	Username string `json:"username"`
	Role     string `json:"role"`
}

func (c *Req) newAccount(role string) Account {
	var in struct {
		Username *string `json:"username"`
		Password *string `json:"password"`
	}
	c.read(&in)
	require(in.Username != nil && in.Password != nil, 400, "username and password are required")
	require(usernamePattern.MatchString(*in.Username), 400, "username: 3-30 letters, digits, _ or -")
	require(length(*in.Password, 8, 100), 400, "password: 8 to 100 characters")
	id := c.insertID("username is taken",
		"INSERT INTO users (name, password, role) VALUES (?, ?, ?)",
		*in.Username, hash(*in.Password), role)
	return Account{ID: id, Username: *in.Username, Role: role}
}

func login(c *Req) any {
	var in struct {
		Username *string `json:"username"`
		Password *string `json:"password"`
	}
	c.read(&in)
	require(in.Username != nil && in.Password != nil, 400, "username and password are required")
	id, stored := int64(0), nobody
	err := c.QueryRow("SELECT id, password FROM users WHERE name = ? AND NOT deleted", *in.Username).Scan(&id, &stored)
	if err != sql.ErrNoRows {
		check(err)
	}
	match := bcrypt.CompareHashAndPassword([]byte(stored), []byte(sha(*in.Password))) == nil
	require(err == nil && match, 401, "wrong username or password")
	token := rand.Text()
	c.exec("INSERT INTO tokens (hash, user_id) VALUES (?, ?)", sha(token), id)
	return map[string]string{"token": token}
}

// --- tickets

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

type TicketDetail struct {
	ID           int64     `json:"id"`
	Subject      string    `json:"subject"`
	Priority     string    `json:"priority"`
	Status       string    `json:"status"`
	Customer     string    `json:"customer"`
	Agent        *string   `json:"agent"`
	MessageCount int64     `json:"message_count"`
	Messages     []Message `json:"messages"`
}

type TicketList struct {
	Total   int64    `json:"total"`
	Tickets []Ticket `json:"tickets"`
}

type Rating struct {
	Stars   int    `json:"stars"`
	Comment string `json:"comment"`
}

const ticketFrom = `FROM tickets t JOIN users cu ON cu.id = t.customer_id LEFT JOIN users au ON au.id = t.agent_id`

// scope: customers see only their own tickets, agents see all.
func (c *Req) scope() (string, []any) {
	if c.Role == customerRole {
		return "t.customer_id = ?", []any{c.User}
	}
	return "TRUE", nil
}

// tickets runs the ticket query. The first placeholder is the agent flag for the
// message count, then the cond args, then the tail args.
func (c *Req) tickets(cond string, args []any, tail string, tailArgs ...any) []Ticket {
	all := append([]any{c.Role == agentRole}, args...)
	all = append(all, tailArgs...)
	rows := must(c.Query(`SELECT t.id, t.subject, t.priority, t.status, cu.name, au.name,
		(SELECT count(*) FROM messages m WHERE m.ticket_id = t.id AND (NOT m.internal OR ?))
		`+ticketFrom+" WHERE "+cond+" "+tail, all...))
	defer rows.Close()
	out := []Ticket{}
	for rows.Next() {
		var t Ticket
		var agent sql.NullString
		check(rows.Scan(&t.ID, &t.Subject, &t.Priority, &t.Status, &t.Customer, &agent, &t.MessageCount))
		if agent.Valid {
			t.Agent = &agent.String
		}
		out = append(out, t)
	}
	check(rows.Err())
	return out
}

func (c *Req) ticket(id int64) Ticket {
	scope, args := c.scope()
	list := c.tickets("t.id = ? AND "+scope, append([]any{id}, args...), "")
	require(len(list) == 1, 404, "no such ticket")
	return list[0]
}

func (c *Req) messages(ticket int64) []Message {
	rows := must(c.Query(`SELECT m.id, au.name, m.text, m.internal FROM messages m
		JOIN users au ON au.id = m.author_id
		WHERE m.ticket_id = ? AND (NOT m.internal OR ?) ORDER BY m.id`, ticket, c.Role == agentRole))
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

func (c *Req) detail(id int64) TicketDetail {
	t := c.ticket(id)
	return TicketDetail{
		ID:           t.ID,
		Subject:      t.Subject,
		Priority:     t.Priority,
		Status:       t.Status,
		Customer:     t.Customer,
		Agent:        t.Agent,
		MessageCount: t.MessageCount,
		Messages:     c.messages(t.ID),
	}
}

func createTicket(c *Req) any {
	var in struct {
		Subject  *string `json:"subject"`
		Text     *string `json:"text"`
		Priority *string `json:"priority"`
	}
	c.read(&in)
	require(in.Subject != nil && length(*in.Subject, 1, 120), 400, "subject: 1 to 120 characters")
	require(in.Text != nil && length(*in.Text, 1, 5000), 400, "text: 1 to 5000 characters")
	priority := "normal"
	if in.Priority != nil {
		priority = *in.Priority
	}
	require(slices.Contains(priorities, priority), 400, "priority: low, normal or high")
	id := c.insertID("",
		"INSERT INTO tickets (subject, priority, status, customer_id) VALUES (?, ?, 'open', ?)",
		*in.Subject, priority, c.User)
	c.exec("INSERT INTO messages (ticket_id, author_id, text, internal) VALUES (?, ?, ?, FALSE)",
		id, c.User, *in.Text)
	return c.ticket(id)
}

func listTickets(c *Req) any {
	q := c.URL.Query()
	status, priority := q.Get("status"), q.Get("priority")
	require(status == "" || slices.Contains([]string{"open", "waiting", "solved", "closed"}, status), 400, "invalid status")
	require(priority == "" || slices.Contains(priorities, priority), 400, "invalid priority")
	order := map[string]string{
		"":         "t.id DESC",
		"newest":   "t.id DESC",
		"priority": priorityOrder,
	}[q.Get("sort")]
	require(order != "", 400, "sort: newest or priority")
	limit := intParam(q.Get("limit"), 20)
	offset := intParam(q.Get("offset"), 0)
	require(limit >= 1 && limit <= 100, 400, "limit: 1 to 100")
	require(offset >= 0, 400, "offset: 0 or more")

	scope, args := c.scope()
	conds := []string{scope}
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
		conds = append(conds, `(contains(t.subject, ?) OR EXISTS (SELECT 1 FROM messages m
			WHERE m.ticket_id = t.id AND (NOT m.internal OR ?) AND contains(m.text, ?)))`)
		args = append(args, text, c.Role == agentRole, text)
	}
	cond := strings.Join(conds, " AND ")
	var total int64
	check(c.QueryRow("SELECT count(*) "+ticketFrom+" WHERE "+cond, args...).Scan(&total))
	tickets := c.tickets(cond, args, "ORDER BY "+order+" LIMIT ? OFFSET ?", limit, offset)
	return TicketList{Total: total, Tickets: tickets}
}

func postMessage(c *Req) any {
	t := c.ticket(c.id("id"))
	var in struct {
		Text     *string `json:"text"`
		Internal *bool   `json:"internal"`
	}
	c.read(&in)
	require(in.Text != nil && length(*in.Text, 1, 5000), 400, "text: 1 to 5000 characters")
	internal := in.Internal != nil && *in.Internal
	require(!internal || c.Role == agentRole, 403, "only agents can write internal notes")
	require(t.Status != "closed", 409, "ticket is closed")
	id := c.insertID("",
		"INSERT INTO messages (ticket_id, author_id, text, internal) VALUES (?, ?, ?, ?)",
		t.ID, c.User, *in.Text, internal)
	if !internal {
		status := "open"
		if c.Role == agentRole {
			status = "waiting"
		}
		c.exec("UPDATE tickets SET status = ? WHERE id = ?", status, t.ID)
	}
	return Message{ID: id, Author: c.Name, Text: *in.Text, Internal: internal}
}

func claim(c *Req) any {
	t := c.ticket(c.id("id"))
	require(t.Agent == nil, 409, "ticket already has an agent")
	require(t.Status == "open" || t.Status == "waiting", 409, "ticket is solved or closed")
	var n int64
	check(c.QueryRow(`SELECT count(*) FROM tickets WHERE agent_id = ? AND status IN ('open', 'waiting')`,
		c.User).Scan(&n))
	require(n < 5, 409, "you already have 5 open or waiting tickets")
	c.exec("UPDATE tickets SET agent_id = ? WHERE id = ?", c.User, t.ID)
	return c.ticket(t.ID)
}

func solve(c *Req) any {
	t := c.ticket(c.id("id"))
	require(t.Status == "open" || t.Status == "waiting", 409, "only open or waiting tickets can be solved")
	c.exec("UPDATE tickets SET status = 'solved' WHERE id = ?", t.ID)
	return c.ticket(t.ID)
}

func closeTicket(c *Req) any {
	t := c.ticket(c.id("id"))
	require(t.Status != "closed", 409, "ticket is already closed")
	c.exec("UPDATE tickets SET status = 'closed' WHERE id = ?", t.ID)
	return c.ticket(t.ID)
}

func rate(c *Req) any {
	t := c.ticket(c.id("id"))
	var in struct {
		Stars   *int    `json:"stars"`
		Comment *string `json:"comment"`
	}
	c.read(&in)
	require(in.Stars != nil && *in.Stars >= 1 && *in.Stars <= 5, 400, "stars: integer 1 to 5")
	comment := ""
	if in.Comment != nil {
		comment = *in.Comment
	}
	require(length(comment, 0, 500), 400, "comment: up to 500 characters")
	require(t.Status == "solved" || t.Status == "closed", 409, "ticket is not solved or closed")
	var n int64
	check(c.QueryRow("SELECT count(*) FROM ratings WHERE ticket_id = ?", t.ID).Scan(&n))
	require(n == 0, 409, "ticket is already rated")
	c.exec("INSERT INTO ratings (ticket_id, stars, comment) VALUES (?, ?, ?)", t.ID, *in.Stars, comment)
	return Rating{Stars: *in.Stars, Comment: comment}
}

// --- report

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

func report(c *Req) any {
	var r Report

	rows := must(c.Query("SELECT status, count(*) FROM tickets GROUP BY status"))
	for rows.Next() {
		var status string
		var n int64
		check(rows.Scan(&status, &n))
		switch status {
		case "open":
			r.Open = n
		case "waiting":
			r.Waiting = n
		case "solved":
			r.Solved = n
		case "closed":
			r.Closed = n
		}
	}
	check(rows.Err())
	rows.Close()

	var all sql.NullFloat64
	check(c.QueryRow("SELECT avg(stars) FROM ratings").Scan(&all))
	r.AverageStars = rounded(all)

	r.Agents = []AgentStat{}
	rows = must(c.Query(`SELECT u.name,
		(SELECT count(*) FROM tickets t WHERE t.agent_id = u.id),
		(SELECT avg(s.stars) FROM ratings s JOIN tickets t ON t.id = s.ticket_id WHERE t.agent_id = u.id)
		FROM users u WHERE u.role = 'agent' AND NOT u.deleted ORDER BY u.name`))
	for rows.Next() {
		var a AgentStat
		var agentAvg sql.NullFloat64
		check(rows.Scan(&a.Agent, &a.Tickets, &agentAvg))
		a.AverageStars = rounded(agentAvg)
		r.Agents = append(r.Agents, a)
	}
	check(rows.Err())
	rows.Close()
	return r
}

// --- main

func main() {
	sqlite.MustRegisterDeterministicScalarFunction("contains", 2, func(_ *sqlite.FunctionContext, a []driver.Value) (driver.Value, error) {
		s, _ := a[0].(string)
		sub, _ := a[1].(string)
		if strings.Contains(strings.ToLower(s), strings.ToLower(sub)) {
			return int64(1), nil
		}
		return int64(0), nil
	})
	check(os.MkdirAll(os.Args[2], 0o755))
	db = must(sql.Open("sqlite", "file:"+os.Args[2]+"/data.db?_txlock=immediate&_pragma=busy_timeout(20000)"+
		"&_pragma=journal_mode(WAL)&_pragma=synchronous(NORMAL)&_pragma=foreign_keys(1)"))
	db.SetMaxIdleConns(64)
	must(db.Exec(schema))

	handle("/", 404, "", func(c *Req) any { panic(Error{404, "not found"}) })
	http.HandleFunc("GET /health", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		w.Write([]byte(`"ok"`))
	})

	handle("POST /register", 201, "", func(c *Req) any { return c.newAccount(customerRole) })
	handle("POST /agents", 201, "", func(c *Req) any {
		c.admin()
		return c.newAccount(agentRole)
	})
	handle("DELETE /agents/{id}", 204, "", func(c *Req) any {
		c.admin()
		id := c.id("id")
		var n int64
		check(c.QueryRow("SELECT count(*) FROM users WHERE id = ? AND role = 'agent' AND NOT deleted", id).Scan(&n))
		require(n == 1, 404, "no such agent")
		c.exec("DELETE FROM tokens WHERE user_id = ?", id)
		c.exec("UPDATE tickets SET agent_id = NULL WHERE agent_id = ?", id)
		c.exec("UPDATE users SET deleted = TRUE WHERE id = ?", id)
		return nil
	})
	handle("POST /login", 200, "", login)
	handle("POST /logout", 204, anyUser, func(c *Req) any {
		c.exec("DELETE FROM tokens WHERE hash = ?", c.Token)
		return nil
	})

	handle("POST /tickets", 201, customerRole, createTicket)
	handle("GET /tickets", 200, anyUser, listTickets)
	handle("GET /tickets/{id}", 200, anyUser, func(c *Req) any { return c.detail(c.id("id")) })
	handle("POST /tickets/{id}/messages", 201, anyUser, postMessage)
	handle("POST /tickets/{id}/claim", 200, agentRole, claim)
	handle("POST /tickets/{id}/solve", 200, agentRole, solve)
	handle("POST /tickets/{id}/close", 200, anyUser, closeTicket)
	handle("POST /tickets/{id}/rating", 201, customerRole, rate)
	handle("GET /report", 200, agentRole, report)

	log.Fatal((&http.Server{Addr: "127.0.0.1:" + os.Args[1], ReadTimeout: time.Minute}).ListenAndServe())
}
```