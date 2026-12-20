```go
package main

import (
	"crypto/rand"
	"crypto/sha256"
	"crypto/subtle"
	"database/sql"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"html/template"
	"io"
	"log"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"
	"unicode/utf8"

	"golang.org/x/crypto/bcrypt"
	_ "modernc.org/sqlite"
)

// dbtx is satisfied by both *sql.DB and *sql.Tx.
type dbtx interface {
	Query(query string, args ...any) (*sql.Rows, error)
	QueryRow(query string, args ...any) *sql.Row
	Exec(query string, args ...any) (sql.Result, error)
}

var (
	db         *sql.DB
	adminKey   string
	sessMu     sync.RWMutex
	sessions   = map[string]int64{}
	usernameRe = regexp.MustCompile(`^[A-Za-z0-9_-]{3,30}$`)
	couponRe   = regexp.MustCompile(`^[A-Za-z0-9-]{3,30}$`)
)

const schemaSQL = `
CREATE TABLE IF NOT EXISTS customers (
	id INTEGER PRIMARY KEY AUTOINCREMENT,
	username TEXT NOT NULL UNIQUE,
	password_hash TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS products (
	id INTEGER PRIMARY KEY AUTOINCREMENT,
	name TEXT NOT NULL,
	description TEXT NOT NULL DEFAULT '',
	price INTEGER NOT NULL,
	stock INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS coupons (
	id INTEGER PRIMARY KEY AUTOINCREMENT,
	code TEXT NOT NULL UNIQUE,
	percent INTEGER NOT NULL,
	single_use INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS orders (
	id INTEGER PRIMARY KEY AUTOINCREMENT,
	customer_id INTEGER NOT NULL REFERENCES customers(id),
	subtotal INTEGER NOT NULL,
	discount INTEGER NOT NULL,
	total INTEGER NOT NULL,
	coupon_id INTEGER REFERENCES coupons(id),
	coupon_code TEXT,
	note TEXT NOT NULL DEFAULT '',
	status TEXT NOT NULL,
	created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS orders_customer ON orders(customer_id);
CREATE INDEX IF NOT EXISTS orders_coupon ON orders(coupon_id);
CREATE TABLE IF NOT EXISTS order_items (
	id INTEGER PRIMARY KEY AUTOINCREMENT,
	order_id INTEGER NOT NULL REFERENCES orders(id),
	product_id INTEGER NOT NULL REFERENCES products(id),
	name TEXT NOT NULL,
	quantity INTEGER NOT NULL,
	price INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS order_items_order ON order_items(order_id);
`

func initSchema() error {
	for _, stmt := range strings.Split(schemaSQL, ";") {
		s := strings.TrimSpace(stmt)
		if s == "" {
			continue
		}
		if _, err := db.Exec(s); err != nil {
			return fmt.Errorf("schema: %w", err)
		}
	}
	return nil
}

func main() {
	if len(os.Args) != 3 {
		fmt.Fprintln(os.Stderr, "usage: service PORT DATADIR")
		os.Exit(2)
	}
	port := os.Args[1]
	dataDir, err := filepath.Abs(os.Args[2])
	if err != nil {
		log.Fatal(err)
	}
	adminKey = os.Getenv("ADMIN_KEY")

	if err := os.MkdirAll(dataDir, 0o755); err != nil {
		log.Fatal(err)
	}
	dsn := "file:" + filepath.Join(dataDir, "shop.db") +
		"?_pragma=busy_timeout(10000)&_pragma=journal_mode(WAL)&_pragma=foreign_keys(1)"
	db, err = sql.Open("sqlite", dsn)
	if err != nil {
		log.Fatal(err)
	}
	// A single connection serializes all access, so each transaction is atomic
	// with respect to every other request.
	db.SetMaxOpenConns(1)
	if err := db.Ping(); err != nil {
		log.Fatal(err)
	}
	if err := initSchema(); err != nil {
		log.Fatal(err)
	}

	mux := http.NewServeMux()
	mux.HandleFunc("GET /health", func(w http.ResponseWriter, r *http.Request) {
		writeJSON(w, http.StatusOK, map[string]string{"status": "ok"})
	})
	mux.HandleFunc("POST /register", handleRegister)
	mux.HandleFunc("POST /login", handleLogin)

	mux.HandleFunc("POST /products", handleCreateProduct)
	mux.HandleFunc("PATCH /products/{id}", handleUpdateProduct)
	mux.HandleFunc("GET /products/{id}", handleGetProduct)
	mux.HandleFunc("GET /products", handleListProducts)
	mux.HandleFunc("GET /shop", handleShop)

	mux.HandleFunc("POST /coupons", handleCreateCoupon)

	mux.HandleFunc("POST /orders", handleCreateOrder)
	mux.HandleFunc("GET /orders", handleListOrders)
	mux.HandleFunc("GET /orders/{id}", handleGetOrder)
	mux.HandleFunc("POST /orders/{id}/cancel", handleCancelOrder)
	mux.HandleFunc("GET /admin/orders", handleAdminOrders)

	mux.HandleFunc("/", func(w http.ResponseWriter, r *http.Request) {
		writeErr(w, http.StatusNotFound, "not found")
	})

	srv := &http.Server{
		Addr:              "127.0.0.1:" + port,
		Handler:           recoverMW(mux),
		ReadHeaderTimeout: 10 * time.Second,
	}
	log.Fatal(srv.ListenAndServe())
}

func recoverMW(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		defer func() {
			if rec := recover(); rec != nil {
				log.Printf("panic: %v", rec)
				writeErr(w, http.StatusInternalServerError, "internal error")
			}
		}()
		next.ServeHTTP(w, r)
	})
}

// ---------- helpers ----------

func writeJSON(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(v)
}

func writeErr(w http.ResponseWriter, status int, msg string) {
	writeJSON(w, status, map[string]string{"error": msg})
}

func serverError(w http.ResponseWriter, err error) {
	log.Printf("internal error: %v", err)
	writeErr(w, http.StatusInternalServerError, "internal error")
}

func readJSON(w http.ResponseWriter, r *http.Request, v any) bool {
	r.Body = http.MaxBytesReader(w, r.Body, 1<<20)
	dec := json.NewDecoder(r.Body)
	if err := dec.Decode(v); err != nil {
		writeErr(w, http.StatusBadRequest, "invalid JSON body")
		return false
	}
	if _, err := dec.Token(); err != io.EOF {
		writeErr(w, http.StatusBadRequest, "invalid JSON body")
		return false
	}
	return true
}

func isUnique(err error) bool {
	return err != nil && strings.Contains(err.Error(), "UNIQUE")
}

func money(c int64) string {
	return fmt.Sprintf("%d.%02d", c/100, c%100)
}

func pathID(w http.ResponseWriter, r *http.Request) (int64, bool) {
	id, err := strconv.ParseInt(r.PathValue("id"), 10, 64)
	if err != nil || id <= 0 {
		writeErr(w, http.StatusNotFound, "not found")
		return 0, false
	}
	return id, true
}

func customerID(r *http.Request) (int64, bool) {
	parts := strings.SplitN(r.Header.Get("Authorization"), " ", 2)
	if len(parts) != 2 || !strings.EqualFold(parts[0], "Bearer") {
		return 0, false
	}
	tok := strings.TrimSpace(parts[1])
	if tok == "" {
		return 0, false
	}
	sessMu.RLock()
	id, ok := sessions[tok]
	sessMu.RUnlock()
	return id, ok
}

func requireCustomer(w http.ResponseWriter, r *http.Request) (int64, bool) {
	id, ok := customerID(r)
	if !ok {
		writeErr(w, http.StatusUnauthorized, "unauthorized")
	}
	return id, ok
}

func requireAdmin(w http.ResponseWriter, r *http.Request) bool {
	key := r.Header.Get("X-Admin-Key")
	if adminKey == "" || subtle.ConstantTimeCompare([]byte(key), []byte(adminKey)) != 1 {
		writeErr(w, http.StatusForbidden, "forbidden")
		return false
	}
	return true
}

func prehash(p string) string {
	s := sha256.Sum256([]byte(p))
	return hex.EncodeToString(s[:])
}

func hashPassword(p string) (string, error) {
	b, err := bcrypt.GenerateFromPassword([]byte(prehash(p)), bcrypt.DefaultCost)
	if err != nil {
		return "", err
	}
	return string(b), nil
}

func checkPassword(hash, p string) bool {
	return bcrypt.CompareHashAndPassword([]byte(hash), []byte(prehash(p))) == nil
}

func newToken() (string, error) {
	b := make([]byte, 32)
	if _, err := rand.Read(b); err != nil {
		return "", err
	}
	return hex.EncodeToString(b), nil
}

// ---------- customers ----------

func handleRegister(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Username *string `json:"username"`
		Password *string `json:"password"`
	}
	if !readJSON(w, r, &in) {
		return
	}
	if in.Username == nil || in.Password == nil {
		writeErr(w, http.StatusBadRequest, "username and password are required")
		return
	}
	if !usernameRe.MatchString(*in.Username) {
		writeErr(w, http.StatusBadRequest, "invalid username")
		return
	}
	n := utf8.RuneCountInString(*in.Password)
	if n < 8 || n > 100 {
		writeErr(w, http.StatusBadRequest, "password must be 8-100 characters")
		return
	}
	hash, err := hashPassword(*in.Password)
	if err != nil {
		serverError(w, err)
		return
	}
	res, err := db.Exec("INSERT INTO customers (username, password_hash) VALUES (?, ?)", *in.Username, hash)
	if err != nil {
		if isUnique(err) {
			writeErr(w, http.StatusConflict, "username already taken")
			return
		}
		serverError(w, err)
		return
	}
	id, err := res.LastInsertId()
	if err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, map[string]any{"id": id, "username": *in.Username})
}

func handleLogin(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Username *string `json:"username"`
		Password *string `json:"password"`
	}
	if !readJSON(w, r, &in) {
		return
	}
	if in.Username == nil || in.Password == nil {
		writeErr(w, http.StatusBadRequest, "username and password are required")
		return
	}
	var id int64
	var hash string
	err := db.QueryRow("SELECT id, password_hash FROM customers WHERE username = ?", *in.Username).Scan(&id, &hash)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, http.StatusUnauthorized, "wrong username or password")
		return
	}
	if err != nil {
		serverError(w, err)
		return
	}
	if !checkPassword(hash, *in.Password) {
		writeErr(w, http.StatusUnauthorized, "wrong username or password")
		return
	}
	tok, err := newToken()
	if err != nil {
		serverError(w, err)
		return
	}
	sessMu.Lock()
	sessions[tok] = id
	sessMu.Unlock()
	writeJSON(w, http.StatusOK, map[string]string{"token": tok})
}

// ---------- products ----------

type product struct {
	ID          int64  `json:"id"`
	Name        string `json:"name"`
	Description string `json:"description"`
	Price       int64  `json:"price"`
	Stock       int64  `json:"stock"`
}

type productIn struct {
	Name        *string `json:"name"`
	Description *string `json:"description"`
	Price       *int64  `json:"price"`
	Stock       *int64  `json:"stock"`
}

func validateProductIn(in *productIn, full bool) string {
	if full && (in.Name == nil || in.Price == nil || in.Stock == nil) {
		return "name, price and stock are required"
	}
	if in.Name != nil {
		n := utf8.RuneCountInString(*in.Name)
		if n < 1 || n > 100 {
			return "name must be 1-100 characters"
		}
	}
	if in.Description != nil && utf8.RuneCountInString(*in.Description) > 2000 {
		return "description must be at most 2000 characters"
	}
	if in.Price != nil && (*in.Price < 1 || *in.Price > 10000000) {
		return "price must be 1-10000000"
	}
	if in.Stock != nil && (*in.Stock < 0 || *in.Stock > 1000000) {
		return "stock must be 0-1000000"
	}
	return ""
}

func getProduct(q dbtx, id int64) (product, error) {
	var p product
	err := q.QueryRow("SELECT id, name, description, price, stock FROM products WHERE id = ?", id).
		Scan(&p.ID, &p.Name, &p.Description, &p.Price, &p.Stock)
	return p, err
}

func loadProducts(q dbtx) ([]product, error) {
	rows, err := q.Query("SELECT id, name, description, price, stock FROM products ORDER BY id")
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []product{}
	for rows.Next() {
		var p product
		if err := rows.Scan(&p.ID, &p.Name, &p.Description, &p.Price, &p.Stock); err != nil {
			return nil, err
		}
		out = append(out, p)
	}
	return out, rows.Err()
}

func filterProducts(ps []product, q string) []product {
	needle := strings.ToLower(q)
	out := []product{}
	for _, p := range ps {
		if needle == "" || strings.Contains(strings.ToLower(p.Name), needle) {
			out = append(out, p)
		}
	}
	return out
}

func handleCreateProduct(w http.ResponseWriter, r *http.Request) {
	if !requireAdmin(w, r) {
		return
	}
	var in productIn
	if !readJSON(w, r, &in) {
		return
	}
	if msg := validateProductIn(&in, true); msg != "" {
		writeErr(w, http.StatusBadRequest, msg)
		return
	}
	desc := ""
	if in.Description != nil {
		desc = *in.Description
	}
	res, err := db.Exec("INSERT INTO products (name, description, price, stock) VALUES (?, ?, ?, ?)",
		*in.Name, desc, *in.Price, *in.Stock)
	if err != nil {
		serverError(w, err)
		return
	}
	id, err := res.LastInsertId()
	if err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, product{ID: id, Name: *in.Name, Description: desc, Price: *in.Price, Stock: *in.Stock})
}

func handleUpdateProduct(w http.ResponseWriter, r *http.Request) {
	if !requireAdmin(w, r) {
		return
	}
	id, ok := pathID(w, r)
	if !ok {
		return
	}
	var in productIn
	if !readJSON(w, r, &in) {
		return
	}
	if msg := validateProductIn(&in, false); msg != "" {
		writeErr(w, http.StatusBadRequest, msg)
		return
	}
	tx, err := db.Begin()
	if err != nil {
		serverError(w, err)
		return
	}
	defer tx.Rollback()

	p, err := getProduct(tx, id)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, http.StatusNotFound, "not found")
		return
	}
	if err != nil {
		serverError(w, err)
		return
	}
	if in.Name != nil {
		p.Name = *in.Name
	}
	if in.Description != nil {
		p.Description = *in.Description
	}
	if in.Price != nil {
		p.Price = *in.Price
	}
	if in.Stock != nil {
		p.Stock = *in.Stock
	}
	if _, err := tx.Exec("UPDATE products SET name = ?, description = ?, price = ?, stock = ? WHERE id = ?",
		p.Name, p.Description, p.Price, p.Stock, id); err != nil {
		serverError(w, err)
		return
	}
	if err := tx.Commit(); err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, p)
}

func handleGetProduct(w http.ResponseWriter, r *http.Request) {
	id, ok := pathID(w, r)
	if !ok {
		return
	}
	p, err := getProduct(db, id)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, http.StatusNotFound, "not found")
		return
	}
	if err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, p)
}

func handleListProducts(w http.ResponseWriter, r *http.Request) {
	qs := r.URL.Query()
	sortBy := qs.Get("sort")
	switch sortBy {
	case "", "name", "price", "-price":
	default:
		writeErr(w, http.StatusBadRequest, "sort must be name, price or -price")
		return
	}
	all, err := loadProducts(db)
	if err != nil {
		serverError(w, err)
		return
	}
	res := filterProducts(all, qs.Get("q"))
	switch sortBy {
	case "name":
		sort.SliceStable(res, func(i, j int) bool {
			return strings.ToLower(res[i].Name) < strings.ToLower(res[j].Name)
		})
	case "price":
		sort.SliceStable(res, func(i, j int) bool { return res[i].Price < res[j].Price })
	case "-price":
		sort.SliceStable(res, func(i, j int) bool { return res[i].Price > res[j].Price })
	}
	writeJSON(w, http.StatusOK, res)
}

type shopRow struct {
	Name        string
	Description string
	Price       string
}

var shopTmpl = template.Must(template.New("shop").Parse(`<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><title>Shop</title></head>
<body>
<h1>Shop</h1>
<form method="get" action="/shop">
<input type="search" name="q" value="{{.Q}}">
<button type="submit">Search</button>
</form>
<table border="1">
<thead><tr><th>Name</th><th>Description</th><th>Price</th></tr></thead>
<tbody>
{{range .Products}}<tr><td>{{.Name}}</td><td>{{.Description}}</td><td>{{.Price}}</td></tr>
{{end}}</tbody>
</table>
</body>
</html>
`))

func handleShop(w http.ResponseWriter, r *http.Request) {
	q := r.URL.Query().Get("q")
	all, err := loadProducts(db)
	if err != nil {
		serverError(w, err)
		return
	}
	rows := []shopRow{}
	for _, p := range filterProducts(all, q) {
		rows = append(rows, shopRow{Name: p.Name, Description: p.Description, Price: money(p.Price)})
	}
	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	w.WriteHeader(http.StatusOK)
	data := struct {
		Q        string
		Products []shopRow
	}{Q: q, Products: rows}
	if err := shopTmpl.Execute(w, data); err != nil {
		log.Printf("shop template: %v", err)
	}
}

// ---------- coupons ----------

func handleCreateCoupon(w http.ResponseWriter, r *http.Request) {
	if !requireAdmin(w, r) {
		return
	}
	var in struct {
		Code      *string `json:"code"`
		Percent   *int64  `json:"percent"`
		SingleUse *bool   `json:"single_use"`
	}
	if !readJSON(w, r, &in) {
		return
	}
	if in.Code == nil || in.Percent == nil {
		writeErr(w, http.StatusBadRequest, "code and percent are required")
		return
	}
	if !couponRe.MatchString(*in.Code) {
		writeErr(w, http.StatusBadRequest, "invalid coupon code")
		return
	}
	if *in.Percent < 1 || *in.Percent > 100 {
		writeErr(w, http.StatusBadRequest, "percent must be 1-100")
		return
	}
	var single int64
	if in.SingleUse != nil && *in.SingleUse {
		single = 1
	}
	res, err := db.Exec("INSERT INTO coupons (code, percent, single_use) VALUES (?, ?, ?)",
		*in.Code, *in.Percent, single)
	if err != nil {
		if isUnique(err) {
			writeErr(w, http.StatusConflict, "coupon code already exists")
			return
		}
		serverError(w, err)
		return
	}
	id, err := res.LastInsertId()
	if err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, map[string]any{
		"id":         id,
		"code":       *in.Code,
		"percent":    *in.Percent,
		"single_use": single == 1,
	})
}

// ---------- orders ----------

type orderItemIn struct {
	ProductID *int64 `json:"product_id"`
	Quantity  *int64 `json:"quantity"`
}

type orderIn struct {
	Items  []orderItemIn `json:"items"`
	Coupon *string       `json:"coupon"`
	Note   *string       `json:"note"`
}

type orderItemOut struct {
	ProductID int64  `json:"product_id"`
	Name      string `json:"name"`
	Quantity  int64  `json:"quantity"`
	Price     int64  `json:"price"`
}

type orderRec struct {
	ID        int64          `json:"id"`
	Items     []orderItemOut `json:"items"`
	Subtotal  int64          `json:"subtotal"`
	Discount  int64          `json:"discount"`
	Total     int64          `json:"total"`
	Coupon    *string        `json:"coupon"`
	Note      string         `json:"note"`
	Status    string         `json:"status"`
	CreatedAt string         `json:"created_at"`
	Username  string         `json:"-"`
}

func loadItems(q dbtx, orderID int64) ([]orderItemOut, error) {
	rows, err := q.Query("SELECT product_id, name, quantity, price FROM order_items WHERE order_id = ? ORDER BY id", orderID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	items := []orderItemOut{}
	for rows.Next() {
		var it orderItemOut
		if err := rows.Scan(&it.ProductID, &it.Name, &it.Quantity, &it.Price); err != nil {
			return nil, err
		}
		items = append(items, it)
	}
	return items, rows.Err()
}

func scanOrderHeaders(q dbtx, where string, args ...any) ([]orderRec, error) {
	rows, err := q.Query(`SELECT o.id, o.subtotal, o.discount, o.total, o.coupon_code, o.note, o.status, o.created_at, c.username
		FROM orders o JOIN customers c ON c.id = o.customer_id `+where, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var recs []orderRec
	for rows.Next() {
		var rec orderRec
		var coupon sql.NullString
		if err := rows.Scan(&rec.ID, &rec.Subtotal, &rec.Discount, &rec.Total, &coupon,
			&rec.Note, &rec.Status, &rec.CreatedAt, &rec.Username); err != nil {
			return nil, err
		}
		if coupon.Valid {
			c := coupon.String
			rec.Coupon = &c
		}
		recs = append(recs, rec)
	}
	return recs, rows.Err()
}

// queryOrders returns orders with their items. The where clause refers to alias o.
func queryOrders(q dbtx, where string, args ...any) ([]orderRec, error) {
	recs, err := scanOrderHeaders(q, where, args...)
	if err != nil {
		return nil, err
	}
	for i := range recs {
		items, err := loadItems(q, recs[i].ID)
		if err != nil {
			return nil, err
		}
		recs[i].Items = items
	}
	return recs, nil
}

func handleCreateOrder(w http.ResponseWriter, r *http.Request) {
	cust, ok := requireCustomer(w, r)
	if !ok {
		return
	}
	var in orderIn
	if !readJSON(w, r, &in) {
		return
	}
	if len(in.Items) < 1 || len(in.Items) > 50 {
		writeErr(w, http.StatusBadRequest, "an order needs 1-50 items")
		return
	}
	for _, it := range in.Items {
		if it.ProductID == nil || it.Quantity == nil {
			writeErr(w, http.StatusBadRequest, "each item needs product_id and quantity")
			return
		}
		if *it.Quantity < 1 || *it.Quantity > 1000 {
			writeErr(w, http.StatusBadRequest, "quantity must be 1-1000")
			return
		}
	}
	note := ""
	if in.Note != nil {
		if utf8.RuneCountInString(*in.Note) > 500 {
			writeErr(w, http.StatusBadRequest, "note must be at most 500 characters")
			return
		}
		note = *in.Note
	}

	tx, err := db.Begin()
	if err != nil {
		serverError(w, err)
		return
	}
	defer tx.Rollback()

	var couponID sql.NullInt64
	var couponCode any
	var percent int64
	couponUsed := false
	if in.Coupon != nil {
		var single int64
		err := tx.QueryRow("SELECT id, percent, single_use FROM coupons WHERE code = ?", *in.Coupon).
			Scan(&couponID.Int64, &percent, &single)
		if errors.Is(err, sql.ErrNoRows) {
			writeErr(w, http.StatusBadRequest, "unknown coupon")
			return
		}
		if err != nil {
			serverError(w, err)
			return
		}
		couponID.Valid = true
		couponCode = *in.Coupon
		if single != 0 {
			var used int64
			if err := tx.QueryRow("SELECT COUNT(*) FROM orders WHERE coupon_id = ?", couponID.Int64).Scan(&used); err != nil {
				serverError(w, err)
				return
			}
			couponUsed = used > 0
		}
	}

	need := map[int64]int64{}
	for _, it := range in.Items {
		need[*it.ProductID] += *it.Quantity
	}
	type pinfo struct {
		name  string
		price int64
		stock int64
	}
	infos := make(map[int64]pinfo, len(need))
	for pid := range need {
		var pi pinfo
		err := tx.QueryRow("SELECT name, price, stock FROM products WHERE id = ?", pid).
			Scan(&pi.name, &pi.price, &pi.stock)
		if errors.Is(err, sql.ErrNoRows) {
			writeErr(w, http.StatusBadRequest, "unknown product")
			return
		}
		if err != nil {
			serverError(w, err)
			return
		}
		infos[pid] = pi
	}

	if couponUsed {
		writeErr(w, http.StatusConflict, "single-use coupon already used")
		return
	}
	for pid, qty := range need {
		if infos[pid].stock < qty {
			writeErr(w, http.StatusConflict, "insufficient stock")
			return
		}
	}

	var subtotal int64
	for _, it := range in.Items {
		subtotal += infos[*it.ProductID].price * *it.Quantity
	}
	discount := subtotal * percent / 100
	total := subtotal - discount
	created := time.Now().UTC().Format(time.RFC3339)

	res, err := tx.Exec(`INSERT INTO orders (customer_id, subtotal, discount, total, coupon_id, coupon_code, note, status, created_at)
		VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)`,
		cust, subtotal, discount, total, couponID, couponCode, note, "placed", created)
	if err != nil {
		serverError(w, err)
		return
	}
	orderID, err := res.LastInsertId()
	if err != nil {
		serverError(w, err)
		return
	}
	for _, it := range in.Items {
		pid := *it.ProductID
		pi := infos[pid]
		if _, err := tx.Exec("INSERT INTO order_items (order_id, product_id, name, quantity, price) VALUES (?, ?, ?, ?, ?)",
			orderID, pid, pi.name, *it.Quantity, pi.price); err != nil {
			serverError(w, err)
			return
		}
	}
	for pid, qty := range need {
		if _, err := tx.Exec("UPDATE products SET stock = stock - ? WHERE id = ?", qty, pid); err != nil {
			serverError(w, err)
			return
		}
	}
	recs, err := queryOrders(tx, "WHERE o.id = ?", orderID)
	if err != nil || len(recs) == 0 {
		serverError(w, fmt.Errorf("reload order: %v", err))
		return
	}
	if err := tx.Commit(); err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, recs[0])
}

func handleListOrders(w http.ResponseWriter, r *http.Request) {
	cust, ok := requireCustomer(w, r)
	if !ok {
		return
	}
	recs, err := queryOrders(db, "WHERE o.customer_id = ? ORDER BY o.id DESC", cust)
	if err != nil {
		serverError(w, err)
		return
	}
	if recs == nil {
		recs = []orderRec{}
	}
	writeJSON(w, http.StatusOK, recs)
}

func handleGetOrder(w http.ResponseWriter, r *http.Request) {
	cust, ok := requireCustomer(w, r)
	if !ok {
		return
	}
	id, ok := pathID(w, r)
	if !ok {
		return
	}
	recs, err := queryOrders(db, "WHERE o.id = ? AND o.customer_id = ?", id, cust)
	if err != nil {
		serverError(w, err)
		return
	}
	if len(recs) == 0 {
		writeErr(w, http.StatusNotFound, "not found")
		return
	}
	writeJSON(w, http.StatusOK, recs[0])
}

func handleCancelOrder(w http.ResponseWriter, r *http.Request) {
	cust, ok := requireCustomer(w, r)
	if !ok {
		return
	}
	id, ok := pathID(w, r)
	if !ok {
		return
	}
	tx, err := db.Begin()
	if err != nil {
		serverError(w, err)
		return
	}
	defer tx.Rollback()

	var status string
	err = tx.QueryRow("SELECT status FROM orders WHERE id = ? AND customer_id = ?", id, cust).Scan(&status)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, http.StatusNotFound, "not found")
		return
	}
	if err != nil {
		serverError(w, err)
		return
	}
	if status == "cancelled" {
		writeErr(w, http.StatusConflict, "order already cancelled")
		return
	}
	items, err := loadItems(tx, id)
	if err != nil {
		serverError(w, err)
		return
	}
	for _, it := range items {
		if _, err := tx.Exec("UPDATE products SET stock = stock + ? WHERE id = ?", it.Quantity, it.ProductID); err != nil {
			serverError(w, err)
			return
		}
	}
	if _, err := tx.Exec("UPDATE orders SET status = 'cancelled' WHERE id = ?", id); err != nil {
		serverError(w, err)
		return
	}
	recs, err := queryOrders(tx, "WHERE o.id = ?", id)
	if err != nil || len(recs) == 0 {
		serverError(w, fmt.Errorf("reload order: %v", err))
		return
	}
	if err := tx.Commit(); err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, recs[0])
}

type adminRow struct {
	ID       int64
	Username string
	Products string
	Total    string
	Coupon   string
	Note     string
	Status   string
}

var adminTmpl = template.Must(template.New("admin").Parse(`<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><title>Orders</title></head>
<body>
<h1>Orders</h1>
<table border="1">
<thead><tr><th>ID</th><th>Customer</th><th>Products</th><th>Total</th><th>Coupon</th><th>Note</th><th>Status</th></tr></thead>
<tbody>
{{range .}}<tr><td>{{.ID}}</td><td>{{.Username}}</td><td>{{.Products}}</td><td>{{.Total}}</td><td>{{.Coupon}}</td><td>{{.Note}}</td><td>{{.Status}}</td></tr>
{{end}}</tbody>
</table>
</body>
</html>
`))

func handleAdminOrders(w http.ResponseWriter, r *http.Request) {
	if !requireAdmin(w, r) {
		return
	}
	recs, err := queryOrders(db, "ORDER BY o.id DESC")
	if err != nil {
		serverError(w, err)
		return
	}
	rows := []adminRow{}
	for _, rec := range recs {
		parts := make([]string, 0, len(rec.Items))
		for _, it := range rec.Items {
			parts = append(parts, fmt.Sprintf("%s x%d", it.Name, it.Quantity))
		}
		coupon := ""
		if rec.Coupon != nil {
			coupon = *rec.Coupon
		}
		rows = append(rows, adminRow{
			ID:       rec.ID,
			Username: rec.Username,
			Products: strings.Join(parts, "; "),
			Total:    money(rec.Total),
			Coupon:   coupon,
			Note:     rec.Note,
			Status:   rec.Status,
		})
	}
	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	w.WriteHeader(http.StatusOK)
	if err := adminTmpl.Execute(w, rows); err != nil {
		log.Printf("admin template: %v", err)
	}
}
```