```go
package main

import (
	"crypto/rand"
	"crypto/sha256"
	"crypto/subtle"
	"database/sql"
	"encoding/json/v2"
	"errors"
	"fmt"
	"io"
	"log"
	"math"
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

	_ "modernc.org/sqlite"
)

const schema = `
CREATE TABLE IF NOT EXISTS apikeys (
	id INTEGER PRIMARY KEY,
	name TEXT NOT NULL,
	role TEXT NOT NULL,
	hash TEXT NOT NULL UNIQUE,
	queues TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS jobs (
	id INTEGER PRIMARY KEY,
	queue TEXT NOT NULL,
	payload TEXT NOT NULL,
	priority INTEGER NOT NULL,
	max_attempts INTEGER NOT NULL,
	unique_key TEXT,
	state TEXT NOT NULL,
	attempts INTEGER NOT NULL DEFAULT 0,
	result TEXT,
	error TEXT,
	available_at INTEGER NOT NULL,
	lease TEXT,
	lease_until INTEGER);
CREATE INDEX IF NOT EXISTS jobs_claim ON jobs (queue, state, priority DESC, id);
CREATE INDEX IF NOT EXISTS jobs_lease ON jobs (lease_until) WHERE state = 'running';
CREATE UNIQUE INDEX IF NOT EXISTS jobs_unique ON jobs (queue, unique_key) WHERE state IN ('waiting', 'running');`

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
	Body   []byte
	Now    int64
	Role   string
	Key    int64
	Queues []string
}

var (
	db        *sql.DB
	adminKey  string
	queueName = regexp.MustCompile(`^[a-z0-9-]{1,40}$`)
	states    = []string{"waiting", "running", "done", "failed", "cancelled"}
)

func send(w http.ResponseWriter, status int, v any) {
	if v == nil {
		w.WriteHeader(status)
		return
	}
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	json.MarshalWrite(w, v)
}

// handle runs f in one immediate transaction after checking the key's role.
func handle(pattern string, roles []string, f func(c *Req) (int, any)) {
	http.HandleFunc(pattern, func(w http.ResponseWriter, r *http.Request) {
		defer func() {
			e := recover()
			if err, ok := e.(Error); ok {
				send(w, err.Status, err)
			} else if e != nil {
				log.Println(pattern, e, string(debug.Stack()))
				send(w, 500, Error{Message: "internal error"})
			}
		}()
		body, err := io.ReadAll(io.LimitReader(r.Body, 100_001))
		require(err == nil, 400, "cannot read body")
		if len(body) > 100_000 {
			io.Copy(io.Discard, io.LimitReader(r.Body, 32<<20))
			panic(Error{413, "body over 100000 bytes"})
		}
		c := &Req{Request: r, Body: body}
		c.Tx = must(db.BeginTx(r.Context(), nil))
		defer c.Rollback()
		c.Now = time.Now().UnixMilli()

		token, ok := strings.CutPrefix(r.Header.Get("Authorization"), "Bearer ")
		require(ok && token != "", 401, "invalid or missing key")
		if adminKey != "" && subtle.ConstantTimeCompare([]byte(token), []byte(adminKey)) == 1 {
			c.Role = "admin"
		} else {
			var queues string
			err := c.QueryRow("SELECT id, role, queues FROM apikeys WHERE hash = ?", sha(token)).Scan(&c.Key, &c.Role, &queues)
			if errors.Is(err, sql.ErrNoRows) {
				panic(Error{401, "invalid or missing key"})
			}
			check(err)
			check(json.Unmarshal([]byte(queues), &c.Queues))
		}
		require(slices.Contains(roles, c.Role), 403, "this key may not do that")
		c.expire()
		code, out := f(c)
		check(c.Commit())
		send(w, code, out)
	})
}

func sha(s string) string {
	return fmt.Sprintf("%x", sha256.Sum256([]byte(s)))
}

func length(s string, lo, hi int) bool {
	n := utf8.RuneCountInString(s)
	return lo <= n && n <= hi
}

// object parses the body, which must be a JSON object.
func (c *Req) object() map[string]any {
	var m map[string]any
	err := json.Unmarshal(c.Body, &m)
	require(err == nil && m != nil, 400, "body must be a JSON object")
	return m
}

// str reads an optional string field; absent gives nil, null or a wrong type gives 400.
func str(m map[string]any, name string, lo, hi int) *string {
	v, ok := m[name]
	if !ok {
		return nil
	}
	s, ok := v.(string)
	require(ok && length(s, lo, hi), 400, name+": invalid value")
	return &s
}

// need reads a required string field.
func need(m map[string]any, name string, lo, hi int) string {
	s := str(m, name, lo, hi)
	require(s != nil, 400, name+" is missing")
	return *s
}

// num reads an optional integer field in lo to hi, def when absent.
func num(m map[string]any, name string, def, lo, hi int64) int64 {
	v, ok := m[name]
	if !ok {
		return def
	}
	f, ok := v.(float64)
	require(ok && f == math.Trunc(f) && f >= float64(lo) && f <= float64(hi), 400, name+": invalid value")
	return int64(f)
}

func (c *Req) id(name string) int64 {
	n, _ := strconv.ParseInt(c.PathValue(name), 10, 64)
	return n
}

func (c *Req) run(query string, args ...any) {
	_, err := c.Exec(query, args...)
	check(err)
}

func (c *Req) newID(query string, args ...any) int64 {
	var id int64
	check(c.QueryRow(query, args...).Scan(&id))
	return id
}

// own returns the SQL condition for the queues of the key.
func (c *Req) own() (string, []any) {
	marks := make([]string, len(c.Queues))
	args := make([]any, len(c.Queues))
	for i, q := range c.Queues {
		marks[i] = "?"
		args[i] = q
	}
	return "queue IN (" + strings.Join(marks, ",") + ")", args
}

func (c *Req) allow(queue string) {
	require(slices.Contains(c.Queues, queue), 403, "queue not allowed for this key")
}

// expire fails the attempts whose lease has run out.
func (c *Req) expire() {
	c.run(`UPDATE jobs SET state = CASE WHEN attempts >= max_attempts THEN 'failed' ELSE 'waiting' END,
		error = 'timeout', lease = NULL, lease_until = NULL, available_at = ?
		WHERE state = 'running' AND lease_until <= ?`, c.Now, c.Now)
}

// --- jobs

type Job struct {
	ID          int64   `json:"id"`
	Queue       string  `json:"queue"`
	Payload     any     `json:"payload"`
	Priority    int64   `json:"priority"`
	MaxAttempts int64   `json:"max_attempts"`
	Unique      *string `json:"unique"`
	State       string  `json:"state"`
	Attempts    int64   `json:"attempts"`
	Result      any     `json:"result"`
	Error       *string `json:"error"`
	Lease       *string `json:"lease,omitempty"`
}

const jobCols = "id, queue, payload, priority, max_attempts, unique_key, state, attempts, result, error"

func scanJob(rows *sql.Rows) Job {
	var j Job
	var payload string
	var result *string
	check(rows.Scan(&j.ID, &j.Queue, &payload, &j.Priority, &j.MaxAttempts, &j.Unique, &j.State, &j.Attempts, &result, &j.Error))
	check(json.Unmarshal([]byte(payload), &j.Payload))
	if result != nil {
		check(json.Unmarshal([]byte(*result), &j.Result))
	}
	return j
}

func (c *Req) jobs(query string, args ...any) []Job {
	rows := must(c.Query(query, args...))
	defer rows.Close()
	out := []Job{}
	for rows.Next() {
		out = append(out, scanJob(rows))
	}
	check(rows.Err())
	return out
}

// job loads a job in the queues of the key, 404 otherwise.
func (c *Req) job(id int64) Job {
	own, args := c.own()
	jobs := c.jobs("SELECT "+jobCols+" FROM jobs WHERE id = ? AND "+own, append([]any{id}, args...)...)
	require(len(jobs) > 0, 404, "job not found")
	return jobs[0]
}

// current loads a job and checks that lease belongs to its running attempt, 409 otherwise.
func (c *Req) current(id int64, lease string) Job {
	j := c.job(id)
	var cur *string
	check(c.QueryRow("SELECT lease FROM jobs WHERE id = ?", id).Scan(&cur))
	require(j.State == "running" && cur != nil && *cur == lease, 409, "lease is not the current one")
	return j
}

// --- keys

type keyInfo struct {
	ID     int64    `json:"id"`
	Name   string   `json:"name"`
	Role   string   `json:"role"`
	Queues []string `json:"queues"`
}

type keyCreated struct {
	ID     int64    `json:"id"`
	Name   string   `json:"name"`
	Role   string   `json:"role"`
	Queues []string `json:"queues"`
	Key    string   `json:"key"`
}

func createKey(c *Req) (int, any) {
	m := c.object()
	name := need(m, "name", 1, 50)
	role := need(m, "role", 0, 20)
	require(role == "producer" || role == "worker", 400, "role: producer or worker")
	raw, ok := m["queues"].([]any)
	require(ok && len(raw) >= 1 && len(raw) <= 20, 400, "queues: 1 to 20 names")
	queues := []string{}
	for _, v := range raw {
		s, ok := v.(string)
		require(ok && queueName.MatchString(s), 400, "queue names: 1-40 lower-case letters, digits or hyphens")
		queues = append(queues, s)
	}
	key := rand.Text()
	id := c.newID("INSERT INTO apikeys (name, role, hash, queues) VALUES (?, ?, ?, ?) RETURNING id",
		name, role, sha(key), string(must(json.Marshal(queues))))
	return 201, keyCreated{id, name, role, queues, key}
}

func listKeys(c *Req) (int, any) {
	rows := must(c.Query("SELECT id, name, role, queues FROM apikeys ORDER BY id"))
	defer rows.Close()
	out := []keyInfo{}
	for rows.Next() {
		var k keyInfo
		var queues string
		check(rows.Scan(&k.ID, &k.Name, &k.Role, &queues))
		check(json.Unmarshal([]byte(queues), &k.Queues))
		out = append(out, k)
	}
	check(rows.Err())
	return 200, out
}

func deleteKey(c *Req) (int, any) {
	res := must(c.Exec("DELETE FROM apikeys WHERE id = ?", c.id("id")))
	n := must(res.RowsAffected())
	require(n == 1, 404, "key not found")
	return 204, nil
}

// --- producers

func createJob(c *Req) (int, any) {
	m := c.object()
	queue := need(m, "queue", 0, 1<<20)
	payload, ok := m["payload"].(map[string]any)
	require(ok, 400, "payload: a JSON object")
	priority := num(m, "priority", 5, 0, 9)
	delay := num(m, "delay", 0, 0, 3600)
	maxAttempts := num(m, "max_attempts", 3, 1, 10)
	unique := str(m, "unique", 1, 100)
	c.allow(queue)
	var uk any
	if unique != nil {
		uk = *unique
		found := c.jobs("SELECT "+jobCols+" FROM jobs WHERE queue = ? AND unique_key = ? AND state IN ('waiting', 'running') LIMIT 1", queue, *unique)
		if len(found) > 0 {
			return 200, found[0]
		}
	}
	id := c.newID(`INSERT INTO jobs (queue, payload, priority, max_attempts, unique_key, state, attempts, available_at)
		VALUES (?, ?, ?, ?, ?, 'waiting', 0, ?) RETURNING id`,
		queue, string(must(json.Marshal(payload))), priority, maxAttempts, uk, c.Now+delay*1000)
	return 201, c.job(id)
}

func listJobs(c *Req) (int, any) {
	q := c.URL.Query()
	sortBy := "id"
	if q.Has("sort") {
		sortBy = q.Get("sort")
	}
	order := map[string]string{"id": "id", "-id": "id DESC", "-priority": "priority DESC, id"}[sortBy]
	require(order != "", 400, "sort: id, -id or -priority")
	limit := int64(50)
	if q.Has("limit") {
		n, err := strconv.ParseInt(q.Get("limit"), 10, 64)
		require(err == nil && n >= 1 && n <= 100, 400, "limit: 1 to 100")
		limit = n
	}
	own, args := c.own()
	where := []string{own}
	if q.Has("queue") {
		queue := q.Get("queue")
		c.allow(queue)
		where = append(where, "queue = ?")
		args = append(args, queue)
	}
	if q.Has("state") {
		state := q.Get("state")
		require(slices.Contains(states, state), 400, "state: waiting, running, done, failed or cancelled")
		where = append(where, "state = ?")
		args = append(args, state)
	}
	args = append(args, limit)
	return 200, c.jobs("SELECT "+jobCols+" FROM jobs WHERE "+strings.Join(where, " AND ")+
		" ORDER BY "+order+" LIMIT ?", args...)
}

func getJob(c *Req) (int, any) {
	return 200, c.job(c.id("id"))
}

func cancelJob(c *Req) (int, any) {
	j := c.job(c.id("id"))
	require(j.State == "waiting", 409, "only waiting jobs can be cancelled")
	c.run("UPDATE jobs SET state = 'cancelled' WHERE id = ?", j.ID)
	return 200, c.job(j.ID)
}

type stat struct {
	Queue     string `json:"queue"`
	Waiting   int64  `json:"waiting"`
	Running   int64  `json:"running"`
	Done      int64  `json:"done"`
	Failed    int64  `json:"failed"`
	Cancelled int64  `json:"cancelled"`
}

func stats(c *Req) (int, any) {
	own, args := c.own()
	rows := must(c.Query("SELECT queue, state, count(*) FROM jobs WHERE "+own+" GROUP BY queue, state", args...))
	defer rows.Close()
	byQueue := map[string]*stat{}
	for _, q := range c.Queues {
		byQueue[q] = &stat{Queue: q}
	}
	for rows.Next() {
		var queue, state string
		var n int64
		check(rows.Scan(&queue, &state, &n))
		s := byQueue[queue]
		switch state {
		case "waiting":
			s.Waiting = n
		case "running":
			s.Running = n
		case "done":
			s.Done = n
		case "failed":
			s.Failed = n
		case "cancelled":
			s.Cancelled = n
		}
	}
	check(rows.Err())
	names := slices.Clone(c.Queues)
	slices.Sort(names)
	names = slices.Compact(names)
	out := []stat{}
	for _, n := range names {
		out = append(out, *byQueue[n])
	}
	return 200, out
}

// --- workers

func claim(c *Req) (int, any) {
	m := c.object()
	queue := need(m, "queue", 0, 1<<20)
	seconds := num(m, "seconds", 60, 1, 3600)
	c.allow(queue)
	next := c.jobs("SELECT "+jobCols+" FROM jobs WHERE queue = ? AND state = 'waiting' AND available_at <= ? ORDER BY priority DESC, id LIMIT 1",
		queue, c.Now)
	if len(next) == 0 {
		return 204, nil
	}
	lease := rand.Text()
	c.run("UPDATE jobs SET state = 'running', attempts = attempts + 1, lease = ?, lease_until = ? WHERE id = ?",
		lease, c.Now+seconds*1000, next[0].ID)
	j := c.job(next[0].ID)
	j.Lease = &lease
	return 200, j
}

func extend(c *Req) (int, any) {
	m := c.object()
	lease := need(m, "lease", 0, 1<<20)
	seconds := num(m, "seconds", 60, 1, 3600)
	id := c.id("id")
	c.current(id, lease)
	c.run("UPDATE jobs SET lease_until = ? WHERE id = ?", c.Now+seconds*1000, id)
	return 200, c.job(id)
}

func done(c *Req) (int, any) {
	m := c.object()
	lease := need(m, "lease", 0, 1<<20)
	var result any
	if v, ok := m["result"]; ok {
		result = v
	}
	id := c.id("id")
	c.current(id, lease)
	c.run("UPDATE jobs SET state = 'done', result = ?, lease = NULL, lease_until = NULL WHERE id = ?",
		string(must(json.Marshal(result))), id)
	return 200, c.job(id)
}

func fail(c *Req) (int, any) {
	m := c.object()
	lease := need(m, "lease", 0, 1<<20)
	msg := need(m, "error", 1, 500)
	retry := num(m, "retry_in", 0, 0, 3600)
	id := c.id("id")
	j := c.current(id, lease)
	state := "waiting"
	if j.Attempts >= j.MaxAttempts {
		state = "failed"
	}
	c.run("UPDATE jobs SET state = ?, error = ?, available_at = ?, lease = NULL, lease_until = NULL WHERE id = ?",
		state, msg, c.Now+retry*1000, id)
	return 200, c.job(id)
}

// --- main

func main() {
	adminKey = os.Getenv("ADMIN_KEY")
	dir, err := filepath.Abs(os.Args[2])
	check(err)
	check(os.MkdirAll(dir, 0o755))
	db, err = sql.Open("sqlite", "file:"+dir+"/jobs.db?_txlock=immediate&_pragma=busy_timeout(20000)"+
		"&_pragma=journal_mode(WAL)&_pragma=synchronous(NORMAL)&_pragma=foreign_keys(1)")
	check(err)
	db.SetMaxOpenConns(1)
	for _, stmt := range strings.Split(schema, ";") {
		if strings.TrimSpace(stmt) != "" {
			_, err := db.Exec(stmt)
			check(err)
		}
	}

	admin := []string{"admin"}
	producer := []string{"producer"}
	worker := []string{"worker"}
	both := []string{"producer", "worker"}

	http.HandleFunc("/", func(w http.ResponseWriter, r *http.Request) {
		send(w, 404, Error{404, "not found"})
	})
	http.HandleFunc("GET /health", func(w http.ResponseWriter, r *http.Request) {
		send(w, 200, "ok")
	})
	handle("POST /keys", admin, createKey)
	handle("GET /keys", admin, listKeys)
	handle("DELETE /keys/{id}", admin, deleteKey)
	handle("POST /jobs", producer, createJob)
	handle("GET /jobs", both, listJobs)
	handle("GET /jobs/{id}", both, getJob)
	handle("POST /jobs/{id}/cancel", producer, cancelJob)
	handle("GET /stats", both, stats)
	handle("POST /claim", worker, claim)
	handle("POST /jobs/{id}/extend", worker, extend)
	handle("POST /jobs/{id}/done", worker, done)
	handle("POST /jobs/{id}/fail", worker, fail)

	log.Fatal((&http.Server{Addr: "127.0.0.1:" + os.Args[1], ReadTimeout: time.Minute}).ListenAndServe())
}
```