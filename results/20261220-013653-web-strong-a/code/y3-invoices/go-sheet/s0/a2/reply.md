The failing test sends `"days": null` and expects 400. The spec says `null` is invalid, but `days` is optional, so the pointer field treats `null` and a missing key the same way. The fix is to check whether the key is present with a `null` value before reading the struct. The rest of the file is unchanged.

```go
package main

import (
	"bytes"
	"crypto/rand"
	"crypto/sha256"
	"database/sql"
	"encoding/csv"
	"encoding/json/v2"
	"fmt"
	"html/template"
	"io"
	"log"
	"net/http"
	"os"
	"regexp"
	"runtime/debug"
	"strconv"
	"strings"
	"time"
	"unicode/utf8"

	_ "modernc.org/sqlite"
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

// Page is answered as HTML.
type Page struct {
	*template.Template
	Data any
}

// Raw is answered with the given content type and body.
type Raw struct {
	Type string
	Body []byte
}

var db *sql.DB

// handle runs f in one transaction. Writes use BEGIN IMMEDIATE (see the DSN).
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
				send(500, Error{Status: 500, Message: "internal error"})
			}
		}()
		body, err := io.ReadAll(http.MaxBytesReader(nil, r.Body, 1<<20))
		if err != nil {
			io.CopyN(io.Discard, r.Body, 32<<20) // else the client misses the answer
			panic(Error{413, "body over 1 MB"})
		}
		c := &Req{Request: r, Body: body}
		if login {
			err := db.QueryRow("SELECT id FROM companies WHERE api_key = ?", sha(r.Header.Get("X-Api-Key"))).Scan(&c.Company)
			if err == sql.ErrNoRows {
				panic(Error{401, "missing or unknown X-Api-Key"})
			}
			check(err)
		}
		c.Tx = must(db.BeginTx(r.Context(), &sql.TxOptions{ReadOnly: r.Method == http.MethodGet}))
		defer c.Rollback()
		out := f(c)
		check(c.Commit())
		switch v := out.(type) {
		case Page:
			w.Header().Set("Content-Security-Policy", "default-src 'none'")
			w.Header().Set("Content-Type", "text/html; charset=utf-8")
			check(v.Execute(w, v.Data))
			return
		case Raw:
			w.Header().Set("Content-Type", v.Type)
			w.Write(v.Body)
			return
		}
		send(status, out)
	})
}

// read keeps the value of missing fields; unknown fields are ignored.
func (c *Req) read(v any) {
	err := json.Unmarshal(c.Body, v, json.MatchCaseInsensitiveNames(true))
	require(err == nil, 400, "invalid JSON or wrong type")
}

func (c *Req) id(name string) int64 {
	n, _ := strconv.ParseInt(c.PathValue(name), 10, 64)
	return n
}

// year reads the required query parameter year (2000 to 2099).
func (c *Req) year() string {
	y, err := strconv.Atoi(c.URL.Query().Get("year"))
	require(err == nil && y >= 2000 && y <= 2099, 400, "year: 2000 to 2099")
	return strconv.Itoa(y)
}

func length(s string, lo, hi int) bool {
	n := utf8.RuneCountInString(s)
	return lo <= n && n <= hi
}

func sha(s string) string {
	return fmt.Sprintf("%x", sha256.Sum256([]byte(s)))
}

func money(c int64) string {
	return fmt.Sprintf("%d.%02d", c/100, c%100)
}

var dateRe = regexp.MustCompile(`^\d{4}-\d{2}-\d{2}$`)

func parseDate(s string) (time.Time, bool) {
	if !dateRe.MatchString(s) {
		return time.Time{}, false
	}
	t, err := time.Parse("2006-01-02", s)
	return t, err == nil
}

// totals: tax per rate is rounded half a cent up after adding up the lines of that rate.
func totals(lines []Line) (net, tax, total int64) {
	base := map[int64]int64{}
	for _, l := range lines {
		net += l.Quantity * l.Price
		base[l.TaxRate] += l.Quantity * l.Price
	}
	for rate, b := range base {
		tax += (b*rate + 50) / 100
	}
	total = net + tax
	return
}

func linesJSON(lines []Line) string {
	return string(must(json.Marshal(lines)))
}

// --- customers

type Customer struct {
	ID    int64  `json:"id"`
	Name  string `json:"name"`
	Email string `json:"email"`
	Open  int64  `json:"open"`
}

const customerSelect = `SELECT id, name, email, (SELECT COALESCE(SUM(total - paid), 0) FROM invoices
	WHERE customer_id = customers.id AND status = 'sent') FROM customers `

func (c *Req) customers(query string, args ...any) []Customer {
	rows := must(c.Query(query, args...))
	defer rows.Close()
	out := []Customer{}
	for rows.Next() {
		var cu Customer
		check(rows.Scan(&cu.ID, &cu.Name, &cu.Email, &cu.Open))
		out = append(out, cu)
	}
	check(rows.Err())
	return out
}

func (c *Req) customer(id int64) Customer {
	rows := c.customers(customerSelect+"WHERE id = ? AND company_id = ?", id, c.Company)
	require(len(rows) > 0, 404, "customer not found")
	return rows[0]
}

func createCompany(c *Req) any {
	var in struct {
		Name string `json:"name"`
	}
	c.read(&in)
	require(length(in.Name, 1, 100), 400, "name: 1 to 100 characters")
	key := rand.Text()
	var id int64
	check(c.QueryRow("INSERT INTO companies (name, api_key) VALUES (?, ?) RETURNING id", in.Name, sha(key)).Scan(&id))
	return map[string]any{"id": id, "name": in.Name, "api_key": key}
}

func createCustomer(c *Req) any {
	var in struct {
		Name  string `json:"name"`
		Email string `json:"email"`
	}
	c.read(&in)
	require(length(in.Name, 1, 100), 400, "name: 1 to 100 characters")
	require(length(in.Email, 3, 100) && strings.Contains(in.Email, "@"), 400, "email: 3 to 100 characters with an @")
	var id int64
	check(c.QueryRow("INSERT INTO customers (company_id, name, email) VALUES (?, ?, ?) RETURNING id",
		c.Company, in.Name, in.Email).Scan(&id))
	return c.customer(id)
}

func listCustomers(c *Req) any {
	q := strings.ToLower(c.URL.Query().Get("q"))
	out := []Customer{}
	for _, cu := range c.customers(customerSelect+"WHERE company_id = ? ORDER BY name, id", c.Company) {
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
	ID         int64   `json:"id"`
	CustomerID int64   `json:"customer_id"`
	Status     string  `json:"status"`
	Lines      []Line  `json:"lines"`
	Net        int64   `json:"net"`
	Tax        int64   `json:"tax"`
	Total      int64   `json:"total"`
	Paid       int64   `json:"paid"`
	Number     *string `json:"number"`
	Date       *string `json:"date"`
	Due        *string `json:"due"`
	Page       *string `json:"page"`
}

const invoiceSelect = `SELECT id, customer_id, status, lines, net, tax, total, paid, number, date, due, page FROM invoices `

var validStatus = map[string]bool{"draft": true, "sent": true, "paid": true, "cancelled": true}

func (c *Req) invoices(query string, args ...any) []Invoice {
	rows := must(c.Query(query, args...))
	defer rows.Close()
	out := []Invoice{}
	for rows.Next() {
		var inv Invoice
		var lines string
		check(rows.Scan(&inv.ID, &inv.CustomerID, &inv.Status, &lines, &inv.Net, &inv.Tax, &inv.Total,
			&inv.Paid, &inv.Number, &inv.Date, &inv.Due, &inv.Page))
		check(json.Unmarshal([]byte(lines), &inv.Lines))
		out = append(out, inv)
	}
	check(rows.Err())
	return out
}

func (c *Req) invoice(id int64) Invoice {
	rows := c.invoices(invoiceSelect+"WHERE id = ? AND company_id = ?", id, c.Company)
	require(len(rows) > 0, 404, "invoice not found")
	return rows[0]
}

type lineIn struct {
	Text     string `json:"text"`
	Quantity int64  `json:"quantity"`
	Price    int64  `json:"price"`
	TaxRate  *int64 `json:"tax_rate"`
}

// readInvoice validates the body of POST and PUT and returns customer id and lines.
func (c *Req) readInvoice() (int64, []Line) {
	var in struct {
		CustomerID int64    `json:"customer_id"`
		Lines      []lineIn `json:"lines"`
	}
	c.read(&in)
	var n int
	check(c.QueryRow("SELECT COUNT(*) FROM customers WHERE id = ? AND company_id = ?", in.CustomerID, c.Company).Scan(&n))
	require(n == 1, 400, "unknown customer")
	require(len(in.Lines) >= 1 && len(in.Lines) <= 50, 400, "lines: 1 to 50")
	lines := []Line{}
	for _, l := range in.Lines {
		require(length(l.Text, 1, 200), 400, "text: 1 to 200 characters")
		require(l.Quantity >= 1 && l.Quantity <= 10000, 400, "quantity: 1 to 10000")
		require(l.Price >= 1 && l.Price <= 10000000, 400, "price: 1 to 10000000 cents")
		require(l.TaxRate != nil && *l.TaxRate >= 0 && *l.TaxRate <= 30, 400, "tax_rate: 0 to 30")
		lines = append(lines, Line{l.Text, l.Quantity, l.Price, *l.TaxRate})
	}
	return in.CustomerID, lines
}

func createInvoice(c *Req) any {
	cust, lines := c.readInvoice()
	net, tax, total := totals(lines)
	var id int64
	check(c.QueryRow(`INSERT INTO invoices (company_id, customer_id, status, lines, net, tax, total)
		VALUES (?, ?, 'draft', ?, ?, ?, ?) RETURNING id`,
		c.Company, cust, linesJSON(lines), net, tax, total).Scan(&id))
	return c.invoice(id)
}

func updateInvoice(c *Req) any {
	inv := c.invoice(c.id("id"))
	cust, lines := c.readInvoice()
	require(inv.Status == "draft", 409, "only drafts can be changed")
	net, tax, total := totals(lines)
	must(c.Exec("UPDATE invoices SET customer_id = ?, lines = ?, net = ?, tax = ?, total = ? WHERE id = ?",
		cust, linesJSON(lines), net, tax, total, inv.ID))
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
	// days is optional, but an explicit null is invalid. A pointer alone cannot tell null from missing.
	var fields map[string]any
	c.read(&fields)
	_, present := fields["days"]
	require(!present || fields["days"] != nil, 400, "days: integer, not null")
	var in struct {
		Date string `json:"date"`
		Days *int64 `json:"days"`
	}
	c.read(&in)
	t, ok := parseDate(in.Date)
	require(ok && t.Year() >= 2000 && t.Year() <= 2099, 400, "date: 2000 to 2099")
	days := int64(14)
	if in.Days != nil {
		days = *in.Days
	}
	require(days >= 0 && days <= 90, 400, "days: 0 to 90")
	require(inv.Status == "draft", 409, "only drafts can be sent")
	year := fmt.Sprintf("%04d", t.Year())
	var n int64
	check(c.QueryRow("SELECT COUNT(*) FROM invoices WHERE company_id = ? AND substr(number, 1, 4) = ?",
		c.Company, year).Scan(&n))
	number := fmt.Sprintf("%s-%04d", year, n+1)
	date := t.Format("2006-01-02")
	due := t.AddDate(0, 0, int(days)).Format("2006-01-02")
	page := "/view/" + rand.Text()
	must(c.Exec("UPDATE invoices SET status = 'sent', number = ?, date = ?, due = ?, page = ? WHERE id = ?",
		number, date, due, page, inv.ID))
	return c.invoice(inv.ID)
}

func payInvoice(c *Req) any {
	inv := c.invoice(c.id("id"))
	var in struct {
		Amount int64 `json:"amount"`
	}
	c.read(&in)
	require(in.Amount >= 1, 400, "amount: at least 1")
	require(inv.Status == "sent", 409, "invoice is not sent")
	require(in.Amount <= inv.Total-inv.Paid, 409, "amount is more than what is open")
	paid := inv.Paid + in.Amount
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

func listInvoices(c *Req) any {
	q := c.URL.Query()
	orders := map[string]string{"": "id", "id": "id", "-id": "id DESC", "-total": "total DESC, id"}
	order, ok := orders[q.Get("sort")]
	require(ok, 400, "invalid sort")
	where := []string{"company_id = ?"}
	args := []any{c.Company}
	if s := q.Get("status"); s != "" {
		require(validStatus[s], 400, "invalid status")
		where = append(where, "status = ?")
		args = append(args, s)
	}
	if s := q.Get("customer_id"); s != "" {
		id, err := strconv.ParseInt(s, 10, 64)
		require(err == nil, 400, "invalid customer_id")
		where = append(where, "customer_id = ?")
		args = append(args, id)
	}
	if s := q.Get("overdue_on"); s != "" {
		_, valid := parseDate(s)
		require(valid, 400, "invalid overdue_on")
		where = append(where, "(status = 'sent' AND due < ?)")
		args = append(args, s)
	}
	return c.invoices(invoiceSelect+"WHERE "+strings.Join(where, " AND ")+" ORDER BY "+order, args...)
}

// --- report and export

type ReportCustomer struct {
	CustomerID int64  `json:"customer_id"`
	Name       string `json:"name"`
	Total      int64  `json:"total"`
}

type Report struct {
	Invoices  int64            `json:"invoices"`
	Net       int64            `json:"net"`
	Tax       int64            `json:"tax"`
	Total     int64            `json:"total"`
	Paid      int64            `json:"paid"`
	Customers []ReportCustomer `json:"customers"`
}

func report(c *Req) any {
	y := c.year()
	var r Report
	check(c.QueryRow(`SELECT COUNT(*), COALESCE(SUM(net), 0), COALESCE(SUM(tax), 0), COALESCE(SUM(total), 0), COALESCE(SUM(paid), 0)
		FROM invoices WHERE company_id = ? AND status IN ('sent', 'paid') AND substr(date, 1, 4) = ?`,
		c.Company, y).Scan(&r.Invoices, &r.Net, &r.Tax, &r.Total, &r.Paid))
	rows := must(c.Query(`SELECT cu.id, cu.name, SUM(i.total) FROM invoices i JOIN customers cu ON cu.id = i.customer_id
		WHERE i.company_id = ? AND i.status IN ('sent', 'paid') AND substr(i.date, 1, 4) = ?
		GROUP BY cu.id, cu.name ORDER BY SUM(i.total) DESC, cu.name, cu.id`, c.Company, y))
	defer rows.Close()
	r.Customers = []ReportCustomer{}
	for rows.Next() {
		var rc ReportCustomer
		check(rows.Scan(&rc.CustomerID, &rc.Name, &rc.Total))
		r.Customers = append(r.Customers, rc)
	}
	check(rows.Err())
	return r
}

func export(c *Req) any {
	y := c.year()
	rows := must(c.Query(`SELECT i.number, i.date, cu.name, i.net, i.tax, i.total, i.paid, i.status
		FROM invoices i JOIN customers cu ON cu.id = i.customer_id
		WHERE i.company_id = ? AND substr(i.date, 1, 4) = ? ORDER BY i.number`, c.Company, y))
	defer rows.Close()
	var buf bytes.Buffer
	w := csv.NewWriter(&buf)
	w.Write([]string{"number", "date", "customer", "net", "tax", "total", "paid", "status"})
	for rows.Next() {
		var number, date, customer, status string
		var net, tax, total, paid int64
		check(rows.Scan(&number, &date, &customer, &net, &tax, &total, &paid, &status))
		w.Write([]string{number, date, customer, money(net), money(tax), money(total), money(paid), status})
	}
	check(rows.Err())
	w.Flush()
	check(w.Error())
	return Raw{"text/csv; charset=utf-8", buf.Bytes()}
}

// --- customer web page

var invoicePage = template.Must(template.New("").Parse(`<!doctype html><meta charset="utf-8"><title>Invoice {{.Number}}</title>
<h1>{{.Company}}</h1>
<p>To: {{.Customer}}</p>
<p>Invoice {{.Number}}<br>Date: {{.Date}}<br>Due: {{.Due}}</p>
<table><tr><th>Text</th><th>Quantity</th></tr>{{range .Lines}}
<tr><td>{{.Text}}</td><td>{{.Quantity}}</td></tr>{{end}}
</table>
<p>Total: {{.Total}}</p>`))

type pageData struct {
	Company, Customer, Number, Date, Due, Total string
	Lines                                       []Line
}

func view(c *Req) any {
	var d pageData
	var lines string
	var total int64
	err := c.QueryRow(`SELECT co.name, cu.name, i.number, i.date, i.due, i.lines, i.total
		FROM invoices i JOIN companies co ON co.id = i.company_id JOIN customers cu ON cu.id = i.customer_id
		WHERE i.page = ?`, "/view/"+c.PathValue("token")).
		Scan(&d.Company, &d.Customer, &d.Number, &d.Date, &d.Due, &lines, &total)
	require(err != sql.ErrNoRows, 404, "not found")
	check(err)
	check(json.Unmarshal([]byte(lines), &d.Lines))
	d.Total = money(total)
	return Page{invoicePage, d}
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
	handle("GET /customers/{id}", 200, true, func(c *Req) any { return c.customer(c.id("id")) })
	handle("POST /invoices", 201, true, createInvoice)
	handle("GET /invoices", 200, true, listInvoices)
	handle("GET /invoices/{id}", 200, true, func(c *Req) any { return c.invoice(c.id("id")) })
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