# Go standard library in one file

Started as `service PORT DATADIR`. The polls service:

```go
package main

import (
	"cmp"
	"crypto/rand"
	"crypto/sha256"
	"database/sql"
	"database/sql/driver"
	"encoding/json/v2"
	"fmt"
	"html/template"
	"io"
	"log"
	"net/http"
	"os"
	"reflect"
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
CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, password TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tokens (hash TEXT PRIMARY KEY, user_id INTEGER REFERENCES users ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS polls (id INTEGER PRIMARY KEY, owner_id INTEGER REFERENCES users ON DELETE CASCADE,
	question TEXT NOT NULL, options TEXT NOT NULL, open BOOLEAN NOT NULL DEFAULT TRUE);
CREATE TABLE IF NOT EXISTS votes (poll_id INTEGER REFERENCES polls ON DELETE CASCADE,
	user_id INTEGER REFERENCES users ON DELETE CASCADE, option INTEGER NOT NULL, UNIQUE (poll_id, user_id));`

// --- helpers: copy them. Handlers stop by panicking; handle recovers and answers.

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
	Body []byte
}

type Page struct {
	*template.Template
	Data any
}

var db *sql.DB

// f returns the answer's data or a Page. It runs in one transaction: BEGIN IMMEDIATE if login and not GET.
func handle(pattern string, status int, login bool, f func(c *Req) any) {
	http.HandleFunc(pattern, func(w http.ResponseWriter, r *http.Request) {
		send := func(status int, v any) {
			w.Header().Set("Content-Type", "application/json")
			w.WriteHeader(status)
			json.MarshalWrite(w, v) // nothing after 204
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
		body, err := io.ReadAll(http.MaxBytesReader(nil, r.Body, 1<<20))
		if err != nil {
			io.CopyN(io.Discard, r.Body, 32<<20) // else the client misses the answer
			panic(Error{413, "body over 1 MB"})
		}
		c := &Req{Request: r, Body: body}
		if login {
			token := strings.TrimPrefix(r.Header.Get("Authorization"), "Bearer ")
			err := db.QueryRow("SELECT user_id FROM tokens WHERE hash = ?", sha(token)).Scan(&c.User)
			require(err == nil, 401, "log in first")
		}
		c.Tx = must(db.BeginTx(r.Context(), &sql.TxOptions{ReadOnly: !login || r.Method == "GET"}))
		defer c.Rollback()
		out := f(c)
		check(c.Commit())
		if page, ok := out.(Page); ok {
			w.Header().Set("Content-Security-Policy", "default-src 'none'")
			w.Header().Set("Content-Type", "text/html; charset=utf-8")
			check(page.Execute(w, page.Data))
			return
		}
		send(status, out)
	})
}

// Missing fields keep their value.
func (c *Req) read(v any) {
	err := json.Unmarshal(c.Body, v, json.MatchCaseInsensitiveNames(true))
	require(err == nil, 400, "invalid JSON or wrong type")
}

func (c *Req) id(name string) int64 {
	n, _ := strconv.ParseInt(c.PathValue(name), 10, 64)
	return n
}

// insert returns the new id; a UNIQUE conflict gives 409.
func (c *Req) insert(conflict, query string, args ...any) (id int64) {
	err := c.QueryRow(query+" ON CONFLICT DO NOTHING RETURNING rowid", args...).Scan(&id)
	require(err != sql.ErrNoRows, 409, conflict)
	check(err)
	return id
}

// list reads rows into structs, columns in field order.
func list[T any](c *Req, query string, args ...any) (out []T) {
	rows := must(c.Query(query, args...))
	defer rows.Close()
	for rows.Next() {
		var item T
		var targets []any
		for _, field := range reflect.ValueOf(&item).Elem().Fields() {
			targets = append(targets, field.Addr().Interface())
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

// List is JSON in a TEXT column.
type List[T any] []T

func (l *List[T]) Scan(v any) error            { return json.Unmarshal([]byte(v.(string)), (*[]T)(l)) }
func (l List[T]) Value() (driver.Value, error) { return string(must(json.Marshal([]T(l)))), nil }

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

// --- endpoints

var username = regexp.MustCompile(`^[a-z0-9]{3,20}$`)
var nobody = hash("nobody")

func (c *Req) credentials() (in struct{ Username, Password string }) {
	c.read(&in)
	require(username.MatchString(in.Username) && length(in.Password, 8, 100), 400, "invalid username or password")
	return in
}

func register(c *Req) any {
	in := c.credentials()
	id := c.insert("username is taken", "INSERT INTO users (name, password) VALUES (?, ?)", in.Username, hash(in.Password))
	return map[string]any{"id": id}
}

func login(c *Req) any {
	in := c.credentials()
	id, stored, token := 0, nobody, rand.Text()
	db.QueryRow("SELECT id, password FROM users WHERE name = ?", in.Username).Scan(&id, &stored)
	err := bcrypt.CompareHashAndPassword([]byte(stored), []byte(sha(in.Password)))
	require(err == nil, 401, "wrong username or password")
	c.insert("", "INSERT INTO tokens VALUES (?, ?)", sha(token), id)
	return map[string]any{"token": token}
}

type Poll struct {
	ID       int64        `json:"id"`
	Owner    int64        `json:"-"`
	Question string       `json:"question"`
	Options  List[string] `json:"options"`
	Open     bool         `json:"open"`
	Votes    List[int]    `json:"votes"`
}

const selectPolls = `SELECT id, owner_id, question, options, open, (SELECT json_group_array(
	(SELECT count(*) FROM votes WHERE poll_id = polls.id AND option = o.key)) FROM json_each(options) o) FROM polls `

func (c *Req) poll(id int64) Poll { return one[Poll](c, selectPolls+"WHERE id = ?", id) }

func createPoll(c *Req) any {
	var in struct {
		Question string
		Options  List[string]
	}
	c.read(&in)
	require(length(in.Question, 1, 200), 400, "question: 1 to 200 characters")
	require(len(in.Options) >= 2 && len(in.Options) <= 10, 400, "options: 2 to 10")
	for _, option := range in.Options {
		require(length(option, 1, 80), 400, "option: 1 to 80 characters")
	}
	return c.poll(c.insert("", "INSERT INTO polls (owner_id, question, options) VALUES (?, ?, ?)", c.User, in.Question, in.Options))
}

func listPolls(c *Req) any {
	q := c.URL.Query()
	order := map[string]string{"new": "id DESC", "question": "question, id"}[cmp.Or(q.Get("sort"), "new")]
	limit, _ := strconv.Atoi(cmp.Or(q.Get("limit"), "20"))
	require(order != "" && limit >= 1 && limit <= 100, 400, "invalid sort or limit")
	return list[Poll](c, selectPolls+"WHERE contains(question, ?) ORDER BY "+order+" LIMIT ?", q.Get("q"), limit)
}

func vote(c *Req) any {
	poll := c.poll(c.id("id"))
	var in struct{ Option *int } // nil: missing or null
	c.read(&in)
	require(in.Option != nil && *in.Option >= 0 && *in.Option < len(poll.Options), 400, "no such option")
	return c.insert("you have voted before", "INSERT INTO votes VALUES (?, ?, ?)", poll.ID, c.User, *in.Option)
}

func deletePoll(c *Req) any {
	poll := c.poll(c.id("id"))
	require(poll.Owner == c.User, 403, "not your poll")
	return must(c.Exec("DELETE FROM polls WHERE id = ?", poll.ID))
}

var page = template.Must(template.New("").Parse(`<!doctype html><meta charset="utf-8"><title>{{.Question}}</title>
<h1>{{.Question}}</h1>
<ul>{{range $i, $o := .Options}}<li>{{$o}}: {{index $.Votes $i}}</li>{{end}}</ul>`))

func main() {
	sqlite.MustRegisterDeterministicScalarFunction("contains", 2, func(_ *sqlite.FunctionContext, a []driver.Value) (driver.Value, error) {
		return strings.Contains(strings.ToLower(a[0].(string)), strings.ToLower(a[1].(string))), nil
	})
	db = must(sql.Open("sqlite", "file:"+os.Args[2]+"/data.db?_txlock=immediate&_pragma=busy_timeout(20000)"+
		"&_pragma=journal_mode(WAL)&_pragma=synchronous(NORMAL)&_pragma=foreign_keys(1)"))
	db.SetMaxIdleConns(64)
	must(db.Exec(schema))
	handle("/", 404, false, func(c *Req) any { panic(Error{404, "not found"}) })
	handle("GET /health", 200, false, func(c *Req) any { return "ok" })
	handle("POST /register", 201, false, register)
	handle("POST /login", 200, false, login)
	handle("POST /polls", 201, true, createPoll)
	handle("GET /polls", 200, false, listPolls)
	handle("POST /polls/{id}/votes", 204, true, vote)
	handle("DELETE /polls/{id}", 204, true, deletePoll)
	handle("GET /polls/{id}/page", 200, false, func(c *Req) any { return Page{page, c.poll(c.id("id"))} })
	log.Fatal((&http.Server{Addr: "127.0.0.1:" + os.Args[1], ReadTimeout: time.Minute}).ListenAndServe())
}
```

## For the next service

- The transaction makes check-then-write safe. Inside use `c`, never `db` (deadlock). Hash before the first write.
- `json/v2` rejects duplicate names, bad UTF-8 and trailing data, writes nil slices as `[]`, and matches `assignee_id` to `AssigneeID`. But `null` becomes zero: where zero is valid, use a pointer.
- Nullable columns are pointers (`Link *string`). POST (into an empty `Task`) and PATCH (into the loaded one) share:

```go
func (c *Req) readTask(t *Task) {
	in := struct {
		Title, Link *string
		Done        *bool
	}{&t.Title, t.Link, &t.Done}
	c.read(&in)
	require(in.Title != nil && in.Done != nil && length(t.Title, 1, 200), 400, "invalid task")
	t.Link = in.Link
}
```

- Roles: one function loads the membership (404) and checks the role (403). Referenced ids: check that they belong to the same team.
- Optional filter: `(? = '' OR done = (? = 'true'))`.
- Links: check `^https?://\S+$`. `html/template` escapes by context; never use `template.HTML`.
