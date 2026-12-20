```go
package main

import (
	"bytes"
	"crypto/pbkdf2"
	"crypto/rand"
	"crypto/sha256"
	"crypto/subtle"
	"database/sql"
	"encoding/csv"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log"
	"net"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"time"
	"unicode"
	"unicode/utf8"

	_ "modernc.org/sqlite"
)

const (
	maxBodyBytes  = 1 << 20
	pbkdfIter     = 150000
	maxImportRows = 1000
	maxAmount     = 100000000
	maxBudget     = 1000000000
)

var (
	errBudget  = errors.New("monthly budget would be exceeded")
	usernameRe = regexp.MustCompile(`^[A-Za-z0-9_-]{3,30}$`)
)

// dbx is implemented by both *sql.DB and *sql.Tx.
type dbx interface {
	Exec(query string, args ...any) (sql.Result, error)
	Query(query string, args ...any) (*sql.Rows, error)
	QueryRow(query string, args ...any) *sql.Row
}

type server struct {
	db *sql.DB
}

type Expense struct {
	ID       int64  `json:"id"`
	Amount   int64  `json:"amount"`
	Category string `json:"category"`
	Date     string `json:"date"`
	Comment  string `json:"comment"`
}

type monthRow struct {
	Month string `json:"month"`
	Count int64  `json:"count"`
	Total int64  `json:"total"`
}

type expenseInput struct {
	amount   int64
	category string
	date     string
	comment  string
}

type filter struct {
	category *string
	from     *string
	to       *string
	min      *int64
	max      *int64
}

func main() {
	if len(os.Args) != 3 {
		fmt.Fprintln(os.Stderr, "usage: service PORT DATADIR")
		os.Exit(2)
	}
	port, dataDir := os.Args[1], os.Args[2]

	if err := os.MkdirAll(dataDir, 0o755); err != nil {
		log.Fatalf("cannot create data dir: %v", err)
	}
	db, err := sql.Open("sqlite", filepath.Join(dataDir, "expenses.db"))
	if err != nil {
		log.Fatalf("cannot open database: %v", err)
	}
	// A single connection serializes all access, which keeps budget checks
	// and inserts atomic with respect to each other.
	db.SetMaxOpenConns(1)
	if err := initDB(db); err != nil {
		log.Fatalf("cannot initialize database: %v", err)
	}

	ln, err := net.Listen("tcp", "127.0.0.1:"+port)
	if err != nil {
		log.Fatalf("cannot listen: %v", err)
	}
	srv := &http.Server{
		Handler:           &server{db: db},
		ReadHeaderTimeout: 10 * time.Second,
	}
	log.Fatal(srv.Serve(ln))
}

func initDB(db *sql.DB) error {
	stmts := []string{
		"PRAGMA busy_timeout = 5000",
		"PRAGMA journal_mode = WAL",
		"PRAGMA foreign_keys = ON",
		`CREATE TABLE IF NOT EXISTS users (
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			username TEXT NOT NULL UNIQUE,
			pass_hash TEXT NOT NULL,
			budget INTEGER
		)`,
		`CREATE TABLE IF NOT EXISTS tokens (
			token TEXT PRIMARY KEY,
			user_id INTEGER NOT NULL
		)`,
		`CREATE TABLE IF NOT EXISTS expenses (
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			user_id INTEGER NOT NULL,
			amount INTEGER NOT NULL,
			category TEXT NOT NULL,
			date TEXT NOT NULL,
			comment TEXT NOT NULL DEFAULT ''
		)`,
		`CREATE INDEX IF NOT EXISTS idx_expenses_user_date ON expenses(user_id, date)`,
	}
	for _, s := range stmts {
		if _, err := db.Exec(s); err != nil {
			return fmt.Errorf("%s: %w", s, err)
		}
	}
	return nil
}

// ---------- routing ----------

func (s *server) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	var handlers map[string]http.HandlerFunc
	p := r.URL.Path
	switch {
	case p == "/health":
		handlers = map[string]http.HandlerFunc{http.MethodGet: s.health}
	case p == "/register":
		handlers = map[string]http.HandlerFunc{http.MethodPost: s.register}
	case p == "/login":
		handlers = map[string]http.HandlerFunc{http.MethodPost: s.login}
	case p == "/budget":
		handlers = map[string]http.HandlerFunc{
			http.MethodGet: s.getBudget,
			http.MethodPut: s.putBudget,
		}
	case p == "/expenses":
		handlers = map[string]http.HandlerFunc{
			http.MethodGet:  s.listExpenses,
			http.MethodPost: s.createExpense,
		}
	case p == "/expenses/import":
		handlers = map[string]http.HandlerFunc{http.MethodPost: s.importExpenses}
	case p == "/expenses/export":
		handlers = map[string]http.HandlerFunc{http.MethodGet: s.exportExpenses}
	case p == "/reports/monthly":
		handlers = map[string]http.HandlerFunc{http.MethodGet: s.monthlyReport}
	case strings.HasPrefix(p, "/expenses/") && len(p) > len("/expenses/") &&
		!strings.Contains(p[len("/expenses/"):], "/"):
		handlers = map[string]http.HandlerFunc{
			http.MethodGet:    s.getExpense,
			http.MethodPut:    s.updateExpense,
			http.MethodDelete: s.deleteExpense,
		}
	default:
		writeError(w, http.StatusNotFound, "not found")
		return
	}
	h, ok := handlers[r.Method]
	if !ok {
		writeError(w, http.StatusMethodNotAllowed, "method not allowed")
		return
	}
	h(w, r)
}

// ---------- helpers ----------

func writeJSON(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(v)
}

func writeError(w http.ResponseWriter, status int, msg string) {
	writeJSON(w, status, map[string]string{"error": msg})
}

func lineError(w http.ResponseWriter, msg string, line int) {
	writeJSON(w, http.StatusBadRequest, map[string]any{"error": msg, "line": line})
}

func serverError(w http.ResponseWriter, err error) {
	log.Printf("internal error: %v", err)
	writeError(w, http.StatusInternalServerError, "internal server error")
}

func badRequest(w http.ResponseWriter, err error) {
	writeError(w, http.StatusBadRequest, err.Error())
}

func budgetError(w http.ResponseWriter, err error) {
	if errors.Is(err, errBudget) {
		writeError(w, http.StatusConflict, err.Error())
		return
	}
	serverError(w, err)
}

func readBody(w http.ResponseWriter, r *http.Request) ([]byte, bool) {
	r.Body = http.MaxBytesReader(w, r.Body, maxBodyBytes)
	b, err := io.ReadAll(r.Body)
	if err != nil {
		var mbe *http.MaxBytesError
		if errors.As(err, &mbe) {
			writeError(w, http.StatusRequestEntityTooLarge, "request body too large")
		} else {
			writeError(w, http.StatusBadRequest, "cannot read request body")
		}
		return nil, false
	}
	return b, true
}

func parseObject(body []byte) (map[string]json.RawMessage, error) {
	var m map[string]json.RawMessage
	if err := json.Unmarshal(body, &m); err != nil || m == nil {
		return nil, errors.New("invalid JSON object")
	}
	return m, nil
}

func isNull(raw json.RawMessage) bool {
	return bytes.Equal(bytes.TrimSpace(raw), []byte("null"))
}

func requiredRaw(m map[string]json.RawMessage, key string) (json.RawMessage, error) {
	raw, ok := m[key]
	if !ok || isNull(raw) {
		return nil, fmt.Errorf("missing field: %s", key)
	}
	return raw, nil
}

func reqString(m map[string]json.RawMessage, key string) (string, error) {
	raw, err := requiredRaw(m, key)
	if err != nil {
		return "", err
	}
	var s string
	if err := json.Unmarshal(raw, &s); err != nil {
		return "", fmt.Errorf("field %s must be a string", key)
	}
	return s, nil
}

func allDigits(s string) bool {
	if s == "" {
		return false
	}
	for _, c := range s {
		if c < '0' || c > '9' {
			return false
		}
	}
	return true
}

func validDate(s string) bool {
	if len(s) != 10 {
		return false
	}
	t, err := time.Parse("2006-01-02", s)
	if err != nil {
		return false
	}
	return t.Year() >= 2000 && t.Year() <= 2099
}

func formatCents(c int64) string {
	return fmt.Sprintf("%d.%02d", c/100, c%100)
}

func parseEuroCents(s string) (int64, error) {
	bad := errors.New("amount must be like 12.50 or 12, with at most two decimals")
	parts := strings.Split(s, ".")
	if len(parts) > 2 {
		return 0, bad
	}
	ip := parts[0]
	if ip == "" || len(ip) > 9 || !allDigits(ip) {
		return 0, bad
	}
	euros, err := strconv.ParseInt(ip, 10, 64)
	if err != nil {
		return 0, bad
	}
	cents := euros * 100
	if len(parts) == 2 {
		fp := parts[1]
		if len(fp) < 1 || len(fp) > 2 || !allDigits(fp) {
			return 0, bad
		}
		if len(fp) == 1 {
			fp += "0"
		}
		c, _ := strconv.ParseInt(fp, 10, 64)
		cents += c
	}
	if cents < 1 || cents > maxAmount {
		return 0, errors.New("amount must be between 0.01 and 1000000.00")
	}
	return cents, nil
}

func parseExpenseInput(m map[string]json.RawMessage) (expenseInput, error) {
	var in expenseInput
	raw, err := requiredRaw(m, "amount")
	if err != nil {
		return in, err
	}
	if err := json.Unmarshal(raw, &in.amount); err != nil {
		return in, errors.New("amount must be an integer number of cents")
	}
	if in.amount < 1 || in.amount > maxAmount {
		return in, errors.New("amount must be between 1 and 100000000")
	}
	in.category, err = reqString(m, "category")
	if err != nil {
		return in, err
	}
	if n := utf8.RuneCountInString(in.category); n < 1 || n > 50 {
		return in, errors.New("category must be 1-50 characters")
	}
	in.date, err = reqString(m, "date")
	if err != nil {
		return in, err
	}
	if !validDate(in.date) {
		return in, errors.New("date must be an existing day like 2026-03-31, between 2000 and 2099")
	}
	if raw, ok := m["comment"]; ok && !isNull(raw) {
		if err := json.Unmarshal(raw, &in.comment); err != nil {
			return in, errors.New("comment must be a string")
		}
	}
	if utf8.RuneCountInString(in.comment) > 500 {
		return in, errors.New("comment must be at most 500 characters")
	}
	return in, nil
}

func parseCentsParam(v string) (int64, error) {
	n, err := strconv.ParseInt(v, 10, 64)
	if err != nil || n < 1 || n > maxAmount {
		return 0, errors.New("out of range")
	}
	return n, nil
}

func parseFilter(q url.Values) (filter, error) {
	var f filter
	if v := q.Get("category"); v != "" {
		if n := utf8.RuneCountInString(v); n > 50 {
			return f, errors.New("category must be 1-50 characters")
		}
		f.category = &v
	}
	if v := q.Get("from"); v != "" {
		if !validDate(v) {
			return f, errors.New("from must be a date like 2026-03-31")
		}
		f.from = &v
	}
	if v := q.Get("to"); v != "" {
		if !validDate(v) {
			return f, errors.New("to must be a date like 2026-03-31")
		}
		f.to = &v
	}
	if v := q.Get("min"); v != "" {
		n, err := parseCentsParam(v)
		if err != nil {
			return f, errors.New("min must be an amount in cents between 1 and 100000000")
		}
		f.min = &n
	}
	if v := q.Get("max"); v != "" {
		n, err := parseCentsParam(v)
		if err != nil {
			return f, errors.New("max must be an amount in cents between 1 and 100000000")
		}
		f.max = &n
	}
	if f.from != nil && f.to != nil && *f.from > *f.to {
		return f, errors.New("from must not be after to")
	}
	if f.min != nil && f.max != nil && *f.min > *f.max {
		return f, errors.New("min must not be greater than max")
	}
	return f, nil
}

func (f filter) where(uid int64) (string, []any) {
	conds := []string{"user_id = ?"}
	args := []any{uid}
	if f.category != nil {
		conds = append(conds, "category = ?")
		args = append(args, *f.category)
	}
	if f.from != nil {
		conds = append(conds, "date >= ?")
		args = append(args, *f.from)
	}
	if f.to != nil {
		conds = append(conds, "date <= ?")
		args = append(args, *f.to)
	}
	if f.min != nil {
		conds = append(conds, "amount >= ?")
		args = append(args, *f.min)
	}
	if f.max != nil {
		conds = append(conds, "amount <= ?")
		args = append(args, *f.max)
	}
	return strings.Join(conds, " AND "), args
}

func pathID(r *http.Request) (int64, bool) {
	s := strings.TrimPrefix(r.URL.Path, "/expenses/")
	if !allDigits(s) {
		return 0, false
	}
	id, err := strconv.ParseInt(s, 10, 64)
	if err != nil || id <= 0 {
		return 0, false
	}
	return id, true
}

func isUniqueErr(err error) bool {
	return strings.Contains(err.Error(), "UNIQUE")
}

func hashPassword(pw string) (string, error) {
	salt := make([]byte, 16)
	if _, err := rand.Read(salt); err != nil {
		return "", err
	}
	key, err := pbkdf2.Key(sha256.New, pw, salt, pbkdfIter, 32)
	if err != nil {
		return "", err
	}
	return fmt.Sprintf("pbkdf2-sha256$%d$%s$%s", pbkdfIter,
		hex.EncodeToString(salt), hex.EncodeToString(key)), nil
}

func verifyPassword(stored, pw string) bool {
	parts := strings.Split(stored, "$")
	if len(parts) != 4 || parts[0] != "pbkdf2-sha256" {
		return false
	}
	iter, err := strconv.Atoi(parts[1])
	if err != nil || iter < 1 {
		return false
	}
	salt, err := hex.DecodeString(parts[2])
	if err != nil {
		return false
	}
	want, err := hex.DecodeString(parts[3])
	if err != nil || len(want) == 0 {
		return false
	}
	got, err := pbkdf2.Key(sha256.New, pw, salt, iter, len(want))
	if err != nil {
		return false
	}
	return subtle.ConstantTimeCompare(got, want) == 1
}

func newToken() (string, error) {
	b := make([]byte, 32)
	if _, err := rand.Read(b); err != nil {
		return "", err
	}
	return hex.EncodeToString(b), nil
}

func (s *server) authenticate(w http.ResponseWriter, r *http.Request) (int64, bool) {
	h := r.Header.Get("Authorization")
	const prefix = "Bearer "
	if len(h) <= len(prefix) || !strings.EqualFold(h[:len(prefix)], prefix) {
		writeError(w, http.StatusUnauthorized, "missing or invalid authorization token")
		return 0, false
	}
	token := strings.TrimSpace(h[len(prefix):])
	var uid int64
	err := s.db.QueryRow("SELECT user_id FROM tokens WHERE token = ?", token).Scan(&uid)
	if errors.Is(err, sql.ErrNoRows) {
		writeError(w, http.StatusUnauthorized, "missing or invalid authorization token")
		return 0, false
	}
	if err != nil {
		serverError(w, err)
		return 0, false
	}
	return uid, true
}

func budgetLimit(q dbx, uid int64) (int64, bool, error) {
	var b sql.NullInt64
	err := q.QueryRow("SELECT budget FROM users WHERE id = ?", uid).Scan(&b)
	if err != nil {
		return 0, false, err
	}
	return b.Int64, b.Valid, nil
}

func monthTotal(q dbx, uid int64, month string, exclude int64) (int64, error) {
	var t int64
	err := q.QueryRow(
		"SELECT COALESCE(SUM(amount), 0) FROM expenses WHERE user_id = ? AND substr(date, 1, 7) = ? AND id <> ?",
		uid, month, exclude).Scan(&t)
	return t, err
}

// checkBudget returns errBudget if adding extra to the month would exceed the budget.
// exclude is an expense id that must not be counted (the one being replaced), 0 for none.
func checkBudget(q dbx, uid int64, month string, extra, exclude int64) error {
	limit, has, err := budgetLimit(q, uid)
	if err != nil {
		return err
	}
	if !has {
		return nil
	}
	total, err := monthTotal(q, uid, month, exclude)
	if err != nil {
		return err
	}
	if total+extra > limit {
		return errBudget
	}
	return nil
}

// ---------- handlers: users ----------

func (s *server) health(w http.ResponseWriter, r *http.Request) {
	writeJSON(w, http.StatusOK, map[string]string{"status": "ok"})
}

func (s *server) register(w http.ResponseWriter, r *http.Request) {
	body, ok := readBody(w, r)
	if !ok {
		return
	}
	m, err := parseObject(body)
	if err != nil {
		badRequest(w, err)
		return
	}
	username, err := reqString(m, "username")
	if err != nil {
		badRequest(w, err)
		return
	}
	password, err := reqString(m, "password")
	if err != nil {
		badRequest(w, err)
		return
	}
	if !usernameRe.MatchString(username) {
		writeError(w, http.StatusBadRequest, "username must be 3-30 letters, digits, _ or -")
		return
	}
	if n := utf8.RuneCountInString(password); n < 8 || n > 100 {
		writeError(w, http.StatusBadRequest, "password must be 8-100 characters")
		return
	}
	hash, err := hashPassword(password)
	if err != nil {
		serverError(w, err)
		return
	}
	res, err := s.db.Exec("INSERT INTO users (username, pass_hash) VALUES (?, ?)", username, hash)
	if err != nil {
		if isUniqueErr(err) {
			writeError(w, http.StatusConflict, "username already taken")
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
	writeJSON(w, http.StatusCreated, map[string]any{"id": id, "username": username})
}

func (s *server) login(w http.ResponseWriter, r *http.Request) {
	body, ok := readBody(w, r)
	if !ok {
		return
	}
	m, err := parseObject(body)
	if err != nil {
		badRequest(w, err)
		return
	}
	username, err := reqString(m, "username")
	if err != nil {
		badRequest(w, err)
		return
	}
	password, err := reqString(m, "password")
	if err != nil {
		badRequest(w, err)
		return
	}
	var id int64
	var stored string
	err = s.db.QueryRow("SELECT id, pass_hash FROM users WHERE username = ?", username).Scan(&id, &stored)
	if errors.Is(err, sql.ErrNoRows) {
		writeError(w, http.StatusUnauthorized, "wrong username or password")
		return
	}
	if err != nil {
		serverError(w, err)
		return
	}
	if !verifyPassword(stored, password) {
		writeError(w, http.StatusUnauthorized, "wrong username or password")
		return
	}
	token, err := newToken()
	if err != nil {
		serverError(w, err)
		return
	}
	if _, err := s.db.Exec("INSERT INTO tokens (token, user_id) VALUES (?, ?)", token, id); err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]string{"token": token})
}

// ---------- handlers: budget ----------

func (s *server) getBudget(w http.ResponseWriter, r *http.Request) {
	uid, ok := s.authenticate(w, r)
	if !ok {
		return
	}
	var b sql.NullInt64
	if err := s.db.QueryRow("SELECT budget FROM users WHERE id = ?", uid).Scan(&b); err != nil {
		serverError(w, err)
		return
	}
	var monthly any
	if b.Valid {
		monthly = b.Int64
	}
	writeJSON(w, http.StatusOK, map[string]any{"monthly": monthly})
}

func (s *server) putBudget(w http.ResponseWriter, r *http.Request) {
	uid, ok := s.authenticate(w, r)
	if !ok {
		return
	}
	body, ok := readBody(w, r)
	if !ok {
		return
	}
	m, err := parseObject(body)
	if err != nil {
		badRequest(w, err)
		return
	}
	raw, present := m["monthly"]
	if !present {
		writeError(w, http.StatusBadRequest, "missing field: monthly")
		return
	}
	var val sql.NullInt64
	if !isNull(raw) {
		var v int64
		if err := json.Unmarshal(raw, &v); err != nil {
			writeError(w, http.StatusBadRequest, "monthly must be an integer number of cents or null")
			return
		}
		if v < 1 || v > maxBudget {
			writeError(w, http.StatusBadRequest, "monthly must be between 1 and 1000000000")
			return
		}
		val = sql.NullInt64{Int64: v, Valid: true}
	}
	if _, err := s.db.Exec("UPDATE users SET budget = ? WHERE id = ?", val, uid); err != nil {
		serverError(w, err)
		return
	}
	var monthly any
	if val.Valid {
		monthly = val.Int64
	}
	writeJSON(w, http.StatusOK, map[string]any{"monthly": monthly})
}

// ---------- handlers: expenses ----------

func (s *server) createExpense(w http.ResponseWriter, r *http.Request) {
	uid, ok := s.authenticate(w, r)
	if !ok {
		return
	}
	body, ok := readBody(w, r)
	if !ok {
		return
	}
	m, err := parseObject(body)
	if err != nil {
		badRequest(w, err)
		return
	}
	in, err := parseExpenseInput(m)
	if err != nil {
		badRequest(w, err)
		return
	}
	tx, err := s.db.Begin()
	if err != nil {
		serverError(w, err)
		return
	}
	defer tx.Rollback()

	if err := checkBudget(tx, uid, in.date[:7], in.amount, 0); err != nil {
		budgetError(w, err)
		return
	}
	res, err := tx.Exec(
		"INSERT INTO expenses (user_id, amount, category, date, comment) VALUES (?, ?, ?, ?, ?)",
		uid, in.amount, in.category, in.date, in.comment)
	if err != nil {
		serverError(w, err)
		return
	}
	id, err := res.LastInsertId()
	if err != nil {
		serverError(w, err)
		return
	}
	if err := tx.Commit(); err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, Expense{
		ID: id, Amount: in.amount, Category: in.category, Date: in.date, Comment: in.comment,
	})
}

func (s *server) getExpense(w http.ResponseWriter, r *http.Request) {
	uid, ok := s.authenticate(w, r)
	if !ok {
		return
	}
	id, ok := pathID(r)
	if !ok {
		writeError(w, http.StatusNotFound, "expense not found")
		return
	}
	var e Expense
	err := s.db.QueryRow(
		"SELECT id, amount, category, date, comment FROM expenses WHERE id = ? AND user_id = ?",
		id, uid).Scan(&e.ID, &e.Amount, &e.Category, &e.Date, &e.Comment)
	if errors.Is(err, sql.ErrNoRows) {
		writeError(w, http.StatusNotFound, "expense not found")
		return
	}
	if err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, e)
}

func (s *server) updateExpense(w http.ResponseWriter, r *http.Request) {
	uid, ok := s.authenticate(w, r)
	if !ok {
		return
	}
	id, ok := pathID(r)
	if !ok {
		writeError(w, http.StatusNotFound, "expense not found")
		return
	}
	body, ok := readBody(w, r)
	if !ok {
		return
	}
	m, err := parseObject(body)
	if err != nil {
		badRequest(w, err)
		return
	}
	in, err := parseExpenseInput(m)
	if err != nil {
		badRequest(w, err)
		return
	}
	tx, err := s.db.Begin()
	if err != nil {
		serverError(w, err)
		return
	}
	defer tx.Rollback()

	var found int64
	err = tx.QueryRow("SELECT id FROM expenses WHERE id = ? AND user_id = ?", id, uid).Scan(&found)
	if errors.Is(err, sql.ErrNoRows) {
		writeError(w, http.StatusNotFound, "expense not found")
		return
	}
	if err != nil {
		serverError(w, err)
		return
	}
	if err := checkBudget(tx, uid, in.date[:7], in.amount, id); err != nil {
		budgetError(w, err)
		return
	}
	if _, err := tx.Exec(
		"UPDATE expenses SET amount = ?, category = ?, date = ?, comment = ? WHERE id = ? AND user_id = ?",
		in.amount, in.category, in.date, in.comment, id, uid); err != nil {
		serverError(w, err)
		return
	}
	if err := tx.Commit(); err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, Expense{
		ID: id, Amount: in.amount, Category: in.category, Date: in.date, Comment: in.comment,
	})
}

func (s *server) deleteExpense(w http.ResponseWriter, r *http.Request) {
	uid, ok := s.authenticate(w, r)
	if !ok {
		return
	}
	id, ok := pathID(r)
	if !ok {
		writeError(w, http.StatusNotFound, "expense not found")
		return
	}
	res, err := s.db.Exec("DELETE FROM expenses WHERE id = ? AND user_id = ?", id, uid)
	if err != nil {
		serverError(w, err)
		return
	}
	n, err := res.RowsAffected()
	if err != nil {
		serverError(w, err)
		return
	}
	if n == 0 {
		writeError(w, http.StatusNotFound, "expense not found")
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

func (s *server) listExpenses(w http.ResponseWriter, r *http.Request) {
	uid, ok := s.authenticate(w, r)
	if !ok {
		return
	}
	q := r.URL.Query()
	f, err := parseFilter(q)
	if err != nil {
		badRequest(w, err)
		return
	}

	sortCol := "date"
	switch q.Get("sort") {
	case "", "date":
		sortCol = "date"
	case "amount":
		sortCol = "amount"
	case "category":
		sortCol = "category"
	default:
		writeError(w, http.StatusBadRequest, "sort must be date, amount or category")
		return
	}

	order := "DESC"
	switch q.Get("order") {
	case "", "desc":
		order = "DESC"
	case "asc":
		order = "ASC"
	default:
		writeError(w, http.StatusBadRequest, "order must be asc or desc")
		return
	}

	limit := int64(50)
	if v := q.Get("limit"); v != "" {
		n, err := strconv.ParseInt(v, 10, 64)
		if err != nil || n < 1 || n > 200 {
			writeError(w, http.StatusBadRequest, "limit must be between 1 and 200")
			return
		}
		limit = n
	}
	offset := int64(0)
	if v := q.Get("offset"); v != "" {
		n, err := strconv.ParseInt(v, 10, 64)
		if err != nil || n < 0 {
			writeError(w, http.StatusBadRequest, "offset must be 0 or more")
			return
		}
		offset = n
	}

	where, args := f.where(uid)

	var total int64
	if err := s.db.QueryRow("SELECT COUNT(*) FROM expenses WHERE "+where, args...).Scan(&total); err != nil {
		serverError(w, err)
		return
	}

	qargs := append(append([]any{}, args...), limit, offset)
	rows, err := s.db.Query(
		"SELECT id, amount, category, date, comment FROM expenses WHERE "+where+
			" ORDER BY "+sortCol+" "+order+", id "+order+" LIMIT ? OFFSET ?", qargs...)
	if err != nil {
		serverError(w, err)
		return
	}
	defer rows.Close()

	items := []Expense{}
	for rows.Next() {
		var e Expense
		if err := rows.Scan(&e.ID, &e.Amount, &e.Category, &e.Date, &e.Comment); err != nil {
			serverError(w, err)
			return
		}
		items = append(items, e)
	}
	if err := rows.Err(); err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"total": total, "items": items})
}

func (s *server) monthlyReport(w http.ResponseWriter, r *http.Request) {
	uid, ok := s.authenticate(w, r)
	if !ok {
		return
	}
	y := r.URL.Query().Get("year")
	if len(y) != 4 || !allDigits(y) {
		writeError(w, http.StatusBadRequest, "year is required, like 2026")
		return
	}
	yn, _ := strconv.Atoi(y)
	if yn < 2000 || yn > 2099 {
		writeError(w, http.StatusBadRequest, "year must be between 2000 and 2099")
		return
	}
	rows, err := s.db.Query(
		`SELECT substr(date, 1, 7), COUNT(*), COALESCE(SUM(amount), 0)
		 FROM expenses WHERE user_id = ? AND substr(date, 1, 4) = ?
		 GROUP BY substr(date, 1, 7) ORDER BY substr(date, 1, 7)`, uid, y)
	if err != nil {
		serverError(w, err)
		return
	}
	defer rows.Close()

	out := []monthRow{}
	for rows.Next() {
		var mr monthRow
		if err := rows.Scan(&mr.Month, &mr.Count, &mr.Total); err != nil {
			serverError(w, err)
			return
		}
		out = append(out, mr)
	}
	if err := rows.Err(); err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, out)
}

// ---------- handlers: import / export ----------

var importHeader = []string{"date", "amount", "category", "comment"}

func headerOK(rec []string) bool {
	if len(rec) != len(importHeader) {
		return false
	}
	for i, want := range importHeader {
		if strings.ToLower(strings.TrimSpace(rec[i])) != want {
			return false
		}
	}
	return true
}

func csvError(w http.ResponseWriter, err error) {
	var pe *csv.ParseError
	if errors.As(err, &pe) {
		line := pe.StartLine
		if line == 0 {
			line = pe.Line
		}
		lineError(w, "invalid CSV: "+pe.Err.Error(), line)
		return
	}
	writeError(w, http.StatusBadRequest, "invalid CSV")
}

func parseCSVRow(rec []string) (expenseInput, error) {
	var in expenseInput
	in.date = strings.TrimSpace(rec[0])
	if !validDate(in.date) {
		return in, errors.New("date must be an existing day like 2026-03-31, between 2000 and 2099")
	}
	amount, err := parseEuroCents(strings.TrimSpace(rec[1]))
	if err != nil {
		return in, err
	}
	in.amount = amount
	in.category = strings.TrimSpace(rec[2])
	if n := utf8.RuneCountInString(in.category); n < 1 || n > 50 {
		return in, errors.New("category must be 1-50 characters")
	}
	in.comment = rec[3]
	if utf8.RuneCountInString(in.comment) > 500 {
		return in, errors.New("comment must be at most 500 characters")
	}
	return in, nil
}

func (s *server) importExpenses(w http.ResponseWriter, r *http.Request) {
	uid, ok := s.authenticate(w, r)
	if !ok {
		return
	}
	body, ok := readBody(w, r)
	if !ok {
		return
	}
	body = bytes.TrimPrefix(body, []byte("\xef\xbb\xbf"))

	cr := csv.NewReader(bytes.NewReader(body))
	cr.FieldsPerRecord = -1

	rec, err := cr.Read()
	if err != nil {
		if errors.Is(err, io.EOF) {
			lineError(w, "file is empty, expected header date,amount,category,comment", 1)
			return
		}
		csvError(w, err)
		return
	}
	if !headerOK(rec) {
		lineError(w, "first line must be date,amount,category,comment", 1)
		return
	}

	var inputs []expenseInput
	for {
		rec, err := cr.Read()
		if errors.Is(err, io.EOF) {
			break
		}
		if err != nil {
			csvError(w, err)
			return
		}
		line, _ := cr.FieldPos(0)
		if len(inputs) >= maxImportRows {
			lineError(w, "too many expenses in one file (at most 1000)", line)
			return
		}
		if len(rec) != len(importHeader) {
			lineError(w, "expected 4 fields: date,amount,category,comment", line)
			return
		}
		in, err := parseCSVRow(rec)
		if err != nil {
			lineError(w, err.Error(), line)
			return
		}
		inputs = append(inputs, in)
	}

	if len(inputs) == 0 {
		writeJSON(w, http.StatusCreated, map[string]int{"imported": 0})
		return
	}

	sums := map[string]int64{}
	for _, in := range inputs {
		sums[in.date[:7]] += in.amount
	}

	tx, err := s.db.Begin()
	if err != nil {
		serverError(w, err)
		return
	}
	defer tx.Rollback()

	limit, has, err := budgetLimit(tx, uid)
	if err != nil {
		serverError(w, err)
		return
	}
	if has {
		for month, add := range sums {
			total, err := monthTotal(tx, uid, month, 0)
			if err != nil {
				serverError(w, err)
				return
			}
			if total+add > limit {
				writeError(w, http.StatusConflict, errBudget.Error())
				return
			}
		}
	}

	for _, in := range inputs {
		if _, err := tx.Exec(
			"INSERT INTO expenses (user_id, amount, category, date, comment) VALUES (?, ?, ?, ?, ?)",
			uid, in.amount, in.category, in.date, in.comment); err != nil {
			serverError(w, err)
			return
		}
	}
	if err := tx.Commit(); err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, map[string]int{"imported": len(inputs)})
}

func sanitizeName(s string) string {
	var b strings.Builder
	for _, r := range s {
		if r < 128 && (unicode.IsLetter(r) || unicode.IsDigit(r) || r == '-' || r == '_' || r == '.') {
			b.WriteRune(r)
		} else {
			b.WriteByte('_')
		}
	}
	return b.String()
}

func (s *server) exportExpenses(w http.ResponseWriter, r *http.Request) {
	uid, ok := s.authenticate(w, r)
	if !ok {
		return
	}
	q := r.URL.Query()
	f, err := parseFilter(q)
	if err != nil {
		badRequest(w, err)
		return
	}
	name := "expenses"
	if v := q.Get("name"); v != "" {
		if utf8.RuneCountInString(v) > 50 {
			writeError(w, http.StatusBadRequest, "name must be at most 50 characters")
			return
		}
		name = sanitizeName(v)
	}

	where, args := f.where(uid)
	rows, err := s.db.Query(
		"SELECT amount, category, date, comment FROM expenses WHERE "+where+" ORDER BY date ASC, id ASC", args...)
	if err != nil {
		serverError(w, err)
		return
	}
	defer rows.Close()

	var buf bytes.Buffer
	cw := csv.NewWriter(&buf)
	if err := cw.Write(importHeader); err != nil {
		serverError(w, err)
		return
	}
	for rows.Next() {
		var amount int64
		var category, date, comment string
		if err := rows.Scan(&amount, &category, &date, &comment); err != nil {
			serverError(w, err)
			return
		}
		if err := cw.Write([]string{date, formatCents(amount), category, comment}); err != nil {
			serverError(w, err)
			return
		}
	}
	if err := rows.Err(); err != nil {
		serverError(w, err)
		return
	}
	cw.Flush()
	if err := cw.Error(); err != nil {
		serverError(w, err)
		return
	}

	w.Header().Set("Content-Type", "text/csv; charset=utf-8")
	w.Header().Set("Content-Disposition", fmt.Sprintf(`attachment; filename="%s.csv"`, name))
	w.WriteHeader(http.StatusOK)
	_, _ = w.Write(buf.Bytes())
}
```