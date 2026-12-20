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
	"runtime/debug"
	"slices"
	"strconv"
	"strings"
	"time"
	"unicode/utf8"

	_ "modernc.org/sqlite"
)

const schema = `
CREATE TABLE IF NOT EXISTS employees (
	id INTEGER PRIMARY KEY,
	name TEXT NOT NULL,
	email TEXT NOT NULL UNIQUE,
	manager_id INTEGER REFERENCES employees (id),
	days INTEGER NOT NULL,
	key_hash TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS holidays (date TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS requests (
	id INTEGER PRIMARY KEY,
	employee_id INTEGER NOT NULL REFERENCES employees (id) ON DELETE CASCADE,
	type TEXT NOT NULL,
	from_date TEXT NOT NULL,
	to_date TEXT NOT NULL,
	days INTEGER NOT NULL,
	comment TEXT NOT NULL,
	status TEXT NOT NULL,
	decided_by TEXT);
CREATE INDEX IF NOT EXISTS requests_by_employee ON requests (employee_id, status);`

const layout = "2006-01-02"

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

func length(s string, lo, hi int) bool {
	n := utf8.RuneCountInString(s)
	return lo <= n && n <= hi
}

func sha(s string) string {
	return fmt.Sprintf("%x", sha256.Sum256([]byte(s)))
}

func parseDate(s string) (time.Time, bool) {
	t, err := time.Parse(layout, s)
	return t, err == nil && t.Format(layout) == s
}

func yearBounds(year int) (string, string) {
	return fmt.Sprintf("%04d-01-01", year), fmt.Sprintf("%04d-12-31", year)
}

type access int

const (
	public access = iota
	employeeOnly
	hrOnly
	either
)

type Req struct {
	*http.Request
	*sql.Tx
	User int64 // employee id; 0 when HR
	HR   bool
	Body []byte
}

type Raw struct {
	Type string
	Body []byte
}

var (
	db       *sql.DB
	adminKey string
)

// handle runs f in one transaction. Non-GET requests use BEGIN IMMEDIATE (see _txlock),
// so check-then-write is safe. Handlers stop by panicking; handle recovers and answers.
func handle(pattern string, status int, auth access, f func(c *Req) any) {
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
		switch auth {
		case employeeOnly:
			c.User = c.authEmployee()
		case hrOnly:
			require(c.isHR(), 403, "HR key required")
		case either:
			if c.isHR() {
				c.HR = true
			} else {
				c.User = c.authEmployee()
			}
		}
		out := f(c)
		check(c.Commit())
		if raw, ok := out.(Raw); ok {
			w.Header().Set("Content-Type", raw.Type)
			w.WriteHeader(status)
			w.Write(raw.Body)
			return
		}
		send(status, out)
	})
}

func (c *Req) isHR() bool {
	key := c.Header.Get("X-Admin-Key")
	return adminKey != "" && subtle.ConstantTimeCompare([]byte(key), []byte(adminKey)) == 1
}

func (c *Req) authEmployee() int64 {
	key := c.Header.Get("X-Api-Key")
	require(key != "", 401, "API key required")
	var id int64
	err := c.QueryRow("SELECT id FROM employees WHERE key_hash = ?", sha(key)).Scan(&id)
	require(err != sql.ErrNoRows, 401, "invalid API key")
	check(err)
	return id
}

// read decodes the body; missing fields keep their value.
func (c *Req) read(v any) {
	err := json.Unmarshal(c.Body, v, json.MatchCaseInsensitiveNames(true))
	require(err == nil, 400, "invalid JSON or wrong type")
}

// keys returns the lower-cased names of the fields present in the body, null included.
func (c *Req) keys() map[string]bool {
	var m map[string]any
	c.read(&m)
	set := map[string]bool{}
	for k := range m {
		set[strings.ToLower(k)] = true
	}
	return set
}

func (c *Req) id(name string) int64 {
	n, err := strconv.ParseInt(c.PathValue(name), 10, 64)
	require(err == nil, 400, "invalid id")
	return n
}

func (c *Req) exec(query string, args ...any) {
	_, err := c.Exec(query, args...)
	check(err)
}

// --- employees

type Employee struct {
	ID        int64  `json:"id"`
	Name      string `json:"name"`
	Email     string `json:"email"`
	ManagerID *int64 `json:"manager_id"`
	Days      int64  `json:"days"`
}

const selectEmployees = `SELECT id, name, email, manager_id, days FROM employees `

func (c *Req) employees(query string, args ...any) []Employee {
	rows := must(c.Query(query, args...))
	defer rows.Close()
	out := []Employee{}
	for rows.Next() {
		var e Employee
		check(rows.Scan(&e.ID, &e.Name, &e.Email, &e.ManagerID, &e.Days))
		out = append(out, e)
	}
	check(rows.Err())
	return out
}

func (c *Req) employee(id int64) Employee {
	rows := c.employees(selectEmployees+"WHERE id = ?", id)
	require(len(rows) > 0, 404, "employee not found")
	return rows[0]
}

// cyclic reports whether making manager the manager of employee closes a loop.
func (c *Req) cyclic(employee, manager int64) bool {
	for cur := manager; ; {
		if cur == employee {
			return true
		}
		var next sql.NullInt64
		check(c.QueryRow("SELECT manager_id FROM employees WHERE id = ?", cur).Scan(&next))
		if !next.Valid {
			return false
		}
		cur = next.Int64
	}
}

func createEmployee(c *Req) any {
	var in struct {
		Name      *string `json:"name"`
		Email     *string `json:"email"`
		ManagerID *int64  `json:"manager_id"`
		Days      *int64  `json:"days"`
	}
	c.read(&in)
	require(in.Name != nil && in.Email != nil && in.Days != nil, 400, "name, email and days are required")
	require(length(*in.Name, 1, 80), 400, "name: 1 to 80 characters")
	require(length(*in.Email, 3, 100) && strings.Contains(*in.Email, "@"), 400, "email: 3 to 100 characters with an @")
	require(*in.Days >= 0 && *in.Days <= 60, 400, "days: 0 to 60")
	if in.ManagerID != nil {
		require(len(c.employees(selectEmployees+"WHERE id = ?", *in.ManagerID)) == 1, 400, "unknown manager")
	}
	key := rand.Text()
	var id int64
	err := c.QueryRow(`INSERT INTO employees (name, email, manager_id, days, key_hash) VALUES (?, ?, ?, ?, ?)
		ON CONFLICT DO NOTHING RETURNING id`, *in.Name, *in.Email, in.ManagerID, *in.Days, sha(key)).Scan(&id)
	require(err != sql.ErrNoRows, 409, "email is already used")
	check(err)
	e := c.employee(id)
	return map[string]any{
		"id":         e.ID,
		"name":       e.Name,
		"email":      e.Email,
		"manager_id": e.ManagerID,
		"days":       e.Days,
		"api_key":    key,
	}
}

func listEmployees(c *Req) any {
	q := strings.ToLower(c.URL.Query().Get("q"))
	out := []Employee{}
	for _, e := range c.employees(selectEmployees + "ORDER BY name, id") {
		if strings.Contains(strings.ToLower(e.Name), q) {
			out = append(out, e)
		}
	}
	return out
}

func patchEmployee(c *Req) any {
	id := c.id("id")
	e := c.employee(id)
	var in struct {
		ManagerID *int64 `json:"manager_id"`
		Days      *int64 `json:"days"`
	}
	c.read(&in)
	keys := c.keys()
	require(keys["manager_id"] || keys["days"], 400, "manager_id or days is required")
	if keys["days"] {
		require(in.Days != nil && *in.Days >= 0 && *in.Days <= 60, 400, "days: 0 to 60")
		e.Days = *in.Days
	}
	if keys["manager_id"] {
		if in.ManagerID != nil {
			require(len(c.employees(selectEmployees+"WHERE id = ?", *in.ManagerID)) == 1, 400, "unknown manager")
			require(!c.cyclic(id, *in.ManagerID), 409, "nobody may be their own manager")
		}
		e.ManagerID = in.ManagerID
	}
	c.exec("UPDATE employees SET manager_id = ?, days = ? WHERE id = ?", e.ManagerID, e.Days, id)
	return e
}

func resetKey(c *Req) any {
	id := c.id("id")
	c.employee(id)
	key := rand.Text()
	c.exec("UPDATE employees SET key_hash = ? WHERE id = ?", sha(key), id)
	return map[string]string{"api_key": key}
}

// --- holidays

func putHoliday(c *Req) any {
	date := c.PathValue("date")
	_, ok := parseDate(date)
	require(ok, 400, "date looks like 2031-05-20")
	c.exec("INSERT INTO holidays (date) VALUES (?) ON CONFLICT DO NOTHING", date)
	return map[string]string{"date": date}
}

// workdays counts the days from-to (both included) without weekends and known holidays.
func (c *Req) workdays(from, to time.Time) int64 {
	rows := must(c.Query("SELECT date FROM holidays WHERE date >= ? AND date <= ?",
		from.Format(layout), to.Format(layout)))
	defer rows.Close()
	holidays := map[string]bool{}
	for rows.Next() {
		var d string
		check(rows.Scan(&d))
		holidays[d] = true
	}
	check(rows.Err())
	var n int64
	for d := from; !d.After(to); d = d.AddDate(0, 0, 1) {
		if d.Weekday() == time.Saturday || d.Weekday() == time.Sunday || holidays[d.Format(layout)] {
			continue
		}
		n++
	}
	return n
}

// --- leave requests

type Leave struct {
	ID        int64   `json:"id"`
	Employee  string  `json:"employee"`
	Type      string  `json:"type"`
	From      string  `json:"from"`
	To        string  `json:"to"`
	Days      int64   `json:"days"`
	Comment   *string `json:"comment"`
	Status    string  `json:"status"`
	DecidedBy *string `json:"decided_by"`
}

const selectLeaves = `SELECT r.id, e.name, e.manager_id, r.type, r.from_date, r.to_date, r.days, r.comment, r.status, r.decided_by
	FROM requests r JOIN employees e ON e.id = r.employee_id `

// leaves reads requests as seen by c. A manager always sees null as comment of a sick leave.
func (c *Req) leaves(query string, args ...any) []Leave {
	rows := must(c.Query(query, args...))
	defer rows.Close()
	out := []Leave{}
	for rows.Next() {
		var l Leave
		var managerID *int64
		var comment string
		check(rows.Scan(&l.ID, &l.Employee, &managerID, &l.Type, &l.From, &l.To, &l.Days,
			&comment, &l.Status, &l.DecidedBy))
		if l.Type == "sick" && managerID != nil && *managerID == c.User {
			l.Comment = nil
		} else {
			l.Comment = &comment
		}
		out = append(out, l)
	}
	check(rows.Err())
	return out
}

func (c *Req) leave(id int64) Leave {
	rows := c.leaves(selectLeaves+"WHERE r.id = ?", id)
	require(len(rows) > 0, 404, "request not found")
	return rows[0]
}

// vacation returns the approved and pending vacation days of an employee in a year.
func (c *Req) vacation(employee int64, year int) (taken, pending int64) {
	lo, hi := yearBounds(year)
	check(c.QueryRow(`SELECT COALESCE(SUM(CASE WHEN status = 'approved' THEN days END), 0),
			COALESCE(SUM(CASE WHEN status = 'pending' THEN days END), 0)
		FROM requests WHERE employee_id = ? AND type = 'vacation' AND status IN ('pending', 'approved')
			AND from_date >= ? AND from_date <= ?`, employee, lo, hi).Scan(&taken, &pending))
	return taken, pending
}

func createLeave(c *Req) any {
	var in struct {
		Type    *string `json:"type"`
		From    *string `json:"from"`
		To      *string `json:"to"`
		Comment *string `json:"comment"`
	}
	c.read(&in)
	require(in.Type != nil && in.From != nil && in.To != nil, 400, "type, from and to are required")
	require(slices.Contains([]string{"vacation", "unpaid", "sick"}, *in.Type), 400, "type: vacation, unpaid or sick")
	comment := ""
	if in.Comment != nil {
		comment = *in.Comment
	}
	require(length(comment, 0, 500), 400, "comment: up to 500 characters")
	from, fromOK := parseDate(*in.From)
	to, toOK := parseDate(*in.To)
	require(fromOK && toOK, 400, "dates look like 2031-05-20")
	require(!from.After(to), 400, "from must not be after to")
	require(from.Year() == to.Year(), 400, "from and to must be in the same year")
	days := c.workdays(from, to)
	require(days >= 1, 400, "the period has no working day")

	var overlapping int64
	check(c.QueryRow(`SELECT count(*) FROM requests WHERE employee_id = ?
		AND status IN ('pending', 'approved') AND from_date <= ? AND to_date >= ?`,
		c.User, *in.To, *in.From).Scan(&overlapping))
	require(overlapping == 0, 409, "overlaps with another request")

	status := "pending"
	switch *in.Type {
	case "vacation":
		taken, pending := c.vacation(c.User, from.Year())
		require(taken+pending+days <= c.employee(c.User).Days, 409, "not enough vacation days")
	case "sick":
		status = "approved"
	}
	var id int64
	check(c.QueryRow(`INSERT INTO requests (employee_id, type, from_date, to_date, days, comment, status)
		VALUES (?, ?, ?, ?, ?, ?, ?) RETURNING id`,
		c.User, *in.Type, *in.From, *in.To, days, comment, status).Scan(&id))
	return c.leave(id)
}

func filters(c *Req) (status, typ string) {
	q := c.URL.Query()
	status, typ = q.Get("status"), q.Get("type")
	require(status == "" || slices.Contains([]string{"pending", "approved", "rejected", "cancelled"}, status),
		400, "status: pending, approved, rejected or cancelled")
	require(typ == "" || slices.Contains([]string{"vacation", "unpaid", "sick"}, typ),
		400, "type: vacation, unpaid or sick")
	return status, typ
}

func listOwnLeaves(c *Req) any {
	status, typ := filters(c)
	return c.leaves(selectLeaves+`WHERE r.employee_id = ? AND (? = '' OR r.status = ?) AND (? = '' OR r.type = ?)
		ORDER BY r.from_date, r.id`, c.User, status, status, typ, typ)
}

func listTeamLeaves(c *Req) any {
	status, typ := filters(c)
	return c.leaves(selectLeaves+`WHERE e.manager_id = ? AND (? = '' OR r.status = ?) AND (? = '' OR r.type = ?)
		ORDER BY r.from_date, r.id`, c.User, status, status, typ, typ)
}

func decideLeave(c *Req) any {
	id := c.id("id")
	var managerID *int64
	var status string
	err := c.QueryRow(`SELECT e.manager_id, r.status FROM requests r
		JOIN employees e ON e.id = r.employee_id WHERE r.id = ?`, id).Scan(&managerID, &status)
	require(err != sql.ErrNoRows, 404, "request not found")
	check(err)
	decidedBy := "HR"
	if !c.HR {
		require(managerID != nil && *managerID == c.User, 403, "only the manager or HR decides")
		decidedBy = c.employee(c.User).Name
	}
	var in struct {
		Approve *bool `json:"approve"`
	}
	c.read(&in)
	require(in.Approve != nil, 400, "approve is required")
	require(status == "pending", 409, "request is not pending")
	next := "rejected"
	if *in.Approve {
		next = "approved"
	}
	c.exec("UPDATE requests SET status = ?, decided_by = ? WHERE id = ?", next, decidedBy, id)
	return c.leave(id)
}

func cancelLeave(c *Req) any {
	id := c.id("id")
	var owner int64
	var status string
	err := c.QueryRow("SELECT employee_id, status FROM requests WHERE id = ?", id).Scan(&owner, &status)
	require(err != sql.ErrNoRows, 404, "request not found")
	check(err)
	require(owner == c.User, 403, "not your request")
	require(status == "pending" || status == "approved", 409, "only pending or approved requests can be cancelled")
	c.exec("UPDATE requests SET status = 'cancelled' WHERE id = ?", id)
	return c.leave(id)
}

// --- overview

type Overview struct {
	ID        int64  `json:"id"`
	Name      string `json:"name"`
	Email     string `json:"email"`
	ManagerID *int64 `json:"manager_id"`
	Days      int64  `json:"days"`
	Taken     int64  `json:"taken"`
	Pending   int64  `json:"pending"`
	Remaining int64  `json:"remaining"`
}

func (c *Req) year() int {
	y, err := strconv.Atoi(c.URL.Query().Get("year"))
	require(err == nil && y >= 1 && y <= 9999, 400, "year is required")
	return y
}

func me(c *Req) any {
	year := c.year()
	e := c.employee(c.User)
	taken, pending := c.vacation(c.User, year)
	return Overview{
		ID: e.ID, Name: e.Name, Email: e.Email, ManagerID: e.ManagerID, Days: e.Days,
		Taken: taken, Pending: pending, Remaining: e.Days - taken - pending,
	}
}

func report(c *Req) any {
	year := c.year()
	lo, hi := yearBounds(year)
	rows := must(c.Query(`SELECT e.name, e.email, e.days,
		(SELECT COALESCE(SUM(r.days), 0) FROM requests r WHERE r.employee_id = e.id AND r.type = 'vacation'
			AND r.status = 'approved' AND r.from_date >= ? AND r.from_date <= ?),
		(SELECT COALESCE(SUM(r.days), 0) FROM requests r WHERE r.employee_id = e.id AND r.type = 'vacation'
			AND r.status = 'pending' AND r.from_date >= ? AND r.from_date <= ?)
		FROM employees e ORDER BY e.name, e.id`, lo, hi, lo, hi))
	defer rows.Close()
	var buf bytes.Buffer
	w := csv.NewWriter(&buf)
	w.Write([]string{"name", "email", "days", "taken", "pending", "remaining"})
	for rows.Next() {
		var name, email string
		var days, taken, pending int64
		check(rows.Scan(&name, &email, &days, &taken, &pending))
		w.Write([]string{
			name, email,
			strconv.FormatInt(days, 10),
			strconv.FormatInt(taken, 10),
			strconv.FormatInt(pending, 10),
			strconv.FormatInt(days-taken-pending, 10),
		})
	}
	check(rows.Err())
	w.Flush()
	check(w.Error())
	return Raw{Type: "text/csv; charset=utf-8", Body: buf.Bytes()}
}

// --- main

func main() {
	adminKey = os.Getenv("ADMIN_KEY")
	check(os.MkdirAll(os.Args[2], 0o755))
	db = must(sql.Open("sqlite", "file:"+os.Args[2]+"/data.db?_txlock=immediate&_pragma=busy_timeout(20000)"+
		"&_pragma=journal_mode(WAL)&_pragma=synchronous(NORMAL)&_pragma=foreign_keys(1)"))
	db.SetMaxIdleConns(64)
	must(db.Exec(schema))

	handle("/", 404, public, func(c *Req) any { panic(Error{404, "not found"}) })
	handle("GET /health", 200, public, func(c *Req) any { return "ok" })
	handle("POST /employees", 201, hrOnly, createEmployee)
	handle("GET /employees", 200, hrOnly, listEmployees)
	handle("PATCH /employees/{id}", 200, hrOnly, patchEmployee)
	handle("POST /employees/{id}/key", 200, hrOnly, resetKey)
	handle("PUT /holidays/{date}", 200, hrOnly, putHoliday)
	handle("POST /requests", 201, employeeOnly, createLeave)
	handle("GET /requests", 200, employeeOnly, listOwnLeaves)
	handle("GET /team/requests", 200, employeeOnly, listTeamLeaves)
	handle("POST /requests/{id}/decision", 200, either, decideLeave)
	handle("POST /requests/{id}/cancel", 200, employeeOnly, cancelLeave)
	handle("GET /me", 200, employeeOnly, me)
	handle("GET /report.csv", 200, hrOnly, report)

	log.Fatal((&http.Server{Addr: "127.0.0.1:" + os.Args[1], ReadTimeout: time.Minute}).ListenAndServe())
}
```