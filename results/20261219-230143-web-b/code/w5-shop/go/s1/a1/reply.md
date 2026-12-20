```go
package main

import (
	"crypto/rand"
	"crypto/subtle"
	"database/sql"
	"encoding/base64"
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
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"
	"unicode/utf8"

	"golang.org/x/crypto/argon2"
	_ "modernc.org/sqlite"
)

const (
	argonTime    uint32 = 1
	argonMemory  uint32 = 32 * 1024
	argonThreads uint8  = 2
	argonKeyLen  uint32 = 32
)

type App struct {
	db       *sql.DB
	adminKey string
	// mu serializes all mutating operations so that stock and coupon
	// checks and updates can never interleave.
	mu sync.Mutex
}

type querier interface {
	Query(query string, args ...any) (*sql.Rows, error)
	QueryRow(query string, args ...any) *sql.Row
	Exec(query string, args ...any) (sql.Result, error)
}

type scanner interface {
	Scan(dest ...any) error
}

type Product struct {
	ID          int64  `json:"id"`
	Name        string `json:"name"`
	Description string `json:"description"`
	Price       int64  `json:"price"`
	Stock       int64  `json:"stock"`
}

type Coupon struct {
	ID        int64  `json:"id"`
	Code      string `json:"code"`
	Percent   int64  `json:"percent"`
	SingleUse bool   `json:"single_use"`
}

type OrderItem struct {
	ProductID int64  `json:"product_id"`
	Name      string `json:"name"`
	Quantity  int64  `json:"quantity"`
	Price     int64  `json:"price"`
}

type Order struct {
	ID        int64       `json:"id"`
	Items     []OrderItem `json:"items"`
	Subtotal  int64       `json:"subtotal"`
	Discount  int64       `json:"discount"`
	Total     int64       `json:"total"`
	Coupon    *string     `json:"coupon"`
	Note      string      `json:"note"`
	Status    string      `json:"status"`
	CreatedAt string      `json:"created_at"`
}

const orderCols = "id, subtotal, discount, total, coupon_code, note, status, created_at"

func main() {
	if len(os.Args) < 3 {
		fmt.Fprintln(os.Stderr, "usage: service PORT DATADIR")
		os.Exit(2)
	}
	port, dataDir := os.Args[1], os.Args[2]

	if err := os.MkdirAll(dataDir, 0o755); err != nil {
		log.Fatalf("create data dir: %v", err)
	}
	db, err := sql.Open("sqlite", filepath.Join(dataDir, "shop.db"))
	if err != nil {
		log.Fatalf("open database: %v", err)
	}
	db.SetMaxOpenConns(1)
	db.SetMaxIdleConns(1)
	db.SetConnMaxLifetime(0)

	for _, p := range []string{
		"PRAGMA busy_timeout = 5000",
		"PRAGMA foreign_keys = ON",
		"PRAGMA journal_mode = WAL",
		"PRAGMA synchronous = NORMAL",
	} {
		if _, err := db.Exec(p); err != nil {
			log.Fatalf("pragma %q: %v", p, err)
		}
	}
	if err := initSchema(db); err != nil {
		log.Fatalf("schema: %v", err)
	}

	app := &App{db: db, adminKey: os.Getenv("ADMIN_KEY")}

	mux := http.NewServeMux()
	mux.HandleFunc("GET /health", app.handleHealth)
	mux.HandleFunc("POST /register", app.handleRegister)
	mux.HandleFunc("POST /login", app.handleLogin)
	mux.HandleFunc("POST /products", app.handleCreateProduct)
	mux.HandleFunc("PATCH /products/{id}", app.handlePatchProduct)
	mux.HandleFunc("GET /products/{id}", app.handleGetProduct)
	mux.HandleFunc("GET /products", app.handleListProducts)
	mux.HandleFunc("GET /shop", app.handleShop)
	mux.HandleFunc("POST /coupons", app.handleCreateCoupon)
	mux.HandleFunc("POST /orders", app.handleCreateOrder)
	mux.HandleFunc("GET /orders", app.handleListOrders)
	mux.HandleFunc("GET /orders/{id}", app.handleGetOrder)
	mux.HandleFunc("POST /orders/{id}/cancel", app.handleCancelOrder)
	mux.HandleFunc("GET /admin/orders", app.handleAdminOrders)

	srv := &http.Server{
		Addr:              "127.0.0.1:" + port,
		Handler:           mux,
		ReadHeaderTimeout: 10 * time.Second,
	}
	log.Fatal(srv.ListenAndServe())
}

func initSchema(db *sql.DB) error {
	stmts := []string{
		`CREATE TABLE IF NOT EXISTS users (
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			username TEXT NOT NULL UNIQUE,
			pass_hash TEXT NOT NULL,
			created_at TEXT NOT NULL)`,
		`CREATE TABLE IF NOT EXISTS sessions (
			token TEXT PRIMARY KEY,
			user_id INTEGER NOT NULL REFERENCES users(id),
			created_at TEXT NOT NULL)`,
		`CREATE TABLE IF NOT EXISTS products (
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			name TEXT NOT NULL,
			description TEXT NOT NULL,
			price INTEGER NOT NULL,
			stock INTEGER NOT NULL)`,
		`CREATE TABLE IF NOT EXISTS coupons (
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			code TEXT NOT NULL UNIQUE,
			percent INTEGER NOT NULL,
			single_use INTEGER NOT NULL,
			used INTEGER NOT NULL DEFAULT 0)`,
		`CREATE TABLE IF NOT EXISTS orders (
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			user_id INTEGER NOT NULL REFERENCES users(id),
			subtotal INTEGER NOT NULL,
			discount INTEGER NOT NULL,
			total INTEGER NOT NULL,
			coupon_id INTEGER REFERENCES coupons(id),
			coupon_code TEXT,
			note TEXT NOT NULL,
			status TEXT NOT NULL,
			created_at TEXT NOT NULL)`,
		`CREATE TABLE IF NOT EXISTS order_items (
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			order_id INTEGER NOT NULL REFERENCES orders(id),
			product_id INTEGER NOT NULL REFERENCES products(id),
			name TEXT NOT NULL,
			quantity INTEGER NOT NULL,
			price INTEGER NOT NULL)`,
	}
	for _, s := range stmts {
		if _, err := db.Exec(s); err != nil {
			return err
		}
	}
	return nil
}

// ---------- helpers ----------

func writeJSON(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(v)
}

func writeError(w http.ResponseWriter, status int, msg string) {
	writeJSON(w, status, map[string]string{"error": msg})
}

func serverError(w http.ResponseWriter, err error) {
	log.Printf("internal error: %v", err)
	writeError(w, http.StatusInternalServerError, "internal server error")
}

func decodeJSON(w http.ResponseWriter, r *http.Request, v any) bool {
	r.Body = http.MaxBytesReader(w, r.Body, 1<<20)
	dec := json.NewDecoder(r.Body)
	if err := dec.Decode(v); err != nil {
		writeError(w, http.StatusBadRequest, "invalid JSON body")
		return false
	}
	if _, err := dec.Token(); err != io.EOF {
		writeError(w, http.StatusBadRequest, "invalid JSON body")
		return false
	}
	return true
}

func parseID(s string) (int64, bool) {
	id, err := strconv.ParseInt(s, 10, 64)
	if err != nil || id <= 0 {
		return 0, false
	}
	return id, true
}

func nowUTC() string {
	return time.Now().UTC().Format(time.RFC3339)
}

func isUnique(err error) bool {
	return err != nil && strings.Contains(err.Error(), "UNIQUE constraint failed")
}

func formatMoney(cents int64) string {
	return fmt.Sprintf("%d.%02d", cents/100, cents%100)
}

func newToken() (string, error) {
	b := make([]byte, 32)
	if _, err := rand.Read(b); err != nil {
		return "", err
	}
	return hex.EncodeToString(b), nil
}

func hashPassword(pw string) (string, error) {
	salt := make([]byte, 16)
	if _, err := rand.Read(salt); err != nil {
		return "", err
	}
	key := argon2.IDKey([]byte(pw), salt, argonTime, argonMemory, argonThreads, argonKeyLen)
	return base64.RawStdEncoding.EncodeToString(salt) + "$" + base64.RawStdEncoding.EncodeToString(key), nil
}

func verifyPassword(pw, stored string) bool {
	parts := strings.SplitN(stored, "$", 2)
	if len(parts) != 2 {
		return false
	}
	salt, err1 := base64.RawStdEncoding.DecodeString(parts[0])
	want, err2 := base64.RawStdEncoding.DecodeString(parts[1])
	if err1 != nil || err2 != nil || len(want) == 0 {
		return false
	}
	got := argon2.IDKey([]byte(pw), salt, argonTime, argonMemory, argonThreads, uint32(len(want)))
	return subtle.ConstantTimeCompare(got, want) == 1
}

func validUsername(s string) bool {
	if len(s) < 3 || len(s) > 30 {
		return false
	}
	for _, c := range s {
		ok := (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '_' || c == '-'
		if !ok {
			return false
		}
	}
	return true
}

func validCouponCode(s string) bool {
	if len(s) < 3 || len(s) > 30 {
		return false
	}
	for i := 0; i < len(s); i++ {
		c := s[i]
		ok := (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '-'
		if !ok {
			return false
		}
	}
	return true
}

func validProductName(s string) bool {
	n := utf8.RuneCountInString(s)
	return n >= 1 && n <= 100
}

func validDescription(s string) bool {
	return utf8.RuneCountInString(s) <= 2000
}

func validPrice(p int64) bool {
	return p >= 1 && p <= 10000000
}

func validStock(s int64) bool {
	return s >= 0 && s <= 1000000
}

func nameMatches(name, query string) bool {
	if query == "" {
		return true
	}
	return strings.Contains(strings.ToLower(name), strings.ToLower(query))
}

// adminOK checks the X-Admin-Key header against ADMIN_KEY.
func (a *App) adminOK(r *http.Request) bool {
	if a.adminKey == "" {
		return false
	}
	got := r.Header.Get("X-Admin-Key")
	return subtle.ConstantTimeCompare([]byte(got), []byte(a.adminKey)) == 1
}

// customerID returns the user id for a valid Bearer token.
func (a *App) customerID(r *http.Request) (int64, bool) {
	h := r.Header.Get("Authorization")
	if len(h) <= len("Bearer ") || !strings.EqualFold(h[:7], "Bearer ") {
		return 0, false
	}
	token := strings.TrimSpace(h[7:])
	if token == "" {
		return 0, false
	}
	var uid int64
	if err := a.db.QueryRow("SELECT user_id FROM sessions WHERE token = ?", token).Scan(&uid); err != nil {
		return 0, false
	}
	return uid, true
}

// ---------- health & customers ----------

func (a *App) handleHealth(w http.ResponseWriter, r *http.Request) {
	writeJSON(w, http.StatusOK, map[string]string{"status": "ok"})
}

func (a *App) handleRegister(w http.ResponseWriter, r *http.Request) {
	var req struct {
		Username *string `json:"username"`
		Password *string `json:"password"`
	}
	if !decodeJSON(w, r, &req) {
		return
	}
	if req.Username == nil || req.Password == nil {
		writeError(w, http.StatusBadRequest, "missing fields")
		return
	}
	if !validUsername(*req.Username) {
		writeError(w, http.StatusBadRequest, "invalid username")
		return
	}
	if n := utf8.RuneCountInString(*req.Password); n < 8 || n > 100 {
		writeError(w, http.StatusBadRequest, "password must be 8-100 characters")
		return
	}
	hash, err := hashPassword(*req.Password)
	if err != nil {
		serverError(w, err)
		return
	}
	res, err := a.db.Exec("INSERT INTO users (username, pass_hash, created_at) VALUES (?, ?, ?)",
		*req.Username, hash, nowUTC())
	if err != nil {
		if isUnique(err) {
			writeError(w, http.StatusConflict, "username already taken")
			return
		}
		serverError(w, err)
		return
	}
	id, _ := res.LastInsertId()
	writeJSON(w, http.StatusCreated, map[string]any{"id": id, "username": *req.Username})
}

func (a *App) handleLogin(w http.ResponseWriter, r *http.Request) {
	var req struct {
		Username *string `json:"username"`
		Password *string `json:"password"`
	}
	if !decodeJSON(w, r, &req) {
		return
	}
	if req.Username == nil || req.Password == nil {
		writeError(w, http.StatusBadRequest, "missing fields")
		return
	}
	var id int64
	var hash string
	err := a.db.QueryRow("SELECT id, pass_hash FROM users WHERE username = ?", *req.Username).Scan(&id, &hash)
	if errors.Is(err, sql.ErrNoRows) {
		writeError(w, http.StatusUnauthorized, "invalid username or password")
		return
	}
	if err != nil {
		serverError(w, err)
		return
	}
	if !verifyPassword(*req.Password, hash) {
		writeError(w, http.StatusUnauthorized, "invalid username or password")
		return
	}
	token, err := newToken()
	if err != nil {
		serverError(w, err)
		return
	}
	if _, err := a.db.Exec("INSERT INTO sessions (token, user_id, created_at) VALUES (?, ?, ?)",
		token, id, nowUTC()); err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]string{"token": token})
}

// ---------- products ----------

func fetchProduct(q querier, id int64) (Product, error) {
	var p Product
	err := q.QueryRow("SELECT id, name, description, price, stock FROM products WHERE id = ?", id).
		Scan(&p.ID, &p.Name, &p.Description, &p.Price, &p.Stock)
	return p, err
}

func loadProducts(q querier) ([]Product, error) {
	rows, err := q.Query("SELECT id, name, description, price, stock FROM products ORDER BY id")
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	products := []Product{}
	for rows.Next() {
		var p Product
		if err := rows.Scan(&p.ID, &p.Name, &p.Description, &p.Price, &p.Stock); err != nil {
			return nil, err
		}
		products = append(products, p)
	}
	return products, rows.Err()
}

func (a *App) handleCreateProduct(w http.ResponseWriter, r *http.Request) {
	if !a.adminOK(r) {
		writeError(w, http.StatusForbidden, "forbidden")
		return
	}
	var req struct {
		Name        *string `json:"name"`
		Description *string `json:"description"`
		Price       *int64  `json:"price"`
		Stock       *int64  `json:"stock"`
	}
	if !decodeJSON(w, r, &req) {
		return
	}
	if req.Name == nil || req.Price == nil || req.Stock == nil {
		writeError(w, http.StatusBadRequest, "missing fields")
		return
	}
	desc := ""
	if req.Description != nil {
		desc = *req.Description
	}
	if !validProductName(*req.Name) || !validDescription(desc) ||
		!validPrice(*req.Price) || !validStock(*req.Stock) {
		writeError(w, http.StatusBadRequest, "invalid product fields")
		return
	}

	a.mu.Lock()
	res, err := a.db.Exec("INSERT INTO products (name, description, price, stock) VALUES (?, ?, ?, ?)",
		*req.Name, desc, *req.Price, *req.Stock)
	a.mu.Unlock()
	if err != nil {
		serverError(w, err)
		return
	}
	id, _ := res.LastInsertId()
	writeJSON(w, http.StatusCreated, Product{
		ID: id, Name: *req.Name, Description: desc, Price: *req.Price, Stock: *req.Stock,
	})
}

func (a *App) handlePatchProduct(w http.ResponseWriter, r *http.Request) {
	if !a.adminOK(r) {
		writeError(w, http.StatusForbidden, "forbidden")
		return
	}
	id, ok := parseID(r.PathValue("id"))
	if !ok {
		writeError(w, http.StatusNotFound, "product not found")
		return
	}
	var req struct {
		Name        *string `json:"name"`
		Description *string `json:"description"`
		Price       *int64  `json:"price"`
		Stock       *int64  `json:"stock"`
	}
	if !decodeJSON(w, r, &req) {
		return
	}
	if req.Name != nil && !validProductName(*req.Name) {
		writeError(w, http.StatusBadRequest, "invalid name")
		return
	}
	if req.Description != nil && !validDescription(*req.Description) {
		writeError(w, http.StatusBadRequest, "invalid description")
		return
	}
	if req.Price != nil && !validPrice(*req.Price) {
		writeError(w, http.StatusBadRequest, "invalid price")
		return
	}
	if req.Stock != nil && !validStock(*req.Stock) {
		writeError(w, http.StatusBadRequest, "invalid stock")
		return
	}

	a.mu.Lock()
	defer a.mu.Unlock()
	tx, err := a.db.Begin()
	if err != nil {
		serverError(w, err)
		return
	}
	defer tx.Rollback()

	p, err := fetchProduct(tx, id)
	if errors.Is(err, sql.ErrNoRows) {
		writeError(w, http.StatusNotFound, "product not found")
		return
	}
	if err != nil {
		serverError(w, err)
		return
	}
	if req.Name != nil {
		p.Name = *req.Name
	}
	if req.Description != nil {
		p.Description = *req.Description
	}
	if req.Price != nil {
		p.Price = *req.Price
	}
	if req.Stock != nil {
		p.Stock = *req.Stock
	}
	if _, err := tx.Exec("UPDATE products SET name = ?, description = ?, price = ?, stock = ? WHERE id = ?",
		p.Name, p.Description, p.Price, p.Stock, p.ID); err != nil {
		serverError(w, err)
		return
	}
	if err := tx.Commit(); err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, p)
}

func (a *App) handleGetProduct(w http.ResponseWriter, r *http.Request) {
	id, ok := parseID(r.PathValue("id"))
	if !ok {
		writeError(w, http.StatusNotFound, "product not found")
		return
	}
	p, err := fetchProduct(a.db, id)
	if errors.Is(err, sql.ErrNoRows) {
		writeError(w, http.StatusNotFound, "product not found")
		return
	}
	if err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, p)
}

func (a *App) handleListProducts(w http.ResponseWriter, r *http.Request) {
	q := r.URL.Query()
	sortVal := q.Get("sort")
	if q.Has("sort") {
		switch sortVal {
		case "name", "price", "-price":
		default:
			writeError(w, http.StatusBadRequest, "invalid sort")
			return
		}
	}
	products, err := loadProducts(a.db)
	if err != nil {
		serverError(w, err)
		return
	}
	result := make([]Product, 0, len(products))
	needle := q.Get("q")
	for _, p := range products {
		if nameMatches(p.Name, needle) {
			result = append(result, p)
		}
	}
	switch sortVal {
	case "name":
		sort.SliceStable(result, func(i, j int) bool {
			return strings.ToLower(result[i].Name) < strings.ToLower(result[j].Name)
		})
	case "price":
		sort.SliceStable(result, func(i, j int) bool {
			return result[i].Price < result[j].Price
		})
	case "-price":
		sort.SliceStable(result, func(i, j int) bool {
			return result[i].Price > result[j].Price
		})
	}
	writeJSON(w, http.StatusOK, result)
}

type shopProduct struct {
	Name        string
	Description string
	Price       string
}

type shopData struct {
	Q        string
	Products []shopProduct
}

const shopHTML = `<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Shop</title>
</head>
<body>
<h1>Shop</h1>
<form method="get" action="/shop">
<input type="search" name="q" value="{{.Q}}">
<button type="submit">Search</button>
</form>
<ul>
{{range .Products}}<li class="product">
<h2>{{.Name}}</h2>
<p>{{.Description}}</p>
<span class="price">{{.Price}}</span>
</li>
{{else}}<li>No products found.</li>
{{end}}</ul>
</body>
</html>
`

var shopTmpl = template.Must(template.New("shop").Parse(shopHTML))

func (a *App) handleShop(w http.ResponseWriter, r *http.Request) {
	q := r.URL.Query().Get("q")
	products, err := loadProducts(a.db)
	if err != nil {
		serverError(w, err)
		return
	}
	items := []shopProduct{}
	for _, p := range products {
		if nameMatches(p.Name, q) {
			items = append(items, shopProduct{
				Name:        p.Name,
				Description: p.Description,
				Price:       formatMoney(p.Price),
			})
		}
	}
	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	w.WriteHeader(http.StatusOK)
	if err := shopTmpl.Execute(w, shopData{Q: q, Products: items}); err != nil {
		log.Printf("shop template: %v", err)
	}
}

// ---------- coupons ----------

func (a *App) handleCreateCoupon(w http.ResponseWriter, r *http.Request) {
	if !a.adminOK(r) {
		writeError(w, http.StatusForbidden, "forbidden")
		return
	}
	var req struct {
		Code      *string `json:"code"`
		Percent   *int64  `json:"percent"`
		SingleUse *bool   `json:"single_use"`
	}
	if !decodeJSON(w, r, &req) {
		return
	}
	if req.Code == nil || req.Percent == nil {
		writeError(w, http.StatusBadRequest, "missing fields")
		return
	}
	if !validCouponCode(*req.Code) {
		writeError(w, http.StatusBadRequest, "invalid coupon code")
		return
	}
	if *req.Percent < 1 || *req.Percent > 100 {
		writeError(w, http.StatusBadRequest, "percent must be 1-100")
		return
	}
	single := req.SingleUse != nil && *req.SingleUse
	singleInt := 0
	if single {
		singleInt = 1
	}

	a.mu.Lock()
	res, err := a.db.Exec("INSERT INTO coupons (code, percent, single_use, used) VALUES (?, ?, ?, 0)",
		*req.Code, *req.Percent, singleInt)
	a.mu.Unlock()
	if err != nil {
		if isUnique(err) {
			writeError(w, http.StatusConflict, "coupon code already exists")
			return
		}
		serverError(w, err)
		return
	}
	id, _ := res.LastInsertId()
	writeJSON(w, http.StatusCreated, Coupon{
		ID: id, Code: *req.Code, Percent: *req.Percent, SingleUse: single,
	})
}

// ---------- orders ----------

func scanOrder(sc scanner) (Order, error) {
	var o Order
	var code sql.NullString
	if err := sc.Scan(&o.ID, &o.Subtotal, &o.Discount, &o.Total, &code, &o.Note, &o.Status, &o.CreatedAt); err != nil {
		return o, err
	}
	if code.Valid {
		c := code.String
		o.Coupon = &c
	}
	return o, nil
}

func fetchOrderItems(q querier, orderID int64) ([]OrderItem, error) {
	rows, err := q.Query("SELECT product_id, name, quantity, price FROM order_items WHERE order_id = ? ORDER BY id", orderID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	items := []OrderItem{}
	for rows.Next() {
		var it OrderItem
		if err := rows.Scan(&it.ProductID, &it.Name, &it.Quantity, &it.Price); err != nil {
			return nil, err
		}
		items = append(items, it)
	}
	return items, rows.Err()
}

// queryOrders loads order headers, closes the result set, then loads items.
// This avoids nested queries on the single database connection.
func queryOrders(q querier, query string, args ...any) ([]Order, error) {
	rows, err := q.Query(query, args...)
	if err != nil {
		return nil, err
	}
	orders := []Order{}
	for rows.Next() {
		o, err := scanOrder(rows)
		if err != nil {
			rows.Close()
			return nil, err
		}
		orders = append(orders, o)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return nil, err
	}
	rows.Close()
	for i := range orders {
		items, err := fetchOrderItems(q, orders[i].ID)
		if err != nil {
			return nil, err
		}
		orders[i].Items = items
	}
	return orders, nil
}

type orderItemInput struct {
	ProductID *int64 `json:"product_id"`
	Quantity  *int64 `json:"quantity"`
}

func (a *App) handleCreateOrder(w http.ResponseWriter, r *http.Request) {
	uid, ok := a.customerID(r)
	if !ok {
		writeError(w, http.StatusUnauthorized, "unauthorized")
		return
	}
	var req struct {
		Items  []orderItemInput `json:"items"`
		Coupon *string          `json:"coupon"`
		Note   *string          `json:"note"`
	}
	if !decodeJSON(w, r, &req) {
		return
	}
	if len(req.Items) < 1 || len(req.Items) > 50 {
		writeError(w, http.StatusBadRequest, "order must have 1-50 items")
		return
	}
	for _, it := range req.Items {
		if it.ProductID == nil || it.Quantity == nil {
			writeError(w, http.StatusBadRequest, "missing fields in items")
			return
		}
		if *it.Quantity < 1 || *it.Quantity > 1000 {
			writeError(w, http.StatusBadRequest, "quantity must be 1-1000")
			return
		}
	}
	note := ""
	if req.Note != nil {
		if utf8.RuneCountInString(*req.Note) > 500 {
			writeError(w, http.StatusBadRequest, "note too long")
			return
		}
		note = *req.Note
	}

	a.mu.Lock()
	defer a.mu.Unlock()

	tx, err := a.db.Begin()
	if err != nil {
		serverError(w, err)
		return
	}
	defer tx.Rollback()

	// Aggregate quantities per product and load products.
	need := make(map[int64]int64)
	prods := make(map[int64]Product)
	for _, it := range req.Items {
		pid := *it.ProductID
		need[pid] += *it.Quantity
		if _, seen := prods[pid]; seen {
			continue
		}
		p, err := fetchProduct(tx, pid)
		if errors.Is(err, sql.ErrNoRows) {
			writeError(w, http.StatusBadRequest, "unknown product")
			return
		}
		if err != nil {
			serverError(w, err)
			return
		}
		prods[pid] = p
	}

	// Coupon lookup.
	var (
		couponID     sql.NullInt64
		couponCode   sql.NullString
		couponSingle bool
		percent      int64
	)
	if req.Coupon != nil {
		var cid, csingle, cused, cpct int64
		var ccode string
		err := tx.QueryRow("SELECT id, code, percent, single_use, used FROM coupons WHERE code = ?", *req.Coupon).
			Scan(&cid, &ccode, &cpct, &csingle, &cused)
		if errors.Is(err, sql.ErrNoRows) {
			writeError(w, http.StatusBadRequest, "unknown coupon")
			return
		}
		if err != nil {
			serverError(w, err)
			return
		}
		// Stock check comes after coupon existence; coupon-used check below.
		if csingle == 1 && cused == 1 {
			writeError(w, http.StatusConflict, "coupon already used")
			return
		}
		couponID = sql.NullInt64{Int64: cid, Valid: true}
		couponCode = sql.NullString{String: ccode, Valid: true}
		couponSingle = csingle == 1
		percent = cpct
	}

	// Stock check.
	for pid, qty := range need {
		if prods[pid].Stock < qty {
			writeError(w, http.StatusConflict, "not enough stock")
			return
		}
	}

	// Compute totals with price snapshots.
	var subtotal int64
	lines := make([]OrderItem, 0, len(req.Items))
	for _, it := range req.Items {
		p := prods[*it.ProductID]
		qty := *it.Quantity
		subtotal += p.Price * qty
		lines = append(lines, OrderItem{
			ProductID: p.ID,
			Name:      p.Name,
			Quantity:  qty,
			Price:     p.Price,
		})
	}
	discount := subtotal * percent / 100
	total := subtotal - discount
	created := nowUTC()

	var couponArg any
	if couponID.Valid {
		couponArg = couponID.Int64
	}
	var codeArg any
	if couponCode.Valid {
		codeArg = couponCode.String
	}

	res, err := tx.Exec(`INSERT INTO orders (user_id, subtotal, discount, total, coupon_id, coupon_code, note, status, created_at)
		VALUES (?, ?, ?, ?, ?, ?, ?, 'placed', ?)`,
		uid, subtotal, discount, total, couponArg, codeArg, note, created)
	if err != nil {
		serverError(w, err)
		return
	}
	orderID, err := res.LastInsertId()
	if err != nil {
		serverError(w, err)
		return
	}

	for _, ln := range lines {
		if _, err := tx.Exec("INSERT INTO order_items (order_id, product_id, name, quantity, price) VALUES (?, ?, ?, ?, ?)",
			orderID, ln.ProductID, ln.Name, ln.Quantity, ln.Price); err != nil {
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
	if couponID.Valid && couponSingle {
		if _, err := tx.Exec("UPDATE coupons SET used = 1 WHERE id = ?", couponID.Int64); err != nil {
			serverError(w, err)
			return
		}
	}
	if err := tx.Commit(); err != nil {
		serverError(w, err)
		return
	}

	order := Order{
		ID:        orderID,
		Items:     lines,
		Subtotal:  subtotal,
		Discount:  discount,
		Total:     total,
		Note:      note,
		Status:    "placed",
		CreatedAt: created,
	}
	if couponCode.Valid {
		c := couponCode.String
		order.Coupon = &c
	}
	writeJSON(w, http.StatusCreated, order)
}

func (a *App) handleListOrders(w http.ResponseWriter, r *http.Request) {
	uid, ok := a.customerID(r)
	if !ok {
		writeError(w, http.StatusUnauthorized, "unauthorized")
		return
	}
	orders, err := queryOrders(a.db,
		"SELECT "+orderCols+" FROM orders WHERE user_id = ? ORDER BY id DESC", uid)
	if err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, orders)
}

func (a *App) handleGetOrder(w http.ResponseWriter, r *http.Request) {
	uid, ok := a.customerID(r)
	if !ok {
		writeError(w, http.StatusUnauthorized, "unauthorized")
		return
	}
	id, ok := parseID(r.PathValue("id"))
	if !ok {
		writeError(w, http.StatusNotFound, "order not found")
		return
	}
	o, err := scanOrder(a.db.QueryRow(
		"SELECT "+orderCols+" FROM orders WHERE id = ? AND user_id = ?", id, uid))
	if errors.Is(err, sql.ErrNoRows) {
		writeError(w, http.StatusNotFound, "order not found")
		return
	}
	if err != nil {
		serverError(w, err)
		return
	}
	items, err := fetchOrderItems(a.db, o.ID)
	if err != nil {
		serverError(w, err)
		return
	}
	o.Items = items
	writeJSON(w, http.StatusOK, o)
}

func (a *App) handleCancelOrder(w http.ResponseWriter, r *http.Request) {
	uid, ok := a.customerID(r)
	if !ok {
		writeError(w, http.StatusUnauthorized, "unauthorized")
		return
	}
	id, ok := parseID(r.PathValue("id"))
	if !ok {
		writeError(w, http.StatusNotFound, "order not found")
		return
	}

	a.mu.Lock()
	defer a.mu.Unlock()

	tx, err := a.db.Begin()
	if err != nil {
		serverError(w, err)
		return
	}
	defer tx.Rollback()

	o, err := scanOrder(tx.QueryRow(
		"SELECT "+orderCols+" FROM orders WHERE id = ? AND user_id = ?", id, uid))
	if errors.Is(err, sql.ErrNoRows) {
		writeError(w, http.StatusNotFound, "order not found")
		return
	}
	if err != nil {
		serverError(w, err)
		return
	}
	if o.Status != "placed" {
		writeError(w, http.StatusConflict, "order already cancelled")
		return
	}
	if _, err := tx.Exec("UPDATE orders SET status = 'cancelled' WHERE id = ?", id); err != nil {
		serverError(w, err)
		return
	}
	items, err := fetchOrderItems(tx, id)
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
	if err := tx.Commit(); err != nil {
		serverError(w, err)
		return
	}
	o.Status = "cancelled"
	o.Items = items
	writeJSON(w, http.StatusOK, o)
}

// ---------- warehouse view ----------

type adminOrderView struct {
	ID       int64
	Username string
	Items    []OrderItem
	Total    string
	Coupon   string
	Note     string
	Status   string
}

const adminHTML = `<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Orders</title>
<style>
table { border-collapse: collapse; }
th, td { border: 1px solid #888; padding: 4px 8px; vertical-align: top; text-align: left; }
</style>
</head>
<body>
<h1>Orders</h1>
<table>
<thead>
<tr><th>ID</th><th>Customer</th><th>Products</th><th>Total</th><th>Coupon</th><th>Note</th><th>Status</th></tr>
</thead>
<tbody>
{{range .}}<tr>
<td>{{.ID}}</td>
<td>{{.Username}}</td>
<td>{{range .Items}}<div>{{.Name}} x {{.Quantity}}</div>{{end}}</td>
<td>{{.Total}}</td>
<td>{{if .Coupon}}{{.Coupon}}{{else}}-{{end}}</td>
<td>{{.Note}}</td>
<td>{{.Status}}</td>
</tr>
{{else}}<tr><td colspan="7">No orders.</td></tr>
{{end}}</tbody>
</table>
</body>
</html>
`

var adminTmpl = template.Must(template.New("admin").Parse(adminHTML))

func (a *App) handleAdminOrders(w http.ResponseWriter, r *http.Request) {
	if !a.adminOK(r) {
		writeError(w, http.StatusForbidden, "forbidden")
		return
	}
	rows, err := a.db.Query(`SELECT o.id, u.username, o.total, o.coupon_code, o.note, o.status
		FROM orders o JOIN users u ON u.id = o.user_id ORDER BY o.id DESC`)
	if err != nil {
		serverError(w, err)
		return
	}
	type hdr struct {
		id       int64
		total    int64
		username string
		note     string
		status   string
		coupon   sql.NullString
	}
	var hdrs []hdr
	for rows.Next() {
		var h hdr
		if err := rows.Scan(&h.id, &h.username, &h.total, &h.coupon, &h.note, &h.status); err != nil {
			rows.Close()
			serverError(w, err)
			return
		}
		hdrs = append(hdrs, h)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		serverError(w, err)
		return
	}
	rows.Close()

	views := []adminOrderView{}
	for _, h := range hdrs {
		items, err := fetchOrderItems(a.db, h.id)
		if err != nil {
			serverError(w, err)
			return
		}
		views = append(views, adminOrderView{
			ID:       h.id,
			Username: h.username,
			Items:    items,
			Total:    formatMoney(h.total),
			Coupon:   h.coupon.String,
			Note:     h.note,
			Status:   h.status,
		})
	}
	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	w.WriteHeader(http.StatusOK)
	if err := adminTmpl.Execute(w, views); err != nil {
		log.Printf("admin template: %v", err)
	}
}
```