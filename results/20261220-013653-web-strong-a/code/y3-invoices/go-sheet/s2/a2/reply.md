The failing case is `days: null`. The spec says `null` gives 400, but my code treated a null `days` the same as a missing one and used the default of 14. The fix is to check whether the `days` key is present with a null value, using a second decode into a generic map, which reliably shows null as `nil`. Missing `days` still uses the default.

```go
package main

import (
	"bytes"
	"cmp"
	"crypto/rand"
	"crypto/sha256"
	"database/sql"
	"database/sql/driver"
	"encoding/csv"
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

	"modernc.org/sqlite"
)

const schema = `
CREATE TABLE IF NOT EXISTS companies (id INTEGER PRIMARY KEY, name TEXT NOT NULL, api_key TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS customers (id INTEGER PRIMARY KEY, company_id INTEGER NOT NULL REFERENCES companies ON DELETE CASCADE,
	name TEXT NOT NULL, email TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS invoices (id INTEGER PRIMARY KEY, company_id INTEGER NOT NULL REFERENCES companies ON DELETE CASCADE,
	customer_id INTEGER NOT NULL REFERENCES customers ON DELETE CASCADE, status TEXT NOT NULL, lines TEXT NOT NULL,
	net INTEGER NOT NULL, tax INTEGER NOT NULL, total INTEGER NOT NULL, paid INTEGER NOT NULL DEFAULT 0,
	number TEXT, date TEXT, due TEXT, page TEXT UNIQUE);`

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
	Company int64
	Body    []byte
}

type Page struct {
	*template.Template
	Data any
}

// File is a raw answer (CSV).
type File struct {
	Type string
	Body []byte
}

var db *sql.DB

// handle runs f in one transaction. Writes are serialized by BEGIN IMMEDIATE (DSN _txlock).
func handle(pattern string, status int, login bool, f func(c *Req) any) {
	http.HandleFunc(pattern, func(w http.ResponseWriter, r *http.Request) {
		send := func(status int, v any) {
			w.Header().Set("Content-Type", "application/json")
			w.WriteHeader(status)
			if status != http.StatusNoContent {
				json.MarshalWrite(w, v)
			}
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
			io.CopyN(io.Discard, r.Body, 32<<20)
			panic(Error{413, "body over 1 MB"})
		}
		c := &Req{Request: r, Body: body}
		if login {
			err := db.QueryRow("SELECT id FROM companies WHERE api_key = ?", sha(r.Header.Get("X-Api-Key"))).Scan(&c.Company)
			require(err == nil, 401, "missing or unknown X-Api-Key")
		}
		c.Tx = must(db.BeginTx(r.Context(), &sql.TxOptions{ReadOnly: r.Method == "GET"}))
		defer c.Rollback()
		out := f(c)
		check(c.Commit())
		switch v := out.(type) {
		case Page:
			w.Header().Set("Content-Security-Policy", "default-src 'none'")
			w.Header().Set("Content-Type", "text/html; charset=utf-8")
			check(v.Execute(w, v.Data))
		case File:
			w.Header().Set("Content-Type", v.Type)
			w.Write(v.Body)
		default:
			send(status, out)
		}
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

func money(cents int64) string {
	return fmt.Sprintf("%d.%02d", cents/100, cents%100)
}

var dateRe = regexp.MustCompile(`^\d{4}-\d{2}-\d{2}$`)
var yearRe = regexp.MustCompile(`^20\d\d$`)

// parseDay accepts YYYY-MM-DD with a year from 2000 to 2099.
func parseDay(s string) (time.Time, bool) {
	if !dateRe.MatchString(s) {
		return time.Time{}, false
	}
	t, err := time.Parse("2006-01-02", s)
	return t, err == nil && t.Year() >= 2000 && t.Year() <= 2099
}

// --- types

type Line struct {
	Text     string `json:"text"`
	Quantity int64  `json:"quantity"`
	Price    int64  `json:"price"`
	TaxRate  int64  `json:"tax_rate"`
}

type Invoice struct {
	ID         int64      `json:"id"`
	Company    int64      `json:"-"`
	CustomerID int64      `json:"customer_id"`
	Status     string     `json:"status"`
	Lines      List[Line] `json:"lines"`
	Net        int64      `json:"net"`
	Tax        int64      `json:"tax"`
	Total      int64      `json:"total"`
	Paid       int64      `json:"paid"`
	Number     *string    `json:"number"`
	Date       *string    `json:"date"`
	Due        *string    `json:"due"`
	Page       *string    `json:"page"`
}

type Customer struct {
	ID      int64  `json:"id"`
	Company int64  `json:"-"`
	Name    string `json:"name"`
	Email   string `json:"email"`
	Open    int64  `json:"open"`
}

type Report struct {
	Invoices  int64            `json:"invoices"`
	Net       int64            `json:"net"`
	Tax       int64            `json:"tax"`
	Total     int64            `json:"total"`
	Paid      int64            `json:"paid"`
	Customers []ReportCustomer `json:"customers"`
}

type ReportCustomer struct {
	CustomerID int64  `json:"customer_id"`
	Name       string `json:"name"`
	Total      int64  `json:"total"`
}

type exportRow struct {
	Number   string
	Date     string
	Customer string
	Net      int64
	Tax      int64
	Total    int64
	Paid     int64
	Status   string
}

type viewRow struct {
	Company  string
	Customer string
	Number   string
	Date     string
	Due      string
	Lines    List[Line]
	Total    int64
}

type pageData struct {
	Company  string
	Customer string
	Number   string
	Date     string
	Due      string
	Lines    []Line
	Total    string
}

// --- companies and customers

const selectCustomers = `SELECT id, company_id, name, email, (SELECT COALESCE(SUM(total - paid), 0) FROM invoices
	WHERE customer_id = customers.id AND status = 'sent') FROM customers `

func (c *Req) customer(id int64) Customer {
	return one[Customer](c, selectCustomers+"WHERE id = ? AND company_id = ?", id, c.Company)
}

func createCompany(c *Req) any {
	var in struct {
		Name *string `json:"name"`
	}
	c.read(&in)
	require(in.Name != nil && length(*in.Name, 1, 100), 400, "name: 1 to 100 characters")
	key := rand.Text()
	id := c.insert("", "INSERT INTO companies (name, api_key) VALUES (?, ?)", *in.Name, sha(key))
	return map[string]any{"id": id, "name": *in.Name, "api_key": key}
}

func createCustomer(c *Req) any {
	var in struct {
		Name  *string `json:"name"`
		Email *string `json:"email"`
	}
	c.read(&in)
	require(in.Name != nil && length(*in.Name, 1, 100), 400, "name: 1 to 100 characters")
	require(in.Email != nil && length(*in.Email, 3, 100) && strings.Contains(*in.Email, "@"), 400,
		"email: 3 to 100 characters with @")
	id := c.insert("", "INSERT INTO customers (company_id, name, email) VALUES (?, ?, ?)", c.Company, *in.Name, *in.Email)
	return c.customer(id)
}

func getCustomer(c *Req) any {
	return c.customer(c.id("id"))
}

func listCustomers(c *Req) any {
	q := c.URL.Query().Get("q")
	return list[Customer](c, selectCustomers+
		"WHERE company_id = ? AND (contains(name, ?) OR contains(email, ?)) ORDER BY name, id", c.Company, q, q)
}

// --- invoices

const selectInvoices = `SELECT id, company_id, customer_id, status, lines, net, tax, total, paid, number, date, due, page FROM invoices `

func (c *Req) invoice(id int64) Invoice {
	return one[Invoice](c, selectInvoices+"WHERE id = ? AND company_id = ?", id, c.Company)
}

type lineIn struct {
	Text     *string `json:"text"`
	Quantity *int64  `json:"quantity"`
	Price    *int64  `json:"price"`
	TaxRate  *int64  `json:"tax_rate"`
}

// readInvoice validates the body of a new or replaced draft.
func (c *Req) readInvoice() (customer int64, lines []Line) {
	var in struct {
		CustomerID *int64   `json:"customer_id"`
		Lines      []lineIn `json:"lines"`
	}
	c.read(&in)
	require(in.CustomerID != nil, 400, "customer_id required")
	require(len(in.Lines) >= 1 && len(in.Lines) <= 50, 400, "lines: 1 to 50")
	for _, l := range in.Lines {
		require(l.Text != nil && l.Quantity != nil && l.Price != nil && l.TaxRate != nil, 400, "invalid line")
		require(length(*l.Text, 1, 200), 400, "text: 1 to 200 characters")
		require(*l.Quantity >= 1 && *l.Quantity <= 10000, 400, "quantity: 1 to 10000")
		require(*l.Price >= 1 && *l.Price <= 10000000, 400, "price: 1 to 10000000 cents")
		require(*l.TaxRate >= 0 && *l.TaxRate <= 30, 400, "tax_rate: 0 to 30")
		lines = append(lines, Line{*l.Text, *l.Quantity, *l.Price, *l.TaxRate})
	}
	var n int64
	check(c.QueryRow("SELECT COUNT(*) FROM customers WHERE id = ? AND company_id = ?", *in.CustomerID, c.Company).Scan(&n))
	require(n == 1, 400, "unknown customer")
	return *in.CustomerID, lines
}

// totals: tax per rate is rounded half up, after adding up the lines of that rate.
func totals(lines []Line) (net, tax, total int64) {
	base := map[int64]int64{}
	for _, l := range lines {
		net += l.Quantity * l.Price
		base[l.TaxRate] += l.Quantity * l.Price
	}
	for rate, b := range base {
		tax += (b*rate + 50) / 100
	}
	return net, tax, net + tax
}

func createInvoice(c *Req) any {
	customer, lines := c.readInvoice()
	net, tax, total := totals(lines)
	id := c.insert("", "INSERT INTO invoices (company_id, customer_id, status, lines, net, tax, total, paid) VALUES (?, ?, 'draft', ?, ?, ?, ?, 0)",
		c.Company, customer, List[Line](lines), net, tax, total)
	return c.invoice(id)
}

func getInvoice(c *Req) any {
	return c.invoice(c.id("id"))
}

func listInvoices(c *Req) any {
	q := c.URL.Query()
	orders := map[string]string{"id": "id", "-id": "id DESC", "-total": "total DESC, id"}
	order, ok := orders[cmp.Or(q.Get("sort"), "id")]
	require(ok, 400, "sort: id, -id or -total")
	where := []string{"company_id = ?"}
	args := []any{c.Company}
	if q.Has("status") {
		s := q.Get("status")
		require(s == "draft" || s == "sent" || s == "paid" || s == "cancelled", 400, "invalid status")
		where = append(where, "status = ?")
		args = append(args, s)
	}
	if q.Has("customer_id") {
		n, err := strconv.ParseInt(q.Get("customer_id"), 10, 64)
		require(err == nil, 400, "invalid customer_id")
		where = append(where, "customer_id = ?")
		args = append(args, n)
	}
	if q.Has("overdue_on") {
		day, ok := parseDay(q.Get("overdue_on"))
		require(ok, 400, "invalid overdue_on")
		where = append(where, "status = 'sent' AND due < ?")
		args = append(args, day.Format("2006-01-02"))
	}
	return list[Invoice](c, selectInvoices+"WHERE "+strings.Join(where, " AND ")+" ORDER BY "+order, args...)
}

func updateInvoice(c *Req) any {
	inv := c.invoice(c.id("id"))
	customer, lines := c.readInvoice()
	require(inv.Status == "draft", 409, "only drafts can be changed")
	net, tax, total := totals(lines)
	must(c.Exec("UPDATE invoices SET customer_id = ?, lines = ?, net = ?, tax = ?, total = ? WHERE id = ?",
		customer, List[Line](lines), net, tax, total, inv.ID))
	return c.invoice(inv.ID)
}

func deleteInvoice(c *Req) any {
	inv := c.invoice(c.id("id"))
	require(inv.Status == "draft", 409, "only drafts can be deleted")
	must(c.Exec("DELETE FROM invoices WHERE id = ?", inv.ID))
	return nil
}

func sendInvoice(c *Req) any {
	inv := c.invoice(c.id("id"))
	var in struct {
		Date *string `json:"date"`
		Days *int64  `json:"days"`
	}
	c.read(&in)
	// A null "days" is invalid; a missing one takes the default. Decode generically to tell them apart.
	var raw map[string]any
	c.read(&raw)
	if v, present := raw["days"]; present {
		require(v != nil, 400, "days: null is not allowed")
	}
	require(in.Date != nil, 400, "date required")
	date, ok := parseDay(*in.Date)
	require(ok, 400, "date: 2000-01-01 to 2099-12-31")
	days := int64(14)
	if in.Days != nil {
		days = *in.Days
	}
	require(days >= 0 && days <= 90, 400, "days: 0 to 90")
	require(inv.Status == "draft", 409, "only drafts can be sent")

	year := date.Format("2006")
	var n int64
	check(c.QueryRow("SELECT COUNT(*) FROM invoices WHERE company_id = ? AND substr(number, 1, 4) = ?",
		c.Company, year).Scan(&n))
	number := fmt.Sprintf("%s-%04d", year, n+1)
	due := date.AddDate(0, 0, int(days)).Format("2006-01-02")
	page := "/view/" + rand.Text()
	must(c.Exec("UPDATE invoices SET status = 'sent', number = ?, date = ?, due = ?, page = ? WHERE id = ?",
		number, date.Format("2006-01-02"), due, page, inv.ID))
	return c.invoice(inv.ID)
}

func payInvoice(c *Req) any {
	inv := c.invoice(c.id("id"))
	var in struct {
		Amount *int64 `json:"amount"`
	}
	c.read(&in)
	require(in.Amount != nil && *in.Amount >= 1, 400, "amount: at least 1")
	require(inv.Status == "sent", 409, "only sent invoices take payments")
	require(*in.Amount <= inv.Total-inv.Paid, 409, "amount is more than what is open")
	paid := inv.Paid + *in.Amount
	status := "sent"
	if paid == inv.Total {
		status = "paid"
	}
	must(c.Exec("UPDATE invoices SET paid = ?, status = ? WHERE id = ?", paid, status, inv.ID))
	return c.invoice(inv.ID)
}

func cancelInvoice(c *Req) any {
	inv := c.invoice(c.id("id"))
	require(inv.Status == "sent" && inv.Paid == 0, 409, "only sent invoices without payments can be cancelled")
	must(c.Exec("UPDATE invoices SET status = 'cancelled' WHERE id = ?", inv.ID))
	return c.invoice(inv.ID)
}

// --- evaluation

func yearParam(c *Req) string {
	y := c.URL.Query().Get("year")
	require(yearRe.MatchString(y), 400, "year: 2000 to 2099")
	return y
}

func report(c *Req) any {
	year := yearParam(c)
	var r Report
	check(c.QueryRow(`SELECT COUNT(*), COALESCE(SUM(net), 0), COALESCE(SUM(tax), 0), COALESCE(SUM(total), 0), COALESCE(SUM(paid), 0)
		FROM invoices WHERE company_id = ? AND status IN ('sent', 'paid') AND substr(date, 1, 4) = ?`,
		c.Company, year).Scan(&r.Invoices, &r.Net, &r.Tax, &r.Total, &r.Paid))
	r.Customers = list[ReportCustomer](c, `SELECT i.customer_id, cu.name, SUM(i.total) FROM invoices i
		JOIN customers cu ON cu.id = i.customer_id
		WHERE i.company_id = ? AND i.status IN ('sent', 'paid') AND substr(i.date, 1, 4) = ?
		GROUP BY i.customer_id ORDER BY SUM(i.total) DESC, cu.name, i.customer_id`, c.Company, year)
	return r
}

func export(c *Req) any {
	year := yearParam(c)
	rows := list[exportRow](c, `SELECT i.number, i.date, cu.name, i.net, i.tax, i.total, i.paid, i.status FROM invoices i
		JOIN customers cu ON cu.id = i.customer_id
		WHERE i.company_id = ? AND substr(i.date, 1, 4) = ? ORDER BY i.number`, c.Company, year)
	var buf bytes.Buffer
	w := csv.NewWriter(&buf)
	w.Write([]string{"number", "date", "customer", "net", "tax", "total", "paid", "status"})
	for _, r := range rows {
		w.Write([]string{r.Number, r.Date, r.Customer, money(r.Net), money(r.Tax), money(r.Total), money(r.Paid), r.Status})
	}
	w.Flush()
	check(w.Error())
	return File{"text/csv; charset=utf-8", buf.Bytes()}
}

var viewTmpl = template.Must(template.New("").Parse(`<!doctype html><meta charset="utf-8"><title>Invoice {{.Number}}</title>
<h1>Invoice {{.Number}}</h1>
<p>From {{.Company}} to {{.Customer}}</p>
<p>Date {{.Date}}, due {{.Due}}</p>
<table><tr><th>Text</th><th>Quantity</th></tr>{{range .Lines}}<tr><td>{{.Text}}</td><td>{{.Quantity}}</td></tr>{{end}}</table>
<p>Total {{.Total}}</p>`))

func viewInvoice(c *Req) any {
	v := one[viewRow](c, `SELECT cp.name, cu.name, i.number, i.date, i.due, i.lines, i.total FROM invoices i
		JOIN companies cp ON cp.id = i.company_id
		JOIN customers cu ON cu.id = i.customer_id
		WHERE i.page = ?`, "/view/"+c.PathValue("token"))
	return Page{viewTmpl, pageData{
		Company:  v.Company,
		Customer: v.Customer,
		Number:   v.Number,
		Date:     v.Date,
		Due:      v.Due,
		Lines:    []Line(v.Lines),
		Total:    money(v.Total),
	}}
}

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
	handle("POST /companies", 201, false, createCompany)
	handle("POST /customers", 201, true, createCustomer)
	handle("GET /customers", 200, true, listCustomers)
	handle("GET /customers/{id}", 200, true, getCustomer)
	handle("POST /invoices", 201, true, createInvoice)
	handle("GET /invoices", 200, true, listInvoices)
	handle("GET /invoices/{id}", 200, true, getInvoice)
	handle("PUT /invoices/{id}", 200, true, updateInvoice)
	handle("DELETE /invoices/{id}", 204, true, deleteInvoice)
	handle("POST /invoices/{id}/send", 200, true, sendInvoice)
	handle("POST /invoices/{id}/payments", 201, true, payInvoice)
	handle("POST /invoices/{id}/cancel", 200, true, cancelInvoice)
	handle("GET /report", 200, true, report)
	handle("GET /export", 200, true, export)
	handle("GET /view/{token}", 200, false, viewInvoice)

	log.Fatal((&http.Server{Addr: "127.0.0.1:" + os.Args[1], ReadTimeout: time.Minute}).ListenAndServe())
}
```