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
	"log"
	"net"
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

	_ "modernc.org/sqlite"
	"golang.org/x/crypto/argon2"
)

var (
	usernameRe = regexp.MustCompile(`^[A-Za-z0-9_-]{3,30}$`)
	couponRe   = regexp.MustCompile(`^[A-Za-z0-9-]{3,30}$`)
)

var schemaStmts = []string{
	`CREATE TABLE IF NOT EXISTS users (
		id INTEGER PRIMARY KEY AUTOINCREMENT,
		username TEXT NOT NULL UNIQUE,
		password_hash TEXT NOT NULL,
		created_at TEXT NOT NULL
	)`,
	`CREATE TABLE IF NOT EXISTS products (
		id INTEGER PRIMARY KEY AUTOINCREMENT,
		name TEXT NOT NULL,
		description TEXT NOT NULL DEFAULT '',
		price INTEGER NOT NULL,
		stock INTEGER NOT NULL
	)`,
	`CREATE TABLE IF NOT EXISTS coupons (
		id INTEGER PRIMARY KEY AUTOINCREMENT,
		code TEXT NOT NULL UNIQUE,
		percent INTEGER NOT NULL,
		single_use INTEGER NOT NULL DEFAULT 0,
		used INTEGER NOT NULL DEFAULT 0
	)`,
	`CREATE TABLE IF NOT EXISTS orders (
		id INTEGER PRIMARY KEY AUTOINCREMENT,
		user_id INTEGER NOT NULL,
		subtotal INTEGER NOT NULL,
		discount INTEGER NOT NULL,
		total INTEGER NOT NULL,
		coupon_code TEXT,
		note TEXT NOT NULL DEFAULT '',
		status TEXT NOT NULL,
		created_at TEXT NOT NULL
	)`,
	`CREATE TABLE IF NOT EXISTS order_items (
		id INTEGER PRIMARY KEY AUTOINCREMENT,
		order_id INTEGER NOT NULL,
		product_id INTEGER NOT NULL,
		name TEXT NOT NULL,
		quantity INTEGER NOT NULL,
		price INTEGER NOT NULL
	)`,
	`CREATE INDEX IF NOT EXISTS idx_orders_user ON orders(user_id)`,
	`CREATE INDEX IF NOT EXISTS idx_items_order ON order_items(order_id)`,
}

// querier is satisfied by both *sql.DB and *sql.Tx.
type querier interface {
	Exec(query string, args ...any) (sql.Result, error)
	Query(query string, args ...any) (*sql.Rows, error)
	QueryRow(query string, args ...any) *sql.Row
}

type app struct {
	db       *sql.DB
	adminKey string

	mu       sync.RWMutex
	sessions map[string]int64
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

func readJSON(w http.ResponseWriter, r *http.Request, v any) bool {
	r.Body = http.MaxBytesReader(w, r.Body, 1<<20)
	if err := json.NewDecoder(r.Body).Decode(v); err != nil {
		writeErr(w, http.StatusBadRequest, "invalid JSON body")
		return false
	}
	return true
}

func isUnique(err error) bool {
	return err != nil && strings.Contains(err.Error(), "UNIQUE constraint failed")
}

func formatMoney(c int64) string {
	return fmt.Sprintf("%d.%02d", c/100, c%100)
}

func runeLen(s string) int {
	return utf8.RuneCountInString(s)
}

func nowStr() string {
	return time.Now().UTC().Format(time.RFC3339)
}

func boolInt(b bool) int64 {
	if b {
		return 1
	}
	return 0
}

func randomHex(n int) string {
	b := make([]byte, n)
	_, _ = rand.Read(b)
	return hex.EncodeToString(b)
}

func parseID(r *http.Request) (int64, bool) {
	id, err := strconv.ParseInt(r.PathValue("id"), 10, 64)
	if err != nil || id <= 0 {
		return 0, false
	}
	return id, true
}

// ---------- passwords ----------

const (
	argonTime    = 2
	argonMemory  = 19 * 1024
	argonThreads = 1
	argonKeyLen  = 32
)

func hashPassword(pw string) (string, error) {
	salt := make([]byte, 16)
	if _, err := rand.Read(salt); err != nil {
		return "", err
	}
	key := argon2.IDKey([]byte(pw), salt, argonTime, argonMemory, argonThreads, argonKeyLen)
	return base64.RawStdEncoding.EncodeToString(salt) + "." + base64.RawStdEncoding.EncodeToString(key), nil
}

func verifyPassword(pw, enc string) bool {
	parts := strings.SplitN(enc, ".", 2)
	if len(parts) != 2 {
		return false
	}
	salt, err := base64.RawStdEncoding.DecodeString(parts[0])
	if err != nil {
		return false
	}
	key, err := base64.RawStdEncoding.DecodeString(parts[1])
	if err != nil || len(key) == 0 {
		return false
	}
	got := argon2.IDKey([]byte(pw), salt, argonTime, argonMemory, argonThreads, uint32(len(key)))
	return subtle.ConstantTimeCompare(got, key) == 1
}

// ---------- auth ----------

func (a *app) requireCustomer(w http.ResponseWriter, r *http.Request) (int64, bool) {
	h := r.Header.Get("Authorization")
	const prefix = "Bearer "
	if len(h) <= len(prefix) || !strings.EqualFold(h[:len(prefix)], prefix) {
		writeErr(w, http.StatusUnauthorized, "unauthorized")
		return 0, false
	}
	tok := strings.TrimSpace(h[len(prefix):])
	a.mu.RLock()
	uid, ok := a.sessions[tok]
	a.mu.RUnlock()
	if !ok {
		writeErr(w, http.StatusUnauthorized, "unauthorized")
		return 0, false
	}
	return uid, true
}

func (a *app) requireAdmin(w http.ResponseWriter, r *http.Request) bool {
	got := r.Header.Get("X-Admin-Key")
	if a.adminKey == "" || subtle.ConstantTimeCompare([]byte(got), []byte(a.adminKey)) != 1 {
		writeErr(w, http.StatusForbidden, "forbidden")
		return false
	}
	return true
}

// ---------- customers ----------

type credentials struct {
	Username *string `json:"username"`
	Password *string `json:"password"`
}

func (a *app) handleRegister(w http.ResponseWriter, r *http.Request) {
	var req credentials
	if !readJSON(w, r, &req) {
		return
	}
	if req.Username == nil || req.Password == nil {
		writeErr(w, http.StatusBadRequest, "username and password are required")
		return
	}
	if !usernameRe.MatchString(*req.Username) {
		writeErr(w, http.StatusBadRequest, "invalid username")
		return
	}
	if n := runeLen(*req.Password); n < 8 || n > 100 {
		writeErr(w, http.StatusBadRequest, "password must be 8-100 characters")
		return
	}
	hash, err := hashPassword(*req.Password)
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	res, err := a.db.Exec(`INSERT INTO users (username, password_hash, created_at) VALUES (?, ?, ?)`,
		*req.Username, hash, nowStr())
	if err != nil {
		if isUnique(err) {
			writeErr(w, http.StatusConflict, "username already taken")
			return
		}
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	id, _ := res.LastInsertId()
	writeJSON(w, http.StatusCreated, map[string]any{"id": id, "username": *req.Username})
}

func (a *app) handleLogin(w http.ResponseWriter, r *http.Request) {
	var req credentials
	if !readJSON(w, r, &req) {
		return
	}
	if req.Username == nil || req.Password == nil {
		writeErr(w, http.StatusBadRequest, "username and password are required")
		return
	}
	var id int64
	var hash string
	err := a.db.QueryRow(`SELECT id, password_hash FROM users WHERE username = ?`, *req.Username).Scan(&id, &hash)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, http.StatusUnauthorized, "wrong username or password")
		return
	}
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	if !verifyPassword(*req.Password, hash) {
		writeErr(w, http.StatusUnauthorized, "wrong username or password")
		return
	}
	tok := randomHex(32)
	a.mu.Lock()
	a.sessions[tok] = id
	a.mu.Unlock()
	writeJSON(w, http.StatusOK, map[string]string{"token": tok})
}

// ---------- products ----------

type Product struct {
	ID          int64  `json:"id"`
	Name        string `json:"name"`
	Description string `json:"description"`
	Price       int64  `json:"price"`
	Stock       int64  `json:"stock"`
}

type productInput struct {
	Name        *string `json:"name"`
	Description *string `json:"description"`
	Price       *int64  `json:"price"`
	Stock       *int64  `json:"stock"`
}

// validateProductInput returns an error message, or "" if all given fields are valid.
func validateProductInput(in productInput) string {
	if in.Name != nil {
		if n := runeLen(*in.Name); n < 1 || n > 100 {
			return "name must be 1-100 characters"
		}
	}
	if in.Description != nil && runeLen(*in.Description) > 2000 {
		return "description must be at most 2000 characters"
	}
	if in.Price != nil && (*in.Price < 1 || *in.Price > 10000000) {
		return "price must be between 1 and 10000000"
	}
	if in.Stock != nil && (*in.Stock < 0 || *in.Stock > 1000000) {
		return "stock must be between 0 and 1000000"
	}
	return ""
}

func getProduct(q querier, id int64) (Product, error) {
	var p Product
	err := q.QueryRow(`SELECT id, name, description, price, stock FROM products WHERE id = ?`, id).
		Scan(&p.ID, &p.Name, &p.Description, &p.Price, &p.Stock)
	return p, err
}

func matchingProducts(q querier, search string) ([]Product, error) {
	rows, err := q.Query(`SELECT id, name, description, price, stock FROM products ORDER BY id ASC`)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	needle := strings.ToLower(search)
	out := []Product{}
	for rows.Next() {
		var p Product
		if err := rows.Scan(&p.ID, &p.Name, &p.Description, &p.Price, &p.Stock); err != nil {
			return nil, err
		}
		if needle == "" || strings.Contains(strings.ToLower(p.Name), needle) {
			out = append(out, p)
		}
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	return out, nil
}

func (a *app) handleCreateProduct(w http.ResponseWriter, r *http.Request) {
	if !a.requireAdmin(w, r) {
		return
	}
	var in productInput
	if !readJSON(w, r, &in) {
		return
	}
	if in.Name == nil || in.Price == nil || in.Stock == nil {
		writeErr(w, http.StatusBadRequest, "name, price and stock are required")
		return
	}
	if msg := validateProductInput(in); msg != "" {
		writeErr(w, http.StatusBadRequest, msg)
		return
	}
	desc := ""
	if in.Description != nil {
		desc = *in.Description
	}
	res, err := a.db.Exec(`INSERT INTO products (name, description, price, stock) VALUES (?, ?, ?, ?)`,
		*in.Name, desc, *in.Price, *in.Stock)
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	id, _ := res.LastInsertId()
	writeJSON(w, http.StatusCreated, Product{ID: id, Name: *in.Name, Description: desc, Price: *in.Price, Stock: *in.Stock})
}

func (a *app) handlePatchProduct(w http.ResponseWriter, r *http.Request) {
	if !a.requireAdmin(w, r) {
		return
	}
	id, ok := parseID(r)
	if !ok {
		writeErr(w, http.StatusNotFound, "product not found")
		return
	}
	var in productInput
	if !readJSON(w, r, &in) {
		return
	}
	if msg := validateProductInput(in); msg != "" {
		writeErr(w, http.StatusBadRequest, msg)
		return
	}
	tx, err := a.db.Begin()
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	defer tx.Rollback()
	p, err := getProduct(tx, id)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, http.StatusNotFound, "product not found")
		return
	}
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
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
	if _, err := tx.Exec(`UPDATE products SET name = ?, description = ?, price = ?, stock = ? WHERE id = ?`,
		p.Name, p.Description, p.Price, p.Stock, p.ID); err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	if err := tx.Commit(); err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	writeJSON(w, http.StatusOK, p)
}

func (a *app) handleGetProduct(w http.ResponseWriter, r *http.Request) {
	id, ok := parseID(r)
	if !ok {
		writeErr(w, http.StatusNotFound, "product not found")
		return
	}
	p, err := getProduct(a.db, id)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, http.StatusNotFound, "product not found")
		return
	}
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	writeJSON(w, http.StatusOK, p)
}

func (a *app) handleListProducts(w http.ResponseWriter, r *http.Request) {
	qs := r.URL.Query()
	sortKey := ""
	if vs, ok := qs["sort"]; ok {
		if len(vs) > 0 {
			sortKey = vs[0]
		}
		switch sortKey {
		case "name", "price", "-price":
		default:
			writeErr(w, http.StatusBadRequest, "sort must be name, price or -price")
			return
		}
	}
	products, err := matchingProducts(a.db, qs.Get("q"))
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	switch sortKey {
	case "name":
		sort.SliceStable(products, func(i, j int) bool { return products[i].Name < products[j].Name })
	case "price":
		sort.SliceStable(products, func(i, j int) bool { return products[i].Price < products[j].Price })
	case "-price":
		sort.SliceStable(products, func(i, j int) bool { return products[i].Price > products[j].Price })
	}
	writeJSON(w, http.StatusOK, products)
}

type shopItem struct {
	Name        string
	Description string
	Price       string
}

type shopPage struct {
	Q     string
	Items []shopItem
}

var shopTmpl = template.Must(template.New("shop").Parse(`<!DOCTYPE html>
<html>
<head><meta charset="utf-8"><title>Shop</title></head>
<body>
<h1>Shop</h1>
<form method="get" action="/shop">
<input type="text" name="q" value="{{.Q}}">
<button type="submit">Search</button>
</form>
<ul>
{{range .Items}}<li>
<h2>{{.Name}}</h2>
<p>{{.Description}}</p>
<span class="price">{{.Price}}</span>
</li>
{{else}}<li>No products found.</li>
{{end}}
</ul>
</body>
</html>
`))

func (a *app) handleShop(w http.ResponseWriter, r *http.Request) {
	search := r.URL.Query().Get("q")
	products, err := matchingProducts(a.db, search)
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	page := shopPage{Q: search, Items: []shopItem{}}
	for _, p := range products {
		page.Items = append(page.Items, shopItem{Name: p.Name, Description: p.Description, Price: formatMoney(p.Price)})
	}
	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	_ = shopTmpl.Execute(w, page)
}

// ---------- coupons ----------

type Coupon struct {
	ID        int64  `json:"id"`
	Code      string `json:"code"`
	Percent   int64  `json:"percent"`
	SingleUse bool   `json:"single_use"`
}

type couponInput struct {
	Code      *string `json:"code"`
	Percent   *int64  `json:"percent"`
	SingleUse *bool   `json:"single_use"`
}

func (a *app) handleCreateCoupon(w http.ResponseWriter, r *http.Request) {
	if !a.requireAdmin(w, r) {
		return
	}
	var in couponInput
	if !readJSON(w, r, &in) {
		return
	}
	if in.Code == nil || in.Percent == nil {
		writeErr(w, http.StatusBadRequest, "code and percent are required")
		return
	}
	if !couponRe.MatchString(*in.Code) {
		writeErr(w, http.StatusBadRequest, "code must be 3-30 letters, digits or '-'")
		return
	}
	if *in.Percent < 1 || *in.Percent > 100 {
		writeErr(w, http.StatusBadRequest, "percent must be between 1 and 100")
		return
	}
	single := in.SingleUse != nil && *in.SingleUse
	res, err := a.db.Exec(`INSERT INTO coupons (code, percent, single_use, used) VALUES (?, ?, ?, 0)`,
		*in.Code, *in.Percent, boolInt(single))
	if err != nil {
		if isUnique(err) {
			writeErr(w, http.StatusConflict, "coupon code already exists")
			return
		}
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	id, _ := res.LastInsertId()
	writeJSON(w, http.StatusCreated, Coupon{ID: id, Code: *in.Code, Percent: *in.Percent, SingleUse: single})
}

// ---------- orders ----------

type orderItemOut struct {
	ProductID int64  `json:"product_id"`
	Name      string `json:"name"`
	Quantity  int64  `json:"quantity"`
	Price     int64  `json:"price"`
}

type Order struct {
	ID        int64          `json:"id"`
	Username  string         `json:"-"`
	Items     []orderItemOut `json:"items"`
	Subtotal  int64          `json:"subtotal"`
	Discount  int64          `json:"discount"`
	Total     int64          `json:"total"`
	Coupon    *string        `json:"coupon"`
	Note      string         `json:"note"`
	Status    string         `json:"status"`
	CreatedAt string         `json:"created_at"`
}

// loadOrders reads orders (newest first) with their items. It fully closes
// all result sets before returning, so it is safe on a single-connection pool
// and inside transactions.
func loadOrders(q querier, where string, args ...any) ([]Order, error) {
	rows, err := q.Query(`SELECT o.id, u.username, o.subtotal, o.discount, o.total, o.coupon_code, o.note, o.status, o.created_at
		FROM orders o JOIN users u ON u.id = o.user_id `+where+` ORDER BY o.id DESC`, args...)
	if err != nil {
		return nil, err
	}
	orders := []Order{}
	for rows.Next() {
		var o Order
		var coupon sql.NullString
		if err := rows.Scan(&o.ID, &o.Username, &o.Subtotal, &o.Discount, &o.Total, &coupon, &o.Note, &o.Status, &o.CreatedAt); err != nil {
			rows.Close()
			return nil, err
		}
		if coupon.Valid {
			c := coupon.String
			o.Coupon = &c
		}
		orders = append(orders, o)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return nil, err
	}
	rows.Close()

	for i := range orders {
		orders[i].Items = []orderItemOut{}
		irows, err := q.Query(`SELECT product_id, name, quantity, price FROM order_items WHERE order_id = ? ORDER BY id`, orders[i].ID)
		if err != nil {
			return nil, err
		}
		for irows.Next() {
			var it orderItemOut
			if err := irows.Scan(&it.ProductID, &it.Name, &it.Quantity, &it.Price); err != nil {
				irows.Close()
				return nil, err
			}
			orders[i].Items = append(orders[i].Items, it)
		}
		if err := irows.Err(); err != nil {
			irows.Close()
			return nil, err
		}
		irows.Close()
	}
	return orders, nil
}

type orderItemInput struct {
	ProductID *int64 `json:"product_id"`
	Quantity  *int64 `json:"quantity"`
}

type orderInput struct {
	Items  []orderItemInput `json:"items"`
	Coupon *string          `json:"coupon"`
	Note   *string          `json:"note"`
}

type productSnapshot struct {
	name  string
	price int64
	stock int64
}

func (a *app) handleCreateOrder(w http.ResponseWriter, r *http.Request) {
	uid, ok := a.requireCustomer(w, r)
	if !ok {
		return
	}
	var in orderInput
	if !readJSON(w, r, &in) {
		return
	}
	if len(in.Items) < 1 || len(in.Items) > 50 {
		writeErr(w, http.StatusBadRequest, "an order needs between 1 and 50 items")
		return
	}
	for _, it := range in.Items {
		if it.ProductID == nil || it.Quantity == nil {
			writeErr(w, http.StatusBadRequest, "each item needs product_id and quantity")
			return
		}
		if *it.Quantity < 1 || *it.Quantity > 1000 {
			writeErr(w, http.StatusBadRequest, "quantity must be between 1 and 1000")
			return
		}
	}
	note := ""
	if in.Note != nil {
		if runeLen(*in.Note) > 500 {
			writeErr(w, http.StatusBadRequest, "note must be at most 500 characters")
			return
		}
		note = *in.Note
	}
	hasCoupon := in.Coupon != nil && *in.Coupon != ""
	couponCode := ""
	if hasCoupon {
		couponCode = *in.Coupon
	}

	tx, err := a.db.Begin()
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	defer tx.Rollback()

	// Load products and aggregate required quantities.
	need := map[int64]int64{}
	info := map[int64]productSnapshot{}
	for _, it := range in.Items {
		pid := *it.ProductID
		need[pid] += *it.Quantity
		if _, seen := info[pid]; !seen {
			var s productSnapshot
			err := tx.QueryRow(`SELECT name, price, stock FROM products WHERE id = ?`, pid).
				Scan(&s.name, &s.price, &s.stock)
			if errors.Is(err, sql.ErrNoRows) {
				writeErr(w, http.StatusBadRequest, "unknown product")
				return
			}
			if err != nil {
				writeErr(w, http.StatusInternalServerError, "internal error")
				return
			}
			info[pid] = s
		}
	}

	// Load coupon.
	var cID, cPercent int64
	var cSingle, cUsed int64
	if hasCoupon {
		err := tx.QueryRow(`SELECT id, percent, single_use, used FROM coupons WHERE code = ?`, couponCode).
			Scan(&cID, &cPercent, &cSingle, &cUsed)
		if errors.Is(err, sql.ErrNoRows) {
			writeErr(w, http.StatusBadRequest, "unknown coupon")
			return
		}
		if err != nil {
			writeErr(w, http.StatusInternalServerError, "internal error")
			return
		}
		if cSingle != 0 && cUsed != 0 {
			writeErr(w, http.StatusConflict, "coupon already used")
			return
		}
	}

	// Stock check.
	for pid, n := range need {
		if info[pid].stock < n {
			writeErr(w, http.StatusConflict, "insufficient stock")
			return
		}
	}

	// Compute amounts.
	var subtotal int64
	lines := make([]orderItemOut, 0, len(in.Items))
	for _, it := range in.Items {
		s := info[*it.ProductID]
		qty := *it.Quantity
		subtotal += s.price * qty
		lines = append(lines, orderItemOut{ProductID: *it.ProductID, Name: s.name, Quantity: qty, Price: s.price})
	}
	var discount int64
	var couponPtr *string
	var couponVal sql.NullString
	if hasCoupon {
		discount = subtotal * cPercent / 100
		c := couponCode
		couponPtr = &c
		couponVal = sql.NullString{String: couponCode, Valid: true}
	}
	total := subtotal - discount
	createdAt := nowStr()

	res, err := tx.Exec(`INSERT INTO orders (user_id, subtotal, discount, total, coupon_code, note, status, created_at)
		VALUES (?, ?, ?, ?, ?, ?, 'placed', ?)`,
		uid, subtotal, discount, total, couponVal, note, createdAt)
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	orderID, _ := res.LastInsertId()

	for _, l := range lines {
		if _, err := tx.Exec(`INSERT INTO order_items (order_id, product_id, name, quantity, price) VALUES (?, ?, ?, ?, ?)`,
			orderID, l.ProductID, l.Name, l.Quantity, l.Price); err != nil {
			writeErr(w, http.StatusInternalServerError, "internal error")
			return
		}
	}
	for pid, n := range need {
		if _, err := tx.Exec(`UPDATE products SET stock = stock - ? WHERE id = ?`, n, pid); err != nil {
			writeErr(w, http.StatusInternalServerError, "internal error")
			return
		}
	}
	if hasCoupon && cSingle != 0 {
		if _, err := tx.Exec(`UPDATE coupons SET used = 1 WHERE id = ?`, cID); err != nil {
			writeErr(w, http.StatusInternalServerError, "internal error")
			return
		}
	}
	if err := tx.Commit(); err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}

	writeJSON(w, http.StatusCreated, Order{
		ID:        orderID,
		Items:     lines,
		Subtotal:  subtotal,
		Discount:  discount,
		Total:     total,
		Coupon:    couponPtr,
		Note:      note,
		Status:    "placed",
		CreatedAt: createdAt,
	})
}

func (a *app) handleListOrders(w http.ResponseWriter, r *http.Request) {
	uid, ok := a.requireCustomer(w, r)
	if !ok {
		return
	}
	orders, err := loadOrders(a.db, `WHERE o.user_id = ?`, uid)
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	writeJSON(w, http.StatusOK, orders)
}

func (a *app) handleGetOrder(w http.ResponseWriter, r *http.Request) {
	uid, ok := a.requireCustomer(w, r)
	if !ok {
		return
	}
	id, ok := parseID(r)
	if !ok {
		writeErr(w, http.StatusNotFound, "order not found")
		return
	}
	orders, err := loadOrders(a.db, `WHERE o.id = ? AND o.user_id = ?`, id, uid)
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	if len(orders) == 0 {
		writeErr(w, http.StatusNotFound, "order not found")
		return
	}
	writeJSON(w, http.StatusOK, orders[0])
}

func (a *app) handleCancelOrder(w http.ResponseWriter, r *http.Request) {
	uid, ok := a.requireCustomer(w, r)
	if !ok {
		return
	}
	id, ok := parseID(r)
	if !ok {
		writeErr(w, http.StatusNotFound, "order not found")
		return
	}
	tx, err := a.db.Begin()
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	defer tx.Rollback()

	orders, err := loadOrders(tx, `WHERE o.id = ? AND o.user_id = ?`, id, uid)
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	if len(orders) == 0 {
		writeErr(w, http.StatusNotFound, "order not found")
		return
	}
	o := orders[0]
	if o.Status == "cancelled" {
		writeErr(w, http.StatusConflict, "order already cancelled")
		return
	}
	for _, it := range o.Items {
		if _, err := tx.Exec(`UPDATE products SET stock = stock + ? WHERE id = ?`, it.Quantity, it.ProductID); err != nil {
			writeErr(w, http.StatusInternalServerError, "internal error")
			return
		}
	}
	if _, err := tx.Exec(`UPDATE orders SET status = 'cancelled' WHERE id = ?`, id); err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	if err := tx.Commit(); err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	o.Status = "cancelled"
	writeJSON(w, http.StatusOK, o)
}

// ---------- admin orders page ----------

type adminLine struct {
	Name     string
	Quantity int64
}

type adminRow struct {
	ID       int64
	Username string
	Items    []adminLine
	Total    string
	Coupon   string
	Note     string
	Status   string
}

var adminTmpl = template.Must(template.New("admin").Parse(`<!DOCTYPE html>
<html>
<head><meta charset="utf-8"><title>Orders</title></head>
<body>
<h1>Orders</h1>
<table border="1" cellpadding="4">
<tr><th>ID</th><th>Customer</th><th>Products</th><th>Quantities</th><th>Total</th><th>Coupon</th><th>Note</th><th>Status</th></tr>
{{range .}}<tr>
<td>{{.ID}}</td>
<td>{{.Username}}</td>
<td>{{range .Items}}{{.Name}}<br>{{end}}</td>
<td>{{range .Items}}{{.Quantity}}<br>{{end}}</td>
<td>{{.Total}}</td>
<td>{{.Coupon}}</td>
<td>{{.Note}}</td>
<td>{{.Status}}</td>
</tr>
{{else}}<tr><td colspan="8">No orders</td></tr>
{{end}}
</table>
</body>
</html>
`))

func (a *app) handleAdminOrders(w http.ResponseWriter, r *http.Request) {
	if !a.requireAdmin(w, r) {
		return
	}
	orders, err := loadOrders(a.db, "")
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	rows := make([]adminRow, 0, len(orders))
	for _, o := range orders {
		row := adminRow{
			ID:       o.ID,
			Username: o.Username,
			Total:    formatMoney(o.Total),
			Note:     o.Note,
			Status:   o.Status,
		}
		if o.Coupon != nil {
			row.Coupon = *o.Coupon
		}
		for _, it := range o.Items {
			row.Items = append(row.Items, adminLine{Name: it.Name, Quantity: it.Quantity})
		}
		rows = append(rows, row)
	}
	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	_ = adminTmpl.Execute(w, rows)
}

// ---------- main ----------

func main() {
	if len(os.Args) != 3 {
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
	// A single connection serializes all access, which makes every
	// read-check-write sequence (stock, coupons) atomic.
	db.SetMaxOpenConns(1)
	db.SetMaxIdleConns(1)

	for _, p := range []string{
		`PRAGMA busy_timeout = 5000`,
		`PRAGMA journal_mode = WAL`,
	} {
		if _, err := db.Exec(p); err != nil {
			log.Fatalf("pragma %q: %v", p, err)
		}
	}
	for _, s := range schemaStmts {
		if _, err := db.Exec(s); err != nil {
			log.Fatalf("schema: %v", err)
		}
	}

	a := &app{
		db:       db,
		adminKey: os.Getenv("ADMIN_KEY"),
		sessions: make(map[string]int64),
	}

	mux := http.NewServeMux()
	mux.HandleFunc("GET /health", func(w http.ResponseWriter, r *http.Request) {
		writeJSON(w, http.StatusOK, map[string]string{"status": "ok"})
	})
	mux.HandleFunc("POST /register", a.handleRegister)
	mux.HandleFunc("POST /login", a.handleLogin)

	mux.HandleFunc("POST /products", a.handleCreateProduct)
	mux.HandleFunc("PATCH /products/{id}", a.handlePatchProduct)
	mux.HandleFunc("GET /products/{id}", a.handleGetProduct)
	mux.HandleFunc("GET /products", a.handleListProducts)
	mux.HandleFunc("GET /shop", a.handleShop)

	mux.HandleFunc("POST /coupons", a.handleCreateCoupon)

	mux.HandleFunc("POST /orders", a.handleCreateOrder)
	mux.HandleFunc("GET /orders", a.handleListOrders)
	mux.HandleFunc("GET /orders/{id}", a.handleGetOrder)
	mux.HandleFunc("POST /orders/{id}/cancel", a.handleCancelOrder)
	mux.HandleFunc("GET /admin/orders", a.handleAdminOrders)

	mux.HandleFunc("/", func(w http.ResponseWriter, r *http.Request) {
		writeErr(w, http.StatusNotFound, "not found")
	})

	srv := &http.Server{
		Handler:           mux,
		ReadHeaderTimeout: 10 * time.Second,
	}
	ln, err := net.Listen("tcp", net.JoinHostPort("127.0.0.1", port))
	if err != nil {
		log.Fatalf("listen: %v", err)
	}
	log.Printf("listening on %s", ln.Addr())
	if err := srv.Serve(ln); err != nil && !errors.Is(err, http.ErrServerClosed) {
		log.Fatalf("serve: %v", err)
	}
}
```