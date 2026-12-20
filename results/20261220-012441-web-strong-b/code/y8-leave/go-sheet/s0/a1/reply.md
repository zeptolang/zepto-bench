```go
package main

import (
	"bytes"
	"crypto/rand"
	"crypto/sha256"
	"crypto/subtle"
	"database/sql"
	"encoding/csv"
	"encoding/json/v2"
	"fmt"
	"io"
	"log"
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

const dateLayout = "2006-01-02"

var schemaStmts = []string{
	`CREATE TABLE IF NOT EXISTS employees (
		id INTEGER PRIMARY KEY,
		name TEXT NOT NULL,
		email TEXT NOT NULL UNIQUE,
		manager_id INTEGER REFERENCES employees (id),
		days INTEGER NOT NULL,
		key_hash TEXT NOT NULL UNIQUE)`,
	`CREATE TABLE IF NOT EXISTS holidays (date TEXT PRIMARY KEY)`,
	`CREATE TABLE IF NOT EXISTS requests (
		id INTEGER PRIMARY KEY,
		employee_id INTEGER NOT NULL REFERENCES employees (id) ON DELETE CASCADE,
		type TEXT NOT NULL,
		from_date TEXT NOT NULL,
		to_date TEXT NOT NULL,
		days INTEGER NOT NULL,
		comment TEXT NOT NULL,
		status TEXT NOT NULL,
		decided_by TEXT)`,
	`CREATE INDEX IF NOT EXISTS requests_by_employee ON requests (employee_id, status)`,
}

var (
	db       *sql.DB
	adminKey string
	yearRe   = regexp.MustCompile(`^[0-9]{4}$`)
)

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

// notFound maps sql.ErrNoRows to 404.
func notFound(err error) {
	require(err != sql.ErrNoRows, 404, "not found")
	check(err)
}

func sha(s string) string {
	return fmt.Sprintf("%x", sha256.Sum256([]byte(s)))
}

func length(s string, lo, hi int) bool {
	n := utf8.RuneCountInString(s)
	return lo <= n && n <= hi
}

func parseDate(s string) (time.Time, bool) {
	t, err := time.Parse(dateLayout, s)
	return t, err == nil && len(s) == 10
}

// safeCell protects text cells against spreadsheet formula injection.
func safeCell(s string) string {
	if s != "" && strings.ContainsRune("=+-@\t\r", rune(s[0])) {
		return "'" + s
	}
	return s
}

type rawCSV []byte

type Req struct {
	*http.Request
	*sql.Tx
	payload []byte
	HR      bool   // valid X-Admin-Key
	User    int64  // employee id of a valid X-Api-Key, 0 otherwise
	Name    string // name of that employee
}

func (c *Req) needHR() {
	require(c.HR, 403, "HR key required")
}

func (c *Req) needEmployee() {
	require(c.User != 0, 401, "valid X-Api-Key required")
}

// read fills v; missing fields keep their value, null gives nil pointers.
func (c *Req) read(v any) {
	err := json.Unmarshal(c.payload, v, json.MatchCaseInsensitiveNames(true))
	require(err == nil, 400, "invalid JSON or wrong type")
}

func (c *Req) id(name string) int64 {
	n, err := strconv.ParseInt(c.PathValue(name), 10, 64)
	require(err == nil, 400, "invalid id")
	return n
}

func (c *Req) year() string {
	y := c.URL.Query().Get("year")
	require(yearRe.MatchString(y), 400, "year: four digits, e.g. 2031")
	return y
}

func (c *Req) exec(query string, args ...any) sql.Result {
	return must(c.Exec(query, args...))
}

func (c *Req) scalar(query string, args ...any) int {
	var n int
	check(c.QueryRow(query, args...).Scan(&n))
	return n
}

func (c *Req) employeeExists(id int64) bool {
	return c.scalar("SELECT COUNT(*) FROM employees WHERE id = ?", id) > 0
}

// list runs query and converts each row with get. Never returns nil.
func list[T any](c *Req, get func(*sql.Rows) (T, error), query string, args ...any) []T {
	rows := must(c.Query(query, args...))
	defer rows.Close()
	out := []T{}
	for rows.Next() {
		item, err := get(rows)
		check(err)
		out = append(out, item)
	}
	check(rows.Err())
	return out
}

func one[T any](c *Req, get func(*sql.Rows) (T, error), query string, args ...any) T {
	rows := list(c, get, query, args...)
	require(len(rows) > 0, 404, "not found")
	return rows[0]
}

// handle registers a route. f runs in one transaction (BEGIN IMMEDIATE, see DSN).
// It returns the answer's data, a rawCSV, or panics with Error.
func handle(pattern string, status int, f func(c *Req) any) {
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
		payload, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 1<<20))
		if err != nil {
			io.CopyN(io.Discard, r.Body, 32<<20) // so the client still sees the answer
			panic(Error{413, "body over 1 MB"})
		}
		c := &Req{Request: r, payload: payload}
		c.Tx = must(db.BeginTx(r.Context(), nil))
		defer c.Rollback()
		c.authenticate()
		out := f(c)
		check(c.Commit())
		if raw, ok := out.(rawCSV); ok {
			w.Header().Set("Content-Type", "text/csv; charset=utf-8")
			w.WriteHeader(status)
			w.Write(raw)
			return
		}
		send(status, out)
	})
}

// authenticate resolves X-Admin-Key and X-Api-Key inside the transaction.
func (c *Req) authenticate() {
	key := c.Header.Get("X-Admin-Key")
	c.HR = adminKey != "" && subtle.ConstantTimeCompare([]byte(key), []byte(adminKey)) == 1
	if apiKey := c.Header.Get("X-Api-Key"); apiKey != "" {
		err := c.QueryRow("SELECT id, name FROM employees WHERE key_hash = ?", sha(apiKey)).Scan(&c.User, &c.Name)
		if err != sql.ErrNoRows {
			check(err)
		}
	}
}

// --- employees

type Employee struct {
	ID        int64  `json:"id"`
	Name      string `json:"name"`
	Email     string `json:"email"`
	ManagerID *int64 `json:"manager_id"`
	Days      int    `json:"days"`
}

const employeeSQL = `SELECT e.id, e.name, e.email, e.manager_id, e.days FROM employees e `

func employeeRow(r *sql.Rows) (e Employee, err error) {
	err = r.Scan(&e.ID, &e.Name, &e.Email, &e.ManagerID, &e.Days)
	return
}

// checkManager makes sure manager exists and that id is not in the chain above it.
func (c *Req) checkManager(id, manager int64) {
	require(c.employeeExists(manager), 400, "manager_id: no such employee")
	for m := manager; ; {
		require(m != id, 409, "nobody may be their own manager, directly or indirectly")
		var next *int64
		notFound(c.QueryRow("SELECT manager_id FROM employees WHERE id = ?", m).Scan(&next))
		if next == nil {
			return
		}
		m = *next
	}
}

func createEmployee(c *Req) any {
	c.needHR()
	var in struct {
		Name      *string `json:"name"`
		Email     *string `json:"email"`
		ManagerID *int64  `json:"manager_id"`
		Days      *int    `json:"days"`
	}
	c.read(&in)
	require(in.Name != nil && length(*in.Name, 1, 80), 400, "name: 1 to 80 characters")
	require(in.Email != nil && length(*in.Email, 3, 100) && strings.Contains(*in.Email, "@"), 400,
		"email: 3 to 100 characters with an @")
	require(in.Days != nil && *in.Days >= 0 && *in.Days <= 60, 400, "days: integer 0 to 60")
	if in.ManagerID != nil {
		require(c.employeeExists(*in.ManagerID), 400, "manager_id: no such employee")
	}
	require(c.scalar("SELECT COUNT(*) FROM employees WHERE email = ?", *in.Email) == 0, 409, "email is already used")
	key := rand.Text()
	id := must(c.exec(`INSERT INTO employees (name, email, manager_id, days, key_hash) VALUES (?, ?, ?, ?, ?)`,
		*in.Name, *in.Email, in.ManagerID, *in.Days, sha(key)).LastInsertId())
	e := one(c, employeeRow, employeeSQL+"WHERE e.id = ?", id)
	return map[string]any{
		"id": e.ID, "name": e.Name, "email": e.Email, "manager_id": e.ManagerID,
		"days": e.Days, "api_key": key,
	}
}

func listEmployees(c *Req) any {
	c.needHR()
	q := strings.ToLower(c.URL.Query().Get("q"))
	out := []Employee{}
	for _, e := range list(c, employeeRow, employeeSQL+"ORDER BY e.name, e.id") {
		if strings.Contains(strings.ToLower(e.Name), q) {
			out = append(out, e)
		}
	}
	return out
}

func patchEmployee(c *Req) any {
	c.needHR()
	id := c.id("id")
	e := one(c, employeeRow, employeeSQL+"WHERE e.id = ?", id)
	in := struct {
		ManagerID *int64 `json:"manager_id"`
		Days      *int   `json:"days"`
	}{e.ManagerID, &e.Days}
	c.read(&in)
	require(in.Days != nil && *in.Days >= 0 && *in.Days <= 60, 400, "days: integer 0 to 60")
	if in.ManagerID != nil {
		c.checkManager(id, *in.ManagerID)
	}
	c.exec("UPDATE employees SET manager_id = ?, days = ? WHERE id = ?", in.ManagerID, *in.Days, id)
	return one(c, employeeRow, employeeSQL+"WHERE e.id = ?", id)
}

func resetKey(c *Req) any {
	c.needHR()
	id := c.id("id")
	require(c.employeeExists(id), 404, "not found")
	key := rand.Text()
	c.exec("UPDATE employees SET key_hash = ? WHERE id = ?", sha(key), id)
	return map[string]any{"api_key": key}
}

func putHoliday(c *Req) any {
	c.needHR()
	date := c.PathValue("date")
	_, ok := parseDate(date)
	require(ok, 400, "date: like 2031-05-20")
	c.exec("INSERT OR IGNORE INTO holidays (date) VALUES (?)", date)
	return map[string]any{"date": date}
}

// --- requests

type Request struct {
	ID        int64   `json:"id"`
	Employee  string  `json:"employee"`
	Type      string  `json:"type"`
	From      string  `json:"from"`
	To        string  `json:"to"`
	Days      int     `json:"days"`
	Comment   *string `json:"comment"`
	Status    string  `json:"status"`
	DecidedBy *string `json:"decided_by"`
}

const requestSQL = `SELECT r.id, e.name, r.type, r.from_date, r.to_date, r.days, r.comment, r.status, r.decided_by
	FROM requests r JOIN employees e ON e.id = r.employee_id `

func requestRow(r *sql.Rows) (q Request, err error) {
	err = r.Scan(&q.ID, &q.Employee, &q.Type, &q.From, &q.To, &q.Days, &q.Comment, &q.Status, &q.DecidedBy)
	return
}

// hideComment: the manager never sees why somebody is sick.
func hideComment(q *Request) {
	if q.Type == "sick" {
		q.Comment = nil
	}
}

func hideSick(rs []Request) []Request {
	for i := range rs {
		hideComment(&rs[i])
	}
	return rs
}

func dateRow(r *sql.Rows) (d string, err error) {
	err = r.Scan(&d)
	return
}

// workdays counts the days from `from` to `to` (both included) without weekends and holidays.
func (c *Req) workdays(from, to string) int {
	holiday := map[string]bool{}
	for _, d := range list(c, dateRow, "SELECT date FROM holidays WHERE date BETWEEN ? AND ?", from, to) {
		holiday[d] = true
	}
	f, _ := time.Parse(dateLayout, from)
	t, _ := time.Parse(dateLayout, to)
	n := 0
	for d := f; !d.After(t); d = d.AddDate(0, 0, 1) {
		wd := d.Weekday()
		if wd == time.Saturday || wd == time.Sunday || holiday[d.Format(dateLayout)] {
			continue
		}
		n++
	}
	return n
}

func createRequest(c *Req) any {
	c.needEmployee()
	var in struct {
		Type    *string `json:"type"`
		From    *string `json:"from"`
		To      *string `json:"to"`
		Comment *string `json:"comment"`
	}
	c.read(&in)
	require(in.Type != nil && in.From != nil && in.To != nil, 400, "type, from and to are required")
	typ := *in.Type
	require(slices.Contains([]string{"vacation", "unpaid", "sick"}, typ), 400, "type: vacation, unpaid or sick")
	from, ok1 := parseDate(*in.From)
	to, ok2 := parseDate(*in.To)
	require(ok1 && ok2, 400, "from and to: dates like 2031-05-20")
	require(!from.After(to), 400, "from is after to")
	require(from.Year() == to.Year(), 400, "from and to must be in the same year")
	comment := ""
	if in.Comment != nil {
		comment = *in.Comment
	}
	require(length(comment, 0, 500), 400, "comment: up to 500 characters")
	days := c.workdays(*in.From, *in.To)
	require(days >= 1, 400, "the range contains no working day")

	employee := one(c, employeeRow, employeeSQL+"WHERE e.id = ?", c.User)
	status := "pending"
	if typ == "sick" {
		status = "approved"
	}
	require(c.scalar(`SELECT COUNT(*) FROM requests WHERE employee_id = ? AND status IN ('pending', 'approved')
		AND from_date <= ? AND to_date >= ?`, c.User, *in.To, *in.From) == 0, 409,
		"overlaps with another pending or approved request")
	if typ == "vacation" {
		used := c.scalar(`SELECT COALESCE(SUM(days), 0) FROM requests WHERE employee_id = ? AND type = 'vacation'
			AND status IN ('pending', 'approved') AND substr(from_date, 1, 4) = ?`, c.User, (*in.From)[:4])
		require(used+days <= employee.Days, 409, "not enough vacation days left this year")
	}
	id := must(c.exec(`INSERT INTO requests (employee_id, type, from_date, to_date, days, comment, status)
		VALUES (?, ?, ?, ?, ?, ?, ?)`, c.User, typ, *in.From, *in.To, days, comment, status).LastInsertId())
	return one(c, requestRow, requestSQL+"WHERE r.id = ?", id)
}

func filters(c *Req) (string, string) {
	q := c.URL.Query()
	status, typ := q.Get("status"), q.Get("type")
	require(status == "" || slices.Contains([]string{"pending", "approved", "rejected", "cancelled"}, status), 400,
		"status: pending, approved, rejected or cancelled")
	require(typ == "" || slices.Contains([]string{"vacation", "unpaid", "sick"}, typ), 400,
		"type: vacation, unpaid or sick")
	return status, typ
}

func myRequests(c *Req) any {
	c.needEmployee()
	status, typ := filters(c)
	return list(c, requestRow, requestSQL+`WHERE r.employee_id = ? AND (? = '' OR r.status = ?)
		AND (? = '' OR r.type = ?) ORDER BY r.from_date, r.id`, c.User, status, status, typ, typ)
}

func teamRequests(c *Req) any {
	c.needEmployee()
	status, typ := filters(c)
	out := list(c, requestRow, requestSQL+`WHERE e.manager_id = ? AND (? = '' OR r.status = ?)
		AND (? = '' OR r.type = ?) ORDER BY r.from_date, r.id`, c.User, status, status, typ, typ)
	return hideSick(out)
}

func decide(c *Req) any {
	require(c.HR || c.User != 0, 401, "valid X-Api-Key or X-Admin-Key required")
	id := c.id("id")
	var manager *int64
	var status string
	notFound(c.QueryRow(`SELECT e.manager_id, r.status FROM requests r
		JOIN employees e ON e.id = r.employee_id WHERE r.id = ?`, id).Scan(&manager, &status))
	require(c.HR || (manager != nil && *manager == c.User), 403, "only the manager or HR decides")
	var in struct {
		Approve *bool `json:"approve"`
	}
	c.read(&in)
	require(in.Approve != nil, 400, "approve: true or false")
	require(status == "pending", 409, "request is not pending")
	decided, newStatus := "HR", "rejected"
	if !c.HR {
		decided = c.Name
	}
	if *in.Approve {
		newStatus = "approved"
	}
	c.exec("UPDATE requests SET status = ?, decided_by = ? WHERE id = ?", newStatus, decided, id)
	out := one(c, requestRow, requestSQL+"WHERE r.id = ?", id)
	if !c.HR {
		hideComment(&out)
	}
	return out
}

func cancelRequest(c *Req) any {
	c.needEmployee()
	id := c.id("id")
	var owner int64
	var status string
	notFound(c.QueryRow("SELECT employee_id, status FROM requests WHERE id = ?", id).Scan(&owner, &status))
	require(owner == c.User, 403, "not your request")
	require(status == "pending" || status == "approved", 409, "only pending or approved requests can be cancelled")
	c.exec("UPDATE requests SET status = 'cancelled' WHERE id = ?", id)
	return one(c, requestRow, requestSQL+"WHERE r.id = ?", id)
}

// --- overview

type balance struct {
	Employee
	Taken, Pending int
}

const balanceSQL = `SELECT e.id, e.name, e.email, e.manager_id, e.days,
	(SELECT COALESCE(SUM(r.days), 0) FROM requests r WHERE r.employee_id = e.id AND r.type = 'vacation'
		AND r.status = 'approved' AND substr(r.from_date, 1, 4) = ?),
	(SELECT COALESCE(SUM(r.days), 0) FROM requests r WHERE r.employee_id = e.id AND r.type = 'vacation'
		AND r.status = 'pending' AND substr(r.from_date, 1, 4) = ?)
	FROM employees e `

func balanceRow(r *sql.Rows) (b balance, err error) {
	err = r.Scan(&b.ID, &b.Name, &b.Email, &b.ManagerID, &b.Days, &b.Taken, &b.Pending)
	return
}

func me(c *Req) any {
	c.needEmployee()
	year := c.year()
	b := one(c, balanceRow, balanceSQL+"WHERE e.id = ?", year, year, c.User)
	return map[string]any{
		"id": b.ID, "name": b.Name, "email": b.Email, "manager_id": b.ManagerID, "days": b.Days,
		"taken": b.Taken, "pending": b.Pending, "remaining": b.Days - b.Taken - b.Pending,
	}
}

func report(c *Req) any {
	c.needHR()
	year := c.year()
	var buf bytes.Buffer
	w := csv.NewWriter(&buf)
	check(w.Write([]string{"name", "email", "days", "taken", "pending", "remaining"}))
	for _, b := range list(c, balanceRow, balanceSQL+"ORDER BY e.name, e.id", year, year) {
		check(w.Write([]string{
			safeCell(b.Name), safeCell(b.Email),
			strconv.Itoa(b.Days), strconv.Itoa(b.Taken), strconv.Itoa(b.Pending),
			strconv.Itoa(b.Days - b.Taken - b.Pending),
		}))
	}
	w.Flush()
	check(w.Error())
	return rawCSV(buf.Bytes())
}

func main() {
	if len(os.Args) != 3 {
		log.Fatal("usage: service PORT DATADIR")
	}
	adminKey = os.Getenv("ADMIN_KEY")
	check(os.MkdirAll(os.Args[2], 0o755))
	db = must(sql.Open("sqlite", "file:"+filepath.Join(os.Args[2], "data.db")+
		"?_txlock=immediate&_pragma=busy_timeout(20000)"+
		"&_pragma=journal_mode(WAL)&_pragma=synchronous(NORMAL)&_pragma=foreign_keys(1)"))
	db.SetMaxIdleConns(16)
	for _, stmt := range schemaStmts {
		_, err := db.Exec(stmt)
		check(err)
	}

	handle("/", 404, func(c *Req) any { panic(Error{404, "not found"}) })
	handle("GET /health", 200, func(c *Req) any { return "ok" })
	handle("POST /employees", 201, createEmployee)
	handle("GET /employees", 200, listEmployees)
	handle("PATCH /employees/{id}", 200, patchEmployee)
	handle("POST /employees/{id}/key", 200, resetKey)
	handle("PUT /holidays/{date}", 200, putHoliday)
	handle("POST /requests", 201, createRequest)
	handle("GET /requests", 200, myRequests)
	handle("GET /team/requests", 200, teamRequests)
	handle("POST /requests/{id}/decision", 200, decide)
	handle("POST /requests/{id}/cancel", 200, cancelRequest)
	handle("GET /me", 200, me)
	handle("GET /report.csv", 200, report)

	srv := &http.Server{Addr: "127.0.0.1:" + os.Args[1], ReadTimeout: time.Minute}
	log.Fatal(srv.ListenAndServe())
}
```