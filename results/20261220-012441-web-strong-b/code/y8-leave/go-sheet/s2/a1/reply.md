```go
package main

import (
	"bytes"
	"crypto/rand"
	"crypto/sha256"
	"crypto/subtle"
	"database/sql"
	"encoding/csv"
	"encoding/hex"
	"encoding/json"
	"io"
	"log"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"runtime/debug"
	"strconv"
	"strings"
	"time"
	"unicode/utf8"

	_ "modernc.org/sqlite"
)

var schema = []string{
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
		employee_id INTEGER NOT NULL REFERENCES employees (id),
		type TEXT NOT NULL,
		from_date TEXT NOT NULL,
		to_date TEXT NOT NULL,
		year INTEGER NOT NULL,
		days INTEGER NOT NULL,
		comment TEXT NOT NULL,
		status TEXT NOT NULL,
		decided_by TEXT)`,
	`CREATE INDEX IF NOT EXISTS requests_employee ON requests (employee_id, status)`,
}

var (
	db       *sql.DB
	adminKey string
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

// field records whether a JSON member was present, and nil means null.
type field[T any] struct {
	Set bool
	Val *T
}

func (f *field[T]) UnmarshalJSON(b []byte) error {
	f.Set = true
	f.Val = nil
	if string(b) == "null" {
		return nil
	}
	var v T
	if err := json.Unmarshal(b, &v); err != nil {
		return err
	}
	f.Val = &v
	return nil
}

func length(s string, lo, hi int) bool {
	n := utf8.RuneCountInString(s)
	return lo <= n && n <= hi
}

func oneOf(s string, options ...string) bool {
	for _, o := range options {
		if s == o {
			return true
		}
	}
	return false
}

func sha(s string) string {
	h := sha256.Sum256([]byte(s))
	return hex.EncodeToString(h[:])
}

var dateRe = regexp.MustCompile(`^\d{4}-\d{2}-\d{2}$`)

func parseDate(s string) (time.Time, bool) {
	if !dateRe.MatchString(s) {
		return time.Time{}, false
	}
	t, err := time.Parse("2006-01-02", s)
	return t, err == nil
}

func fmtDate(t time.Time) string {
	return t.Format("2006-01-02")
}

func send(w http.ResponseWriter, status int, v any) {
	b, err := json.Marshal(v)
	if err != nil {
		status = 500
		b = []byte(`{"error":"internal error"}`)
	}
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	w.Write(b)
}

type rawOut struct {
	contentType string
	body        []byte
}

// --- request context and wrapper

type Req struct {
	*http.Request
	tx    *sql.Tx
	raw   []byte
	EmpID int64 // authenticated employee, 0 if none
	HR    bool  // authenticated with the admin key
}

const (
	modeAnyone = iota
	modeEmployee
	modeHR
	modeEmployeeOrHR
)

// handle runs f inside one transaction. Handlers stop by panicking with Error.
func handle(pattern string, status, mode int, f func(c *Req) any) {
	http.HandleFunc(pattern, func(w http.ResponseWriter, r *http.Request) {
		defer func() {
			switch e := recover().(type) {
			case nil:
			case Error:
				send(w, e.Status, e)
			default:
				log.Println(pattern, e, string(debug.Stack()))
				send(w, 500, Error{Message: "internal error"})
			}
		}()
		body, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 1<<20))
		if err != nil {
			io.CopyN(io.Discard, r.Body, 32<<20)
			panic(Error{413, "body over 1 MB"})
		}
		c := &Req{Request: r, raw: body}
		c.tx = must(db.BeginTx(r.Context(), nil))
		defer c.tx.Rollback()

		switch mode {
		case modeEmployee:
			c.EmpID = c.authEmployee()
			require(c.EmpID != 0, 401, "invalid or missing API key")
		case modeHR:
			require(c.isHR(), 403, "HR only")
		case modeEmployeeOrHR:
			if c.isHR() {
				c.HR = true
			} else {
				c.EmpID = c.authEmployee()
				require(c.EmpID != 0, 401, "invalid or missing API key")
			}
		}

		out := f(c)
		check(c.tx.Commit())
		if raw, ok := out.(rawOut); ok {
			w.Header().Set("Content-Type", raw.contentType)
			w.WriteHeader(status)
			w.Write(raw.body)
			return
		}
		send(w, status, out)
	})
}

func (c *Req) isHR() bool {
	return adminKey != "" && subtle.ConstantTimeCompare([]byte(c.Header.Get("X-Admin-Key")), []byte(adminKey)) == 1
}

func (c *Req) authEmployee() int64 {
	key := c.Header.Get("X-Api-Key")
	if key == "" {
		return 0
	}
	var id int64
	err := c.tx.QueryRow("SELECT id FROM employees WHERE key_hash = ?", sha(key)).Scan(&id)
	if err == sql.ErrNoRows {
		return 0
	}
	check(err)
	return id
}

func (c *Req) read(v any) {
	require(json.Unmarshal(c.raw, v) == nil, 400, "invalid JSON or wrong type")
}

func (c *Req) id(name string) int64 {
	n, err := strconv.ParseInt(c.PathValue(name), 10, 64)
	require(err == nil, 400, "invalid id")
	return n
}

func (c *Req) year() int {
	y, err := strconv.Atoi(c.URL.Query().Get("year"))
	require(err == nil && y >= 1 && y <= 9999, 400, "year is required, like 2031")
	return y
}

func (c *Req) exec(q string, args ...any) sql.Result {
	return must(c.tx.Exec(q, args...))
}

func (c *Req) count(q string, args ...any) int {
	var n int
	check(c.tx.QueryRow(q, args...).Scan(&n))
	return n
}

func (c *Req) exists(id int64) bool {
	return c.count("SELECT count(*) FROM employees WHERE id = ?", id) > 0
}

// --- employees

type Emp struct {
	ID        int64  `json:"id"`
	Name      string `json:"name"`
	Email     string `json:"email"`
	ManagerID *int64 `json:"manager_id"`
	Days      int    `json:"days"`
}

type created struct {
	Emp
	APIKey string `json:"api_key"`
}

func (c *Req) emp(id int64) Emp {
	var e Emp
	err := c.tx.QueryRow("SELECT id, name, email, manager_id, days FROM employees WHERE id = ?", id).
		Scan(&e.ID, &e.Name, &e.Email, &e.ManagerID, &e.Days)
	if err == sql.ErrNoRows {
		panic(Error{404, "employee not found"})
	}
	check(err)
	return e
}

func (c *Req) allEmployees() []Emp {
	rows, err := c.tx.Query("SELECT id, name, email, manager_id, days FROM employees ORDER BY name, id")
	check(err)
	defer rows.Close()
	out := []Emp{}
	for rows.Next() {
		var e Emp
		check(rows.Scan(&e.ID, &e.Name, &e.Email, &e.ManagerID, &e.Days))
		out = append(out, e)
	}
	check(rows.Err())
	return out
}

// reportsTo reports whether target is start or one of start's managers up the chain.
func (c *Req) reportsTo(start, target int64) bool {
	seen := map[int64]bool{}
	for cur := start; cur != 0 && !seen[cur]; {
		if cur == target {
			return true
		}
		seen[cur] = true
		var next sql.NullInt64
		check(c.tx.QueryRow("SELECT manager_id FROM employees WHERE id = ?", cur).Scan(&next))
		cur = next.Int64
	}
	return false
}

func createEmployee(c *Req) any {
	var in struct {
		Name      *string      `json:"name"`
		Email     *string      `json:"email"`
		ManagerID field[int64] `json:"manager_id"`
		Days      *int         `json:"days"`
	}
	c.read(&in)
	require(in.Name != nil && length(*in.Name, 1, 80), 400, "name: 1 to 80 characters")
	require(in.Email != nil && length(*in.Email, 3, 100) && strings.Contains(*in.Email, "@"), 400,
		"email: 3 to 100 characters with an @")
	require(in.Days != nil && *in.Days >= 0 && *in.Days <= 60, 400, "days: integer 0 to 60")
	require(in.ManagerID.Val == nil || c.exists(*in.ManagerID.Val), 400, "unknown manager")
	require(c.count("SELECT count(*) FROM employees WHERE email = ?", *in.Email) == 0, 409, "email is already used")

	key := rand.Text()
	res := c.exec("INSERT INTO employees (name, email, manager_id, days, key_hash) VALUES (?, ?, ?, ?, ?)",
		*in.Name, *in.Email, in.ManagerID.Val, *in.Days, sha(key))
	id := must(res.LastInsertId())
	return created{Emp: c.emp(id), APIKey: key}
}

func listEmployees(c *Req) any {
	q := strings.ToLower(c.URL.Query().Get("q"))
	out := []Emp{}
	for _, e := range c.allEmployees() {
		if strings.Contains(strings.ToLower(e.Name), q) {
			out = append(out, e)
		}
	}
	return out
}

func patchEmployee(c *Req) any {
	e := c.emp(c.id("id"))
	var in struct {
		ManagerID field[int64] `json:"manager_id"`
		Days      field[int]   `json:"days"`
	}
	c.read(&in)
	if in.Days.Set {
		require(in.Days.Val != nil && *in.Days.Val >= 0 && *in.Days.Val <= 60, 400, "days: integer 0 to 60")
		e.Days = *in.Days.Val
	}
	if in.ManagerID.Set {
		if in.ManagerID.Val == nil {
			e.ManagerID = nil
		} else {
			m := *in.ManagerID.Val
			require(c.exists(m), 400, "unknown manager")
			require(!c.reportsTo(m, e.ID), 409, "manager chain would contain the employee itself")
			e.ManagerID = &m
		}
	}
	c.exec("UPDATE employees SET manager_id = ?, days = ? WHERE id = ?", e.ManagerID, e.Days, e.ID)
	return e
}

func rotateKey(c *Req) any {
	id := c.id("id")
	c.emp(id)
	key := rand.Text()
	c.exec("UPDATE employees SET key_hash = ? WHERE id = ?", sha(key), id)
	return map[string]string{"api_key": key}
}

func putHoliday(c *Req) any {
	date := c.PathValue("date")
	_, ok := parseDate(date)
	require(ok, 400, "date looks like 2031-05-20")
	c.exec("INSERT OR IGNORE INTO holidays (date) VALUES (?)", date)
	return map[string]string{"date": date}
}

// --- requests

type reqRow struct {
	ID         int64
	Employee   string
	EmployeeID int64
	Type       string
	From, To   string
	Days       int
	Comment    string
	Status     string
	DecidedBy  sql.NullString
}

type reqView struct {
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

const selectRequests = `SELECT r.id, e.name, r.employee_id, r.type, r.from_date, r.to_date, r.days, r.comment, r.status, r.decided_by
FROM requests r JOIN employees e ON e.id = r.employee_id `

func (c *Req) requests(where string, args ...any) []reqRow {
	rows, err := c.tx.Query(selectRequests+where, args...)
	check(err)
	defer rows.Close()
	out := []reqRow{}
	for rows.Next() {
		var r reqRow
		check(rows.Scan(&r.ID, &r.Employee, &r.EmployeeID, &r.Type, &r.From, &r.To, &r.Days,
			&r.Comment, &r.Status, &r.DecidedBy))
		out = append(out, r)
	}
	check(rows.Err())
	return out
}

func (c *Req) request(id int64) reqRow {
	rows := c.requests("WHERE r.id = ?", id)
	require(len(rows) > 0, 404, "request not found")
	return rows[0]
}

// view masks the comment of sick requests for everybody but the requester.
func view(r reqRow, viewer int64) reqView {
	v := reqView{ID: r.ID, Employee: r.Employee, Type: r.Type, From: r.From, To: r.To,
		Days: r.Days, Status: r.Status}
	if !(r.Type == "sick" && viewer != r.EmployeeID) {
		comment := r.Comment
		v.Comment = &comment
	}
	if r.DecidedBy.Valid {
		s := r.DecidedBy.String
		v.DecidedBy = &s
	}
	return v
}

func views(rows []reqRow, viewer int64) []reqView {
	out := []reqView{}
	for _, r := range rows {
		out = append(out, view(r, viewer))
	}
	return out
}

// workdays counts Monday to Friday without the known holidays, both ends included.
func (c *Req) workdays(from, to time.Time) int {
	holidays := map[string]bool{}
	rows, err := c.tx.Query("SELECT date FROM holidays WHERE date BETWEEN ? AND ?", fmtDate(from), fmtDate(to))
	check(err)
	for rows.Next() {
		var d string
		check(rows.Scan(&d))
		holidays[d] = true
	}
	check(rows.Err())
	rows.Close()

	n := 0
	for d := from; !d.After(to); d = d.AddDate(0, 0, 1) {
		wd := d.Weekday()
		if wd == time.Saturday || wd == time.Sunday || holidays[fmtDate(d)] {
			continue
		}
		n++
	}
	return n
}

func createRequest(c *Req) any {
	var in struct {
		Type    *string `json:"type"`
		From    *string `json:"from"`
		To      *string `json:"to"`
		Comment *string `json:"comment"`
	}
	c.read(&in)
	require(in.Type != nil && oneOf(*in.Type, "vacation", "unpaid", "sick"), 400, "type: vacation, unpaid or sick")
	require(in.From != nil && in.To != nil, 400, "from and to are required")
	from, ok1 := parseDate(*in.From)
	to, ok2 := parseDate(*in.To)
	require(ok1 && ok2, 400, "dates look like 2031-05-20")
	comment := ""
	if in.Comment != nil {
		comment = *in.Comment
	}
	require(length(comment, 0, 500), 400, "comment: up to 500 characters")
	require(!from.After(to), 400, "from must not be after to")
	require(from.Year() == to.Year(), 400, "from and to must be in the same year")
	days := c.workdays(from, to)
	require(days >= 1, 400, "the period contains no working day")

	typ := *in.Type
	status := "pending"
	if typ == "sick" {
		status = "approved"
	}
	require(c.count(`SELECT count(*) FROM requests WHERE employee_id = ? AND status IN ('pending', 'approved')
		AND from_date <= ? AND to_date >= ?`, c.EmpID, fmtDate(to), fmtDate(from)) == 0,
		409, "overlaps another pending or approved request")
	if typ == "vacation" {
		emp := c.emp(c.EmpID)
		used := c.count(`SELECT COALESCE(SUM(days), 0) FROM requests WHERE employee_id = ? AND type = 'vacation'
			AND status IN ('pending', 'approved') AND year = ?`, c.EmpID, from.Year())
		require(used+days <= emp.Days, 409, "not enough vacation days left this year")
	}
	res := c.exec(`INSERT INTO requests (employee_id, type, from_date, to_date, year, days, comment, status)
		VALUES (?, ?, ?, ?, ?, ?, ?, ?)`, c.EmpID, typ, fmtDate(from), fmtDate(to), from.Year(), days, comment, status)
	id := must(res.LastInsertId())
	return view(c.request(id), c.EmpID)
}

func (c *Req) filters() (status, typ string) {
	q := c.URL.Query()
	status, typ = q.Get("status"), q.Get("type")
	require(status == "" || oneOf(status, "pending", "approved", "rejected", "cancelled"), 400, "invalid status")
	require(typ == "" || oneOf(typ, "vacation", "unpaid", "sick"), 400, "invalid type")
	return status, typ
}

func listOwn(c *Req) any {
	status, typ := c.filters()
	rows := c.requests(`WHERE r.employee_id = ? AND (? = '' OR r.status = ?) AND (? = '' OR r.type = ?)
		ORDER BY r.from_date, r.id`, c.EmpID, status, status, typ, typ)
	return views(rows, c.EmpID)
}

func listTeam(c *Req) any {
	status, typ := c.filters()
	rows := c.requests(`WHERE e.manager_id = ? AND (? = '' OR r.status = ?) AND (? = '' OR r.type = ?)
		ORDER BY r.from_date, r.id`, c.EmpID, status, status, typ, typ)
	return views(rows, c.EmpID)
}

func decide(c *Req) any {
	r := c.request(c.id("id"))
	decider := "HR"
	if !c.HR {
		requester := c.emp(r.EmployeeID)
		require(requester.ManagerID != nil && *requester.ManagerID == c.EmpID, 403,
			"only the manager or HR can decide")
		decider = c.emp(c.EmpID).Name
	}
	var in struct {
		Approve *bool `json:"approve"`
	}
	c.read(&in)
	require(in.Approve != nil, 400, "approve: true or false")
	require(r.Status == "pending", 409, "request is not pending")
	status := "rejected"
	if *in.Approve {
		status = "approved"
	}
	c.exec("UPDATE requests SET status = ?, decided_by = ? WHERE id = ?", status, decider, r.ID)
	return view(c.request(r.ID), c.EmpID)
}

func cancel(c *Req) any {
	r := c.request(c.id("id"))
	require(r.EmployeeID == c.EmpID, 403, "not your request")
	require(r.Status == "pending" || r.Status == "approved", 409, "request cannot be cancelled")
	c.exec("UPDATE requests SET status = 'cancelled' WHERE id = ?", r.ID)
	return view(c.request(r.ID), c.EmpID)
}

// --- overview

func (c *Req) balance(emp int64, year int) (taken, pending int) {
	err := c.tx.QueryRow(`SELECT COALESCE(SUM(CASE WHEN status = 'approved' THEN days END), 0),
		COALESCE(SUM(CASE WHEN status = 'pending' THEN days END), 0)
		FROM requests WHERE employee_id = ? AND type = 'vacation' AND year = ?
		AND status IN ('pending', 'approved')`, emp, year).Scan(&taken, &pending)
	check(err)
	return taken, pending
}

type meView struct {
	Emp
	Taken     int `json:"taken"`
	Pending   int `json:"pending"`
	Remaining int `json:"remaining"`
}

func me(c *Req) any {
	year := c.year()
	e := c.emp(c.EmpID)
	taken, pending := c.balance(e.ID, year)
	return meView{Emp: e, Taken: taken, Pending: pending, Remaining: e.Days - taken - pending}
}

func report(c *Req) any {
	year := c.year()
	var buf bytes.Buffer
	w := csv.NewWriter(&buf)
	check(w.Write([]string{"name", "email", "days", "taken", "pending", "remaining"}))
	for _, e := range c.allEmployees() {
		taken, pending := c.balance(e.ID, year)
		check(w.Write([]string{e.Name, e.Email, strconv.Itoa(e.Days), strconv.Itoa(taken),
			strconv.Itoa(pending), strconv.Itoa(e.Days - taken - pending)}))
	}
	w.Flush()
	check(w.Error())
	return rawOut{contentType: "text/csv; charset=utf-8", body: buf.Bytes()}
}

// --- main

func main() {
	adminKey = os.Getenv("ADMIN_KEY")
	port, dir := os.Args[1], os.Args[2]
	check(os.MkdirAll(dir, 0o755))

	db = must(sql.Open("sqlite", "file:"+filepath.Join(dir, "data.db")+
		"?_txlock=immediate&_pragma=busy_timeout(20000)&_pragma=journal_mode(WAL)"+
		"&_pragma=synchronous(NORMAL)&_pragma=foreign_keys(1)"))
	for _, s := range schema {
		_, err := db.Exec(s)
		check(err)
	}

	http.HandleFunc("/", func(w http.ResponseWriter, r *http.Request) {
		send(w, 404, Error{Message: "not found"})
	})
	handle("GET /health", 200, modeAnyone, func(c *Req) any { return map[string]string{"status": "ok"} })

	handle("POST /employees", 201, modeHR, createEmployee)
	handle("GET /employees", 200, modeHR, listEmployees)
	handle("PATCH /employees/{id}", 200, modeHR, patchEmployee)
	handle("POST /employees/{id}/key", 200, modeHR, rotateKey)
	handle("PUT /holidays/{date}", 200, modeHR, putHoliday)

	handle("POST /requests", 201, modeEmployee, createRequest)
	handle("GET /requests", 200, modeEmployee, listOwn)
	handle("GET /team/requests", 200, modeEmployee, listTeam)
	handle("POST /requests/{id}/decision", 200, modeEmployeeOrHR, decide)
	handle("POST /requests/{id}/cancel", 200, modeEmployee, cancel)

	handle("GET /me", 200, modeEmployee, me)
	handle("GET /report.csv", 200, modeHR, report)

	log.Fatal((&http.Server{Addr: "127.0.0.1:" + port, ReadTimeout: time.Minute}).ListenAndServe())
}
```