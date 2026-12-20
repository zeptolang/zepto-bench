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
		args = append(args, anys(c.queues)...)
	}
	if state := q.Get("state"); state != "" {
		require(slices.Contains(states, state), 400, "invalid state")
		where = append(where, "state = ?")
		args = append(args, state)
	}
	order := map[string]string{"": "id", "id": "id", "-id": "id DESC", "-priority": "priority DESC, id"}[q.Get("sort")]
	require(order != "", 400, "invalid sort")
	limit := int64(50)
	if s := q.Get("limit"); s != "" {
		n, err := strconv.ParseInt(s, 10, 64)
		require(err == nil && n >= 1 && n <= 100, 400, "limit: 1 to 100")
		limit = n
	}
	args = append(args, limit)
	js := c.jobs(jobSelect+"WHERE "+strings.Join(where, " AND ")+" ORDER BY "+order+" LIMIT ?", args...)
	return 200, outs(js)
}

func getJob(c *Req) (int, any) {
	return 200, c.job(c.id()).out("")
}

func cancelJob(c *Req) (int, any) {
	j := c.job(c.id())
	require(j.State == "waiting", 409, "only waiting jobs can be cancelled")
	_, err := c.Exec("UPDATE jobs SET state = 'cancelled' WHERE id = ?", j.ID)
	check(err)
	j.State = "cancelled"
	return 200, j.out("")
}

type Stat struct {
	Queue     string `json:"queue"`
	Waiting   int64  `json:"waiting"`
	Running   int64  `json:"running"`
	Done      int64  `json:"done"`
	Failed    int64  `json:"failed"`
	Cancelled int64  `json:"cancelled"`
}

func stats(c *Req) (int, any) {
	queues := slices.Clone(c.queues)
	slices.Sort(queues)
	rows, err := c.Query("SELECT queue, state, count(*) FROM jobs WHERE queue IN ("+marks(len(queues))+") GROUP BY queue, state",
		anys(queues)...)
	check(err)
	defer rows.Close()
	counts := map[string]map[string]int64{}
	for rows.Next() {
		var queue, state string
		var n int64
		check(rows.Scan(&queue, &state, &n))
		if counts[queue] == nil {
			counts[queue] = map[string]int64{}
		}
		counts[queue][state] = n
	}
	check(rows.Err())
	out := []Stat{}
	for _, q := range queues {
		n := counts[q]
		out = append(out, Stat{q, n["waiting"], n["running"], n["done"], n["failed"], n["cancelled"]})
	}
	return 200, out
}

func claim(c *Req) (int, any) {
	m := c.body()
	q, _ := m["queue"].(string)
	queue := c.queue(q)
	seconds := num(m, "seconds", 1, 3600, 60)
	var id int64
	err := c.QueryRow(`SELECT id FROM jobs WHERE queue = ? AND state = 'waiting' AND available_at <= ?
		ORDER BY priority DESC, id LIMIT 1`, queue, c.now).Scan(&id)
	if err == sql.ErrNoRows {
		return 204, nil
	}
	check(err)
	lease := rand.Text()
	_, err = c.Exec("UPDATE jobs SET state = 'running', attempts = attempts + 1, lease = ?, lease_until = ? WHERE id = ?",
		lease, c.now+seconds*1000, id)
	check(err)
	return 200, c.job(id).out(lease)
}

func extend(c *Req) (int, any) {
	m := c.body()
	lease := str(m, "lease", 1, 200)
	seconds := num(m, "seconds", 1, 3600, 60)
	id := c.id()
	c.holder(id, lease)
	_, err := c.Exec("UPDATE jobs SET lease_until = ? WHERE id = ?", c.now+seconds*1000, id)
	check(err)
	return 200, c.job(id).out("")
}

func done(c *Req) (int, any) {
	m := c.body()
	lease := str(m, "lease", 1, 200)
	result := m["result"]
	id := c.id()
	c.holder(id, lease)
	var resultJSON any // nil stores NULL
	if result != nil {
		resultJSON = string(must(json.Marshal(result)))
	}
	_, err := c.Exec("UPDATE jobs SET state = 'done', result = ?, lease = NULL, lease_until = NULL WHERE id = ?",
		resultJSON, id)
	check(err)
	return 200, c.job(id).out("")
}

func fail(c *Req) (int, any) {
	m := c.body()
	lease := str(m, "lease", 1, 200)
	text := str(m, "error", 1, 500)
	retry := num(m, "retry_in", 0, 3600, 0)
	id := c.id()
	j := c.holder(id, lease)
	state := "waiting"
	if j.Attempts >= j.MaxAttempts {
		state = "failed"
	}
	_, err := c.Exec("UPDATE jobs SET state = ?, error = ?, lease = NULL, lease_until = NULL, available_at = ? WHERE id = ?",
		state, text, c.now+retry*1000, id)
	check(err)
	return 200, c.job(id).out("")
}

func main() {
	adminKey = os.Getenv("ADMIN_KEY")
	check(os.MkdirAll(os.Args[2], 0o755))
	var err error
	db, err = sql.Open("sqlite", "file:"+os.Args[2]+"/data.db?_txlock=immediate&_pragma=busy_timeout(20000)&_pragma=journal_mode(WAL)&_pragma=synchronous(NORMAL)")
	check(err)
	db.SetMaxOpenConns(1)
	_, err = db.Exec(schema)
	check(err)

	handle("GET /health", nil, func(c *Req) (int, any) { return 200, map[string]string{"status": "ok"} })
	handle("POST /keys", []string{"admin"}, createKey)
	handle("GET /keys", []string{"admin"}, listKeys)
	handle("DELETE /keys/{id}", []string{"admin"}, deleteKey)
	handle("POST /jobs", []string{"producer"}, createJob)
	handle("GET /jobs", []string{"producer", "worker"}, listJobs)
	handle("GET /jobs/{id}", []string{"producer", "worker"}, getJob)
	handle("POST /jobs/{id}/cancel", []string{"producer"}, cancelJob)
	handle("GET /stats", []string{"producer", "worker"}, stats)
	handle("POST /claim", []string{"worker"}, claim)
	handle("POST /jobs/{id}/extend", []string{"worker"}, extend)
	handle("POST /jobs/{id}/done", []string{"worker"}, done)
	handle("POST /jobs/{id}/fail", []string{"worker"}, fail)
	handle("/", allRoles, func(c *Req) (int, any) { panic(Error{404, "not found"}) })

	srv := &http.Server{Addr: "127.0.0.1:" + os.Args[1], ReadTimeout: time.Minute}
	log.Fatal(srv.ListenAndServe())
}
```