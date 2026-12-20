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

const maxBody = 100000

const schema = `
CREATE TABLE IF NOT EXISTS api_keys (id INTEGER PRIMARY KEY, name TEXT NOT NULL, role TEXT NOT NULL,
	queues TEXT NOT NULL, hash TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS jobs (id INTEGER PRIMARY KEY, queue TEXT NOT NULL, payload TEXT NOT NULL,
	priority INTEGER NOT NULL, max_attempts INTEGER NOT NULL, unique_key TEXT, state TEXT NOT NULL,
	attempts INTEGER NOT NULL, result TEXT NOT NULL, error TEXT, available_at INTEGER NOT NULL,
	lease TEXT, lease_until INTEGER);
CREATE INDEX IF NOT EXISTS jobs_claim ON jobs (queue, state, priority, id);
CREATE INDEX IF NOT EXISTS jobs_unique ON jobs (queue, unique_key);
CREATE INDEX IF NOT EXISTS jobs_lease ON jobs (lease_until) WHERE state = 'running';`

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
	*sql.Tx
	R      *http.Request
	Raw    []byte
	Now    int64
	Role   string
	Queues []string
}

var db *sql.DB
var adminKey string

var queueName = regexp.MustCompile(`^[a-z0-9-]{1,40}$`)
var states = []string{"waiting", "running", "done", "failed", "cancelled"}
var sorts = map[string]string{"id": "id", "-id": "id DESC", "-priority": "priority DESC, id"}

type Job struct {
	ID          int64          `json:"id"`
	Queue       string         `json:"queue"`
	Payload     map[string]any `json:"payload"`
	Priority    int            `json:"priority"`
	MaxAttempts int            `json:"max_attempts"`
	Unique      *string        `json:"unique"`
	State       string         `json:"state"`
	Attempts    int            `json:"attempts"`
	Result      any            `json:"result"`
	Error       *string        `json:"error"`
	Lease       string         `json:"lease,omitempty"`
}

const jobCols = `id, queue, payload, priority, max_attempts, unique_key, state, attempts, result, error`

func send(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	json.MarshalWrite(w, v)
}

// handle runs f in one transaction (BEGIN IMMEDIATE via the DSN), after expiring leases,
// checking the key and its role. f returns the status and the body; a nil body means no content.
func handle(pattern string, f func(c *Req) (int, any), roles ...string) {
	http.HandleFunc(pattern, func(w http.ResponseWriter, r *http.Request) {
		defer func() {
			e := recover()
			if err, ok := e.(Error); ok {
				send(w, err.Status, err)
			} else if e != nil {
				log.Println(pattern, e, string(debug.Stack()))
				send(w, 500, Error{500, "internal error"})
			}
		}()
		body, err := io.ReadAll(http.MaxBytesReader(w, r.Body, maxBody))
		require(err == nil, 413, "body over 100000 bytes")
		tx := must(db.BeginTx(r.Context(), nil))
		defer tx.Rollback()
		c := &Req{Tx: tx, R: r, Raw: body, Now: time.Now().UnixMilli()}
		c.sweep()
		c.auth(roles)
		status, out := f(c)
		check(tx.Commit())
		if out == nil {
			w.WriteHeader(status)
			return
		}
		send(w, status, out)
	})
}

// sweep ends attempts whose lease has run out: "timeout", retried at once unless exhausted.
func (c *Req) sweep() {
	c.exec(`UPDATE jobs SET
		state = CASE WHEN attempts >= max_attempts THEN 'failed' ELSE 'waiting' END,
		error = 'timeout', lease = NULL, lease_until = NULL,
		available_at = CASE WHEN attempts >= max_attempts THEN available_at ELSE ? END
		WHERE state = 'running' AND lease_until <= ?`, c.Now, c.Now)
}

func (c *Req) auth(roles []string) {
	token, ok := strings.CutPrefix(c.R.Header.Get("Authorization"), "Bearer ")
	require(ok && token != "", 401, "missing or invalid key")
	if adminKey != "" && subtle.ConstantTimeCompare([]byte(token), []byte(adminKey)) == 1 {
		c.Role = "admin"
	} else {
		var queues string
		err := c.QueryRow("SELECT role, queues FROM api_keys WHERE hash = ?", sha(token)).Scan(&c.Role, &queues)
		if err == sql.ErrNoRows {
			panic(Error{401, "missing or invalid key"})
		}
		check(err)
		check(json.Unmarshal([]byte(queues), &c.Queues))
	}
	require(len(roles) == 0 || slices.Contains(roles, c.Role), 403, "your role may not use this")
}

func (c *Req) read(v any) {
	err := json.Unmarshal(c.Raw, v, json.MatchCaseInsensitiveNames(true))
	require(err == nil, 400, "invalid JSON or wrong type")
}

func (c *Req) id(name string) int64 {
	n, _ := strconv.ParseInt(c.R.PathValue(name), 10, 64)
	return n
}

func (c *Req) exec(query string, args ...any) {
	_, err := c.Exec(query, args...)
	check(err)
}

func (c *Req) allowed(queue string) {
	require(slices.Contains(c.Queues, queue), 403, "queue not allowed for this key")
}

// queueIn returns an SQL condition restricting queue to the queues of the key.
func (c *Req) queueIn() (string, []any) {
	marks := make([]string, len(c.Queues))
	args := make([]any, len(c.Queues))
	for i, q := range c.Queues {
		marks[i] = "?"
		args[i] = q
	}
	return "queue IN (" + strings.Join(marks, ", ") + ")", args
}

func scanJob(rows *sql.Rows) Job {
	var j Job
	var payload, result string
	var unique, errMsg sql.NullString
	check(rows.Scan(&j.ID, &j.Queue, &payload, &j.Priority, &j.MaxAttempts, &unique, &j.State, &j.Attempts, &result, &errMsg))
	check(json.Unmarshal([]byte(payload), &j.Payload))
	check(json.Unmarshal([]byte(result), &j.Result))
	if unique.Valid {
		j.Unique = &unique.String
	}
	if errMsg.Valid {
		j.Error = &errMsg.String
	}
	return j
}

func (c *Req) jobsWhere(where string, args []any, order string, limit int) []Job {
	args = append(args, limit)
	rows := must(c.Query("SELECT "+jobCols+" FROM jobs WHERE "+where+" ORDER BY "+order+" LIMIT ?", args...))
	defer rows.Close()
	out := []Job{}
	for rows.Next() {
		out = append(out, scanJob(rows))
	}
	check(rows.Err())
	return out
}

// job loads a job the key may see; otherwise 404.
func (c *Req) job(id int64) Job {
	in, args := c.queueIn()
	jobs := c.jobsWhere("id = ? AND "+in, append([]any{id}, args...), "id", 1)
	require(len(jobs) > 0, 404, "not found")
	return jobs[0]
}

// checkLease gives 409 unless lease is the lease of the present attempt of a running job.
func (c *Req) checkLease(id int64, lease string) {
	var cur string
	check(c.QueryRow("SELECT COALESCE(lease, '') FROM jobs WHERE id = ?", id).Scan(&cur))
	require(cur != "" && cur == lease, 409, "lease does not belong to the current attempt")
}

func optInt(p *int, def, lo, hi int, name string) int {
	if p == nil {
		return def
	}
	require(*p >= lo && *p <= hi, 400, name+" out of range")
	return *p
}

func length(s string, lo, hi int) bool {
	n := utf8.RuneCountInString(s)
	return lo <= n && n <= hi
}

func sha(s string) string {
	return fmt.Sprintf("%x", sha256.Sum256([]byte(s)))
}

// --- keys

type keyView struct {
	ID     int64    `json:"id"`
	Name   string   `json:"name"`
	Role   string   `json:"role"`
	Queues []string `json:"queues"`
	Key    string   `json:"key,omitempty"`
}

func createKey(c *Req) (int, any) {
	var in struct {
		Name   *string  `json:"name"`
		Role   *string  `json:"role"`
		Queues []string `json:"queues"`
	}
	c.read(&in)
	require(in.Name != nil && length(*in.Name, 1, 50), 400, "name: 1 to 50 characters")
	require(in.Role != nil && (*in.Role == "producer" || *in.Role == "worker"), 400, "role: producer or worker")
	require(len(in.Queues) >= 1 && len(in.Queues) <= 20, 400, "queues: 1 to 20 names")
	for _, q := range in.Queues {
		require(queueName.MatchString(q), 400, "queue: 1 to 40 of a-z, 0-9, -")
	}
	queues := must(json.Marshal(in.Queues))
	key := rand.Text()
	var id int64
	check(c.QueryRow("INSERT INTO api_keys (name, role, queues, hash) VALUES (?, ?, ?, ?) RETURNING id",
		*in.Name, *in.Role, string(queues), sha(key)).Scan(&id))
	return 201, keyView{ID: id, Name: *in.Name, Role: *in.Role, Queues: in.Queues, Key: key}
}

func listKeys(c *Req) (int, any) {
	rows := must(c.Query("SELECT id, name, role, queues FROM api_keys ORDER BY id"))
	defer rows.Close()
	out := []keyView{}
	for rows.Next() {
		var k keyView
		var queues string
		check(rows.Scan(&k.ID, &k.Name, &k.Role, &queues))
		check(json.Unmarshal([]byte(queues), &k.Queues))
		out = append(out, k)
	}
	check(rows.Err())
	return 200, out
}

func deleteKey(c *Req) (int, any) {
	res := must(c.Exec("DELETE FROM api_keys WHERE id = ?", c.id("id")))
	n := must(res.RowsAffected())
	require(n > 0, 404, "not found")
	return 204, nil
}

// --- jobs

func createJob(c *Req) (int, any) {
	var in struct {
		Queue       *string         `json:"queue"`
		Payload     *map[string]any `json:"payload"`
		Priority    *int            `json:"priority"`
		Delay       *int            `json:"delay"`
		MaxAttempts *int            `json:"max_attempts"`
		Unique      *string         `json:"unique"`
	}
	c.read(&in)
	require(in.Queue != nil && queueName.MatchString(*in.Queue), 400, "queue: 1 to 40 of a-z, 0-9, -")
	require(in.Payload != nil, 400, "payload: a JSON object")
	payloadMap := *in.Payload
	if payloadMap == nil {
		payloadMap = map[string]any{}
	}
	priority := optInt(in.Priority, 5, 0, 9, "priority")
	delay := optInt(in.Delay, 0, 0, 3600, "delay")
	maxAttempts := optInt(in.MaxAttempts, 3, 1, 10, "max_attempts")
	require(in.Unique == nil || length(*in.Unique, 1, 100), 400, "unique: 1 to 100 characters")
	c.allowed(*in.Queue)

	var unique any
	if in.Unique != nil {
		unique = *in.Unique
		var existing int64
		err := c.QueryRow(`SELECT id FROM jobs WHERE queue = ? AND unique_key = ? AND state IN ('waiting', 'running')`,
			*in.Queue, *in.Unique).Scan(&existing)
		if err == nil {
			return 200, c.job(existing)
		} else if err != sql.ErrNoRows {
			check(err)
		}
	}
	payload := must(json.Marshal(payloadMap))
	var id int64
	check(c.QueryRow(`INSERT INTO jobs (queue, payload, priority, max_attempts, unique_key, state, attempts, result, available_at)
		VALUES (?, ?, ?, ?, ?, 'waiting', 0, 'null', ?) RETURNING id`,
		*in.Queue, string(payload), priority, maxAttempts, unique, c.Now+int64(delay)*1000).Scan(&id))
	return 201, c.job(id)
}

func listJobs(c *Req) (int, any) {
	q := c.R.URL.Query()
	where, args := c.queueIn()
	if q.Has("queue") {
		name := q.Get("queue")
		require(queueName.MatchString(name), 400, "queue: 1 to 40 of a-z, 0-9, -")
		c.allowed(name)
		where, args = "queue = ?", []any{name}
	}
	if q.Has("state") {
		require(slices.Contains(states, q.Get("state")), 400, "invalid state")
		where += " AND state = ?"
		args = append(args, q.Get("state"))
	}
	sortKey := "id"
	if q.Has("sort") {
		sortKey = q.Get("sort")
	}
	order, ok := sorts[sortKey]
	require(ok, 400, "sort: id, -id or -priority")
	limit := 50
	if q.Has("limit") {
		n, err := strconv.Atoi(q.Get("limit"))
		require(err == nil && n >= 1 && n <= 100, 400, "limit: 1 to 100")
		limit = n
	}
	return 200, c.jobsWhere(where, args, order, limit)
}

func getJob(c *Req) (int, any) {
	return 200, c.job(c.id("id"))
}

func cancelJob(c *Req) (int, any) {
	j := c.job(c.id("id"))
	require(j.State == "waiting", 409, "only waiting jobs can be cancelled")
	c.exec("UPDATE jobs SET state = 'cancelled' WHERE id = ?", j.ID)
	return 200, c.job(j.ID)
}

type stat struct {
	Queue     string `json:"queue"`
	Waiting   int    `json:"waiting"`
	Running   int    `json:"running"`
	Done      int    `json:"done"`
	Failed    int    `json:"failed"`
	Cancelled int    `json:"cancelled"`
}

func (c *Req) countStates(queue string) stat {
	s := stat{Queue: queue}
	counts := map[string]*int{"waiting": &s.Waiting, "running": &s.Running, "done": &s.Done,
		"failed": &s.Failed, "cancelled": &s.Cancelled}
	rows := must(c.Query("SELECT state, count(*) FROM jobs WHERE queue = ? GROUP BY state", queue))
	defer rows.Close()
	for rows.Next() {
		var state string
		var n int
		check(rows.Scan(&state, &n))
		if p, ok := counts[state]; ok {
			*p = n
		}
	}
	check(rows.Err())
	return s
}

func stats(c *Req) (int, any) {
	queues := slices.Clone(c.Queues)
	slices.Sort(queues)
	queues = slices.Compact(queues)
	out := []stat{}
	for _, q := range queues {
		out = append(out, c.countStates(q))
	}
	return 200, out
}

func claim(c *Req) (int, any) {
	var in struct {
		Queue   *string `json:"queue"`
		Seconds *int    `json:"seconds"`
	}
	c.read(&in)
	require(in.Queue != nil && queueName.MatchString(*in.Queue), 400, "queue: 1 to 40 of a-z, 0-9, -")
	seconds := optInt(in.Seconds, 60, 1, 3600, "seconds")
	c.allowed(*in.Queue)
	found := c.jobsWhere("queue = ? AND state = 'waiting' AND available_at <= ?",
		[]any{*in.Queue, c.Now}, "priority DESC, id", 1)
	if len(found) == 0 {
		return 204, nil
	}
	j := found[0]
	j.Lease = rand.Text()
	c.exec("UPDATE jobs SET state = 'running', attempts = attempts + 1, lease = ?, lease_until = ? WHERE id = ?",
		j.Lease, c.Now+int64(seconds)*1000, j.ID)
	j.State = "running"
	j.Attempts++
	return 200, j
}

func extend(c *Req) (int, any) {
	id := c.id("id")
	c.job(id)
	var in struct {
		Lease   *string `json:"lease"`
		Seconds *int    `json:"seconds"`
	}
	c.read(&in)
	require(in.Lease != nil, 400, "lease: required")
	seconds := optInt(in.Seconds, 60, 1, 3600, "seconds")
	c.checkLease(id, *in.Lease)
	c.exec("UPDATE jobs SET lease_until = ? WHERE id = ?", c.Now+int64(seconds)*1000, id)
	return 200, c.job(id)
}

func done(c *Req) (int, any) {
	id := c.id("id")
	c.job(id)
	var in struct {
		Lease  *string `json:"lease"`
		Result any     `json:"result"`
	}
	c.read(&in)
	require(in.Lease != nil, 400, "lease: required")
	c.checkLease(id, *in.Lease)
	result := must(json.Marshal(in.Result))
	c.exec("UPDATE jobs SET state = 'done', result = ?, lease = NULL, lease_until = NULL WHERE id = ?",
		string(result), id)
	return 200, c.job(id)
}

func fail(c *Req) (int, any) {
	id := c.id("id")
	c.job(id)
	var in struct {
		Lease   *string `json:"lease"`
		Error   *string `json:"error"`
		RetryIn *int    `json:"retry_in"`
	}
	c.read(&in)
	require(in.Lease != nil, 400, "lease: required")
	require(in.Error != nil && length(*in.Error, 1, 500), 400, "error: 1 to 500 characters")
	retry := optInt(in.RetryIn, 0, 0, 3600, "retry_in")
	c.checkLease(id, *in.Lease)
	c.exec(`UPDATE jobs SET
		state = CASE WHEN attempts >= max_attempts THEN 'failed' ELSE 'waiting' END,
		error = ?, lease = NULL, lease_until = NULL,
		available_at = CASE WHEN attempts >= max_attempts THEN available_at ELSE ? END
		WHERE id = ?`, *in.Error, c.Now+int64(retry)*1000, id)
	return 200, c.job(id)
}

func main() {
	if len(os.Args) != 3 {
		log.Fatal("usage: service PORT DATADIR")
	}
	adminKey = os.Getenv("ADMIN_KEY")
	check(os.MkdirAll(os.Args[2], 0o755))
	var err error
	db, err = sql.Open("sqlite", "file:"+os.Args[2]+"/data.db?_txlock=immediate&_pragma=busy_timeout(20000)"+
		"&_pragma=journal_mode(WAL)&_pragma=synchronous(NORMAL)")
	if err != nil {
		log.Fatal(err)
	}
	db.SetMaxOpenConns(1)
	if _, err := db.Exec(schema); err != nil {
		log.Fatal(err)
	}

	http.HandleFunc("GET /health", func(w http.ResponseWriter, r *http.Request) {
		send(w, 200, "ok")
	})
	handle("POST /keys", createKey, "admin")
	handle("GET /keys", listKeys, "admin")
	handle("DELETE /keys/{id}", deleteKey, "admin")
	handle("POST /jobs", createJob, "producer")
	handle("GET /jobs", listJobs, "producer", "worker")
	handle("GET /jobs/{id}", getJob, "producer", "worker")
	handle("POST /jobs/{id}/cancel", cancelJob, "producer")
	handle("GET /stats", stats, "producer", "worker")
	handle("POST /claim", claim, "worker")
	handle("POST /jobs/{id}/extend", extend, "worker")
	handle("POST /jobs/{id}/done", done, "worker")
	handle("POST /jobs/{id}/fail", fail, "worker")
	http.HandleFunc("/", func(w http.ResponseWriter, r *http.Request) {
		send(w, 404, Error{404, "not found"})
	})

	log.Fatal((&http.Server{Addr: "127.0.0.1:" + os.Args[1], ReadTimeout: time.Minute}).ListenAndServe())
}
```