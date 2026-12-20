```go
package main

import (
	"crypto/rand"
	"crypto/sha256"
	"crypto/subtle"
	"database/sql"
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

	_ "modernc.org/sqlite"
)

const schema = `
CREATE TABLE IF NOT EXISTS api_keys (id INTEGER PRIMARY KEY, hash TEXT NOT NULL UNIQUE,
	name TEXT NOT NULL, role TEXT NOT NULL, queues TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS jobs (id INTEGER PRIMARY KEY, queue TEXT NOT NULL, payload TEXT NOT NULL,
	priority INTEGER NOT NULL, max_attempts INTEGER NOT NULL, unique_key TEXT, state TEXT NOT NULL,
	attempts INTEGER NOT NULL, available_at INTEGER NOT NULL, result TEXT, error TEXT,
	lease TEXT, lease_until INTEGER);
CREATE INDEX IF NOT EXISTS jobs_next ON jobs (queue, state, priority DESC, id);
CREATE INDEX IF NOT EXISTS jobs_lease ON jobs (lease_until) WHERE state = 'running';
CREATE UNIQUE INDEX IF NOT EXISTS jobs_unique ON jobs (queue, unique_key) WHERE state IN ('waiting', 'running');`

// --- helpers

type Error struct {
	Status  int
	Message string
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

var (
	db        *sql.DB
	adminKey  string
	queueName = regexp.MustCompile(`^[a-z0-9-]{1,40}$`)
	states    = []string{"waiting", "running", "done", "failed", "cancelled"}
	allRoles  = []string{"admin", "producer", "worker"}
)

type Req struct {
	*http.Request
	*sql.Tx
	raw    []byte
	now    int64
	role   string
	queues []string
}

func send(w http.ResponseWriter, status int, v any) {
	if v == nil {
		w.WriteHeader(status)
		return
	}
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	json.MarshalWrite(w, v)
}

// handle runs f in one transaction. roles nil means no key is needed.
func handle(pattern string, roles []string, f func(c *Req) (int, any)) {
	http.HandleFunc(pattern, func(w http.ResponseWriter, r *http.Request) {
		defer func() {
			e := recover()
			if err, ok := e.(Error); ok {
				send(w, err.Status, map[string]string{"error": err.Message})
			} else if e != nil {
				log.Println(pattern, e, string(debug.Stack()))
				send(w, 500, map[string]string{"error": "internal error"})
			}
		}()
		raw, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 100_000))
		if err != nil {
			io.CopyN(io.Discard, r.Body, 32<<20)
			panic(Error{413, "body over 100000 bytes"})
		}
		c := &Req{Request: r, raw: raw, now: time.Now().UnixMilli()}
		c.Tx = must(db.BeginTx(r.Context(), nil))
		defer c.Rollback()
		if roles != nil {
			c.authenticate()
			require(slices.Contains(roles, c.role), 403, "your key may not do this")
		}
		c.sweep()
		status, out := f(c)
		check(c.Commit())
		send(w, status, out)
	})
}

func (c *Req) authenticate() {
	token, found := strings.CutPrefix(c.Header.Get("Authorization"), "Bearer ")
	require(found && token != "", 401, "log in first")
	if adminKey != "" && subtle.ConstantTimeCompare([]byte(token), []byte(adminKey)) == 1 {
		c.role = "admin"
		return
	}
	var queues string
	err := c.QueryRow("SELECT role, queues FROM api_keys WHERE hash = ?", sha(token)).Scan(&c.role, &queues)
	require(err != sql.ErrNoRows, 401, "invalid key")
	check(err)
	check(json.Unmarshal([]byte(queues), &c.queues))
}

// sweep ends attempts whose lease has run out, with the error timeout.
func (c *Req) sweep() {
	_, err := c.Exec(`UPDATE jobs SET state = CASE WHEN attempts >= max_attempts THEN 'failed' ELSE 'waiting' END,
		error = 'timeout', lease = NULL, lease_until = NULL, available_at = ?
		WHERE state = 'running' AND lease_until <= ?`, c.now, c.now)
	check(err)
}

// queue checks the format (400) and that the key may use the queue (403).
func (c *Req) queue(q string) string {
	require(queueName.MatchString(q), 400, "invalid queue name")
	require(slices.Contains(c.queues, q), 403, "queue not allowed for this key")
	return q
}

func (c *Req) body() map[string]any {
	var m map[string]any
	require(json.Unmarshal(c.raw, &m) == nil && m != nil, 400, "invalid JSON or wrong type")
	return m
}

func (c *Req) id() int64 {
	n, _ := strconv.ParseInt(c.PathValue("id"), 10, 64)
	return n
}

// str reads a required text field.
func str(m map[string]any, key string, lo, hi int) string {
	s, ok := m[key].(string)
	require(ok && length(s, lo, hi), 400, key+": wrong type or length")
	return s
}

// num reads an integer field; missing gives def, null or wrong type gives 400.
func num(m map[string]any, key string, lo, hi, def int64) int64 {
	v, present := m[key]
	if !present {
		return def
	}
	f, ok := v.(float64)
	require(ok && f == math.Trunc(f) && f >= float64(lo) && f <= float64(hi), 400, key+": integer out of range")
	return int64(f)
}

func length(s string, lo, hi int) bool {
	n := utf8.RuneCountInString(s)
	return lo <= n && n <= hi
}

func sha(s string) string {
	return fmt.Sprintf("%x", sha256.Sum256([]byte(s)))
}

func marks(n int) string {
	return strings.TrimSuffix(strings.Repeat("?, ", n), ", ")
}

func anys(ss []string) []any {
	out := make([]any, 0, len(ss))
	for _, s := range ss {
		out = append(out, s)
	}
	return out
}

// --- jobs

type Job struct {
	ID          int64
	Queue       string
	Payload     any
	Priority    int64
	MaxAttempts int64
	Unique      any
	State       string
	Attempts    int64
	Result      any
	Err         any
}

const jobSelect = `SELECT id, queue, payload, priority, max_attempts, unique_key, state, attempts, result, error FROM jobs `

func (j Job) out(lease string) map[string]any {
	m := map[string]any{
		"id": j.ID, "queue": j.Queue, "payload": j.Payload, "priority": j.Priority,
		"max_attempts": j.MaxAttempts, "unique": j.Unique, "state": j.State,
		"attempts": j.Attempts, "result": j.Result, "error": j.Err,
	}
	if lease != "" {
		m["lease"] = lease
	}
	return m
}

func outs(js []Job) []map[string]any {
	out := []map[string]any{}
	for _, j := range js {
		out = append(out, j.out(""))
	}
	return out
}

func (c *Req) jobs(query string, args ...any) []Job {
	rows, err := c.Query(query, args...)
	check(err)
	defer rows.Close()
	out := []Job{}
	for rows.Next() {
		var j Job
		var payload string
		var unique, result, errText sql.NullString
		check(rows.Scan(&j.ID, &j.Queue, &payload, &j.Priority, &j.MaxAttempts, &unique,
			&j.State, &j.Attempts, &result, &errText))
		check(json.Unmarshal([]byte(payload), &j.Payload))
		if unique.Valid {
			j.Unique = unique.String
		}
		if result.Valid {
			check(json.Unmarshal([]byte(result.String), &j.Result))
		}
		if errText.Valid {
			j.Err = errText.String
		}
		out = append(out, j)
	}
	check(rows.Err())
	return out
}

// job loads a job the key may see; otherwise 404.
func (c *Req) job(id int64) Job {
	js := c.jobs(jobSelect+"WHERE id = ?", id)
	require(len(js) == 1 && slices.Contains(c.queues, js[0].Queue), 404, "job not found")
	return js[0]
}

// holder checks that the job is running with this lease (409 otherwise).
func (c *Req) holder(id int64, lease string) Job {
	j := c.job(id)
	var cur sql.NullString
	check(c.QueryRow("SELECT lease FROM jobs WHERE id = ?", id).Scan(&cur))
	require(j.State == "running" && cur.Valid && cur.String == lease, 409, "lease is not the current attempt")
	return j
}

// --- keys

type KeyOut struct {
	ID     int64    `json:"id"`
	Name   string   `json:"name"`
	Role   string   `json:"role"`
	Queues []string `json:"queues"`
}

func queueList(v any) []string {
	arr, ok := v.([]any)
	require(ok && len(arr) >= 1 && len(arr) <= 20, 400, "queues: 1 to 20 names")
	out := []string{}
	for _, x := range arr {
		s, ok := x.(string)
		require(ok && queueName.MatchString(s), 400, "invalid queue name")
		if !slices.Contains(out, s) {
			out = append(out, s)
		}
	}
	return out
}

func createKey(c *Req) (int, any) {
	m := c.body()
	name := str(m, "name", 1, 50)
	role, _ := m["role"].(string)
	require(role == "producer" || role == "worker", 400, "role: producer or worker")
	queues := queueList(m["queues"])
	key := rand.Text() + rand.Text()
	var id int64
	check(c.QueryRow("INSERT INTO api_keys (hash, name, role, queues) VALUES (?, ?, ?, ?) RETURNING id",
		sha(key), name, role, string(must(json.Marshal(queues)))).Scan(&id))
	return 201, map[string]any{"id": id, "name": name, "role": role, "queues": queues, "key": key}
}

func listKeys(c *Req) (int, any) {
	rows, err := c.Query("SELECT id, name, role, queues FROM api_keys ORDER BY id")
	check(err)
	defer rows.Close()
	out := []KeyOut{}
	for rows.Next() {
		var k KeyOut
		var queues string
		check(rows.Scan(&k.ID, &k.Name, &k.Role, &queues))
		check(json.Unmarshal([]byte(queues), &k.Queues))
		out = append(out, k)
	}
	check(rows.Err())
	return 200, out
}

func deleteKey(c *Req) (int, any) {
	res, err := c.Exec("DELETE FROM api_keys WHERE id = ?", c.id())
	check(err)
	n, err := res.RowsAffected()
	check(err)
	require(n > 0, 404, "key not found")
	return 204, nil
}

// --- job endpoints

func createJob(c *Req) (int, any) {
	m := c.body()
	q, _ := m["queue"].(string)
	queue := c.queue(q)
	payload, ok := m["payload"].(map[string]any)
	require(ok, 400, "payload: JSON object")
	priority := num(m, "priority", 0, 9, 5)
	delay := num(m, "delay", 0, 3600, 0)
	maxAttempts := num(m, "max_attempts", 1, 10, 3)
	var unique any
	if _, present := m["unique"]; present {
		unique = str(m, "unique", 1, 100)
	}
	if unique != nil {
		var id int64
		err := c.QueryRow("SELECT id FROM jobs WHERE queue = ? AND unique_key = ? AND state IN ('waiting', 'running')",
			queue, unique).Scan(&id)
		if err == nil {
			return 200, c.job(id).out("")
		}
		if err != sql.ErrNoRows {
			check(err)
		}
	}
	var id int64
	check(c.QueryRow(`INSERT INTO jobs (queue, payload, priority, max_attempts, unique_key, state, attempts, available_at)
		VALUES (?, ?, ?, ?, ?, 'waiting', 0, ?) RETURNING id`,
		queue, string(must(json.Marshal(payload))), priority, maxAttempts, unique, c.now+delay*1000).Scan(&id))
	return 201, c.job(id).out("")
}

func listJobs(c *Req) (int, any) {
	q := c.URL.Query()
	var where []string
	var args []any
	if name := q.Get("queue"); name != "" {
		where = append(where, "queue = ?")
		args = append(args, c.queue(name))
	} else {
		where = append(where, "queue IN ("+marks(len(c.queues))+")")
