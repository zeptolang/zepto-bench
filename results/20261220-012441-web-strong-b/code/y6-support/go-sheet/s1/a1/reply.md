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
	Text     string `