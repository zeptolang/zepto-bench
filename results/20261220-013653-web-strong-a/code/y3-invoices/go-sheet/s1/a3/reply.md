The `days` field arrives as `null`, which the spec says must give 400. The pointer field can't tell `null` from a missing field, so `days` was silently defaulted to 14.

The fix is in `read`: after decoding, it checks the top-level fields of the body and rejects any that are `null`. Nested `null`s (such as a `null` line) are already rejected by the pointer checks.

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
	"runtime/debug"
	"strconv"
	"strings"
	"time"
	"unicode/utf8"

	_ "modernc.org/sqlite"
)

const schema = `
CREATE TABLE IF NOT EXISTS companies (id INTEGER PRIMARY KEY, name TEXT NOT NULL, key_hash TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS customers (id INTEGER PRIMARY KEY, company_id INTEGER NOT NULL REFERENCES companies ON DELETE CASCADE,
	name TEXT NOT NULL, email TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS invoices (id INTEGER PRIMARY KEY, company_id INTEGER NOT NULL REFERENCES companies ON DELETE CASCADE,
	customer_id INTEGER NOT NULL REFERENCES customers ON DELETE CASCADE, status TEXT NOT NULL, lines TEXT NOT NULL,
	net INTEGER NOT NULL, tax INTEGER NOT NULL, total INTEGER NOT NULL, paid INTEGER NOT NULL DEFAULT 0,
	number TEXT, date TEXT, due TEXT, page TEXT UNIQUE);
CREATE INDEX IF NOT EXISTS invoices_company ON invoices (company_id, status);
CREATE UNIQUE INDEX IF NOT EXISTS invoices_number ON invoices (company_id, number);`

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

// File is a raw answer, for example a CSV file.
type File struct {
	Type string
	Body []byte
}

var db *sql.DB

// handle runs f in one transaction. Requests that are not GET run with BEGIN IMMEDIATE.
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
		body, err := io.ReadAll(http.MaxBytesReader(nil, r.Body, 1<<20))
		if err != nil {
			io.CopyN(io.Discard, r.Body, 32<<20) // else the client misses the answer
			panic(Error{413, "body over 1 MB"})
		}
		c := &Req{Request: r, Body: body}
		if login {
			key := r.Header.Get("X-Api-Key")
			require(key != "", 401, "send X-Api-Key")
			err := db.QueryRow("SELECT id FROM companies WHERE key_hash = ?", sha(key)).Scan(&c.Company)
			if err == sql.ErrNoRows {
				panic(Error{401, "unknown X-Api-Key"})
			}
			check(err)
		}
		c.Tx = must(db.BeginTx(r.Context(), &sql.TxOptions{ReadOnly: r.Method == http.MethodGet}))
		defer c.Rollback()
		out := f(c)
		check(c.Commit())
		switch o := out.(type) {
		case Page:
			w.Header().Set("Content-Security-Policy", "default-src 'none'")
			w.Header().Set("Content-Type", "text/html; charset=utf-8")
			check(o.Execute(w, o.Data))
			return
		case File:
			w.Header().Set("Content-Type", o.Type)
			w.Header().Set("Content-Disposition", `attachment; filename="export.csv"`)
			w.WriteHeader(status)
			w.Write(o.Body)
			return
		}
		send(status, out)
	})
}

// read decodes the body. Missing fields stay nil in pointer fields.
// A top-level field with the value null is rejected, as the spec requires.
func (c *Req) read(v any) {
	err := json.Unmarshal(c.Body, v)
	require(err == nil, 400, "invalid JSON or wrong type")
	var fields map[string]any
	if json.Unmarshal(c.Body, &fields) == nil {
		for _, value := range fields {
			require(value != nil, 400, "null is not allowed")
		}
	}
}

func (c *Req) id(name string) int64 {
	n, _ := strconv.ParseInt(c.PathValue(name), 10, 64)
	return n
}

// insert returns the id of the new row.
func (c *Req) insert(query string, args ...any) int64 {
	var id int64
	check(c.QueryRow(query+" RETURNING id", args...).Scan(&id))
	return id
}

func (c *Req) count(query string, args ...any) int64 {
	var n int64
	check(c.QueryRow(query, args...).Scan(&n))
	return n
}

// list reads rows into structs, columns in field order.
func list[T any](c *Req, query string, args ...any) []T {
	out := []T{}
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

// money formats cents like 1234.50
func money(cents int64) string {
	return fmt.Sprintf("%d.%02d", cents/100, cents%100)
}

// yearParam reads the required year query parameter.
func yearParam(c *Req) string {
	y, err := strconv.Atoi(c.URL.Query().Get("year"))
	require(err == nil && y >= 2000 && y <= 2099, 400, "year: 2000 to 2099")
	return strconv.Itoa(y)
}

// --- companies

func createCompany(c *Req) any {
	var in struct {
		Name *string `json:"name"`
	}
	c.read(&in)
	require(in.Name != nil && length(*in.Name, 1, 100), 400, "name: 1 to 100 characters")
	key := rand.Text()
	id := c.insert("INSERT INTO companies (name, key_hash) VALUES (?, ?)", *in.Name, sha(key))
	return map[string]any{"id": id, "name": *in.Name, "api_key": key}
}

// --- customers

type Customer struct {
	ID    int64  `json:"id"`
	Name  string `json:"name"`
	Email string `json:"email"`
	Open  int64  `json:"open"`
}

const selectCustomers = `SELECT customers.id, customers.name, customers.email, (SELECT COALESCE(SUM(invoices.total - invoices.paid), 0) FROM invoices
	WHERE invoices.customer_id = customers.id AND invoices.status = 'sent') FROM customers `

func (c *Req) customer(id int64) Customer {
	return one[Customer](c, selectCustomers+"WHERE customers.id = ? AND customers.company_id = ?", id, c.Company)
}

func createCustomer(c *Req) any {
	var in struct {
		Name  *string `json:"name"`
		Email *string `json:"email"`
	}
	c.read(&in)
	require(in.Name != nil && length(*in.Name, 1, 100), 400, "name: 1 to 100 characters")
	require(in.Email != nil && length(*in.Email, 3, 100) && strings.Contains(*in.Email, "@"), 400, "email: 3 to 100 characters with an @")
	id := c.insert("INSERT INTO customers (company_id, name, email) VALUES (?, ?, ?)", c.Company, *in.Name, *in.Email)
	return c.customer(id)
}

func getCustomer(c *Req) any {
	return c.customer(c.id("id"))
}

func listCustomers(c *Req) any {
	q := strings.ToLower(c.URL.Query().Get("q"))
	all := list[Customer](c, selectCustomers+"WHERE customers.company_id = ? ORDER BY customers.name, customers.id", c.Company)
	out := []Customer{}
	for _, cu := range all {
		if strings.Contains(strings.ToLower(cu.Name), q) || strings.Contains(strings.ToLower(cu.Email), q) {
			out = append(out, cu)
		}
	}
	return out
}

// --- invoices

type Line struct {
	Text     string `json:"text"`
	Quantity int64  `json:"quantity"`
	Price    int64  `json:"price"`
	TaxRate  int64  `json:"tax_rate"`
}

type Invoice struct {
	ID         int64      `json:"id"`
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

const selectInvoices = `SELECT id, customer_id, status, lines, net, tax, total, paid, number, date, due, page FROM invoices `

func (c *Req) invoice(id int64) Invoice {
	return one[Invoice](c, selectInvoices+"WHERE id = ? AND company_id = ?", id, c.Company)
}

// totals: tax per rate is rounded half up to full cents.
func totals(lines []Line) (net, tax, total int64) {
	base := map[int64]int64{}
	for _, l := range lines {
		amount := l.Quantity * l.Price
		net += amount
		base[l.TaxRate] += amount
	}
	for rate, b := range base {
		tax += (b*rate + 50) / 100
	}
	return net, tax, net + tax
}

// readInvoice reads and checks customer_id and lines.
func (c *Req) readInvoice() (int64, []Line) {
	var in struct {
		CustomerID *int64 `json:"customer_id"`
		Lines      []struct {
			Text     *string `json:"text"`
			Quantity *int64  `json:"quantity"`
			Price    *int64  `json:"price"`
			TaxRate  *int64  `json:"tax_rate"`
		} `json:"lines"`
	}
	c.read(&in)
	require(in.CustomerID != nil, 400, "customer_id missing")
	require(len(in.Lines) >= 1 && len(in.Lines) <= 50, 400, "lines: 1 to 50")
	var lines []Line
	for _, l := range in.Lines {
		require(l.Text != nil && l.Quantity != nil && l.Price != nil && l.TaxRate != nil, 400, "line needs text, quantity, price and tax_rate")
		require(length(*l.Text, 1, 200), 400, "text: 1 to 200 characters")
		require(*l.Quantity >= 1 && *l.Quantity <= 10000, 400, "quantity: 1 to 10000")
		require(*l.Price >= 1 && *l.Price <= 10000000, 400, "price: 1 to 10000000 cents")
		require(*l.TaxRate >= 0 && *l.TaxRate <= 30, 400, "tax_rate: 0 to 30")
		lines = append(lines, Line{*l.Text, *l.Quantity, *l.Price, *l.TaxRate})
	}
	require(c.count("SELECT count(*) FROM customers WHERE id = ? AND company_id = ?", *in.CustomerID, c.Company) == 1, 400, "unknown customer")
	return *in.CustomerID, lines
}

func createInvoice(c *Req) any {
	customer, lines := c.readInvoice()
	net, tax, total := totals(lines)
	id := c.insert("INSERT INTO invoices (company_id, customer_id, status, lines, net, tax, total) VALUES (?, ?, 'draft', ?, ?, ?, ?)",
		c.Company, customer, List[Line](lines), net, tax, total)
	return c.invoice(id)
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

func getInvoice(c *Req) any {
	return c.invoice(c.id("id"))
}

func listInvoices(c *Req) any {
	q := c.URL.Query()
	where, args := []string{"company_id = ?"}, []any{c.Company}
	if s := q.Get("status"); s != "" {
		require(s == "draft" || s == "sent" || s == "paid" || s == "cancelled", 400, "invalid status")
		where = append(where, "status = ?")
		args = append(args, s)
	}
	if s := q.Get("customer_id"); s != "" {
		n, err := strconv.ParseInt(s, 10, 64)
		require(err == nil, 400, "invalid customer_id")
		where = append(where, "customer_id = ?")
		args = append(args, n)
	}
	if s := q.Get("overdue_on"); s != "" {
		_, err := time.Parse("2006-01-02", s)
		require(err == nil, 400, "overdue_on: a date like 2031-06-30")
		where = append(where, "(status = 'sent' AND due < ?)")
		args = append(args, s)
	}
	order, ok := map[string]string{"id": "id", "-id": "id DESC", "-total": "total DESC, id"}[cmp.Or(q.Get("sort"), "id")]
	require(ok, 400, "invalid sort")
	return list[Invoice](c, selectInvoices+"WHERE "+strings.Join(where, " AND ")+" ORDER BY "+order, args...)
}

func sendInvoice(c *Req) any {
	inv := c.invoice(c.id("id"))
	var in struct {
		Date *string `json:"date"`
		Days *int64  `json:"days"`
	}
	c.read(&in)
	require(in.Date != nil, 400, "date missing")
	day, err := time.Parse("2006-01-02", *in.Date)
	require(err == nil && day.Format("2006-01-02") == *in.Date && day.Year() >= 2000 && day.Year() <= 2099,
		400, "date: 2000-01-01 to 2099-12-31")
	days := int64(14)
	if in.Days != nil {
		days = *in.Days
	}
	require(days >= 0 && days <= 90, 400, "days: 0 to 90")
	require(inv.Status == "draft", 409, "only drafts can be sent")
	due := day.AddDate(0, 0, int(days)).Format("2006-01-02")
	year := strconv.Itoa(day.Year())
	seq := c.count("SELECT count(*) FROM invoices WHERE company_id = ? AND substr(number, 1, 4) = ?", c.Company, year) + 1
	number := fmt.Sprintf("%s-%04d", year, seq)
	page := "/view/" + rand.Text()
	must(c.Exec("UPDATE invoices SET status = 'sent', number = ?, date = ?, due = ?, page = ? WHERE id = ?",
		number, *in.Date, due, page, inv.ID))
	return c.invoice(inv.ID)
}

func payInvoice(c *Req) any {
	inv := c.invoice(c.id("id"))
	var in struct {
		Amount *int64 `json:"amount"`
	}
	c.read(&in)
	require(in.Amount != nil && *in.Amount >= 1, 400, "amount: integer, at least 1")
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

type ReportCustomer struct {
	CustomerID int64  `json:"customer_id"`
	Name       string `json:"name"`
	Total      int64  `json:"total"`
}

func report(c *Req) any {
	year := yearParam(c)
	var out struct {
		Invoices  int64            `json:"invoices"`
		Net       int64            `json:"net"`
		Tax       int64            `json:"tax"`
		Total     int64            `json:"total"`
		Paid      int64            `json:"paid"`
		Customers []ReportCustomer `json:"customers"`
	}
	check(c.QueryRow(`SELECT count(*), COALESCE(SUM(net), 0), COALESCE(SUM(tax), 0), COALESCE(SUM(total), 0), COALESCE(SUM(paid), 0)
		FROM invoices WHERE company_id = ? AND status IN ('sent', 'paid') AND substr(date, 1, 4) = ?`, c.Company, year).
		Scan(&out.Invoices, &out.Net, &out.Tax, &out.Total, &out.Paid))
	out.Customers = list[ReportCustomer](c, `SELECT invoices.customer_id, customers.name, SUM(invoices.total)
		FROM invoices JOIN customers ON customers.id = invoices.customer_id
		WHERE invoices.company_id = ? AND invoices.status IN ('sent', 'paid') AND substr(invoices.date, 1, 4) = ?
		GROUP BY invoices.customer_id, customers.name
		ORDER BY SUM(invoices.total) DESC, customers.name, invoices.customer_id`, c.Company, year)
	return out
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

func export(c *Req) any {
	year := yearParam(c)
	rows := list[exportRow](c, `SELECT invoices.number, invoices.date, customers.name, invoices.net, invoices.tax,
		invoices.total, invoices.paid, invoices.status
		FROM invoices JOIN customers ON customers.id = invoices.customer_id
		WHERE invoices.company_id = ? AND invoices.status IN ('sent', 'paid', 'cancelled') AND substr(invoices.date, 1, 4) = ?
		ORDER BY invoices.number`, c.Company, year)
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

// --- web page

type View struct {
	Company  string
	Customer string
	Number   string
	Date     string
	Due      string
	Lines    List[Line]
	Total    int64
}

var pageTmpl = template.Must(template.New("").Funcs(template.FuncMap{"money": money}).Parse(`<!doctype html><meta charset="utf-8"><title>Invoice {{.Number}}</title>
<h1>{{.Company}}</h1>
<p>Invoice {{.Number}}<br>Date: {{.Date}}<br>Due: {{.Due}}</p>
<p>Customer: {{.Customer}}</p>
<ul>{{range .Lines}}<li>{{.Text}}, quantity {{.Quantity}}</li>{{end}}</ul>
<p>Total: {{money .Total}}</p>`))

func view(c *Req) any {
	token := "/view/" + c.PathValue("token")
	v := one[View](c, `SELECT companies.name, customers.name, invoices.number, invoices.date, invoices.due, invoices.lines, invoices.total
		FROM invoices JOIN companies ON companies.id = invoices.company_id
		JOIN customers ON customers.id = invoices.customer_id
		WHERE invoices.page = ?`, token)
	return Page{pageTmpl, v}
}

func main() {
	check(os.MkdirAll(os.Args[2], 0o755))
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
	handle("GET /view/{token}", 200, false, view)

	log.Fatal((&http.Server{Addr: "127.0.0.1:" + os.Args[1], ReadTimeout: time.Minute}).ListenAndServe())
}
```