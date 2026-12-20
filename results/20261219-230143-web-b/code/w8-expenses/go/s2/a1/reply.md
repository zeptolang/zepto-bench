```go
package main

import (
	"bytes"
	"context"
	"crypto/rand"
	"crypto/subtle"
	"database/sql"
	"encoding/base64"
	"encoding/csv"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log"
	"net"
	"net/http"
	"net/url"
	"os"
	"os/signal"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"syscall"
	"time"
	"unicode"
	"unicode/utf8"

	_ "modernc.org/sqlite"
	"golang.org/x/crypto/argon2"
)

const (
	maxBodyBytes  = 1 << 20
	minAmount     = 1
	maxAmount     = 100000000
	maxBudget     = 1000000000
	maxImportRows = 1000
	argonTime     = 1
	argonMemory   = 16 * 1024
	argonThreads  = 1
	argonKeyLen   = 32
)

var (
	usernameRe = regexp.MustCompile(`^[A-Za-z0-9_-]{3,30}$`)
	dateRe     = regexp.MustCompile(`^[0-9]{4}-[0-9]{2}-[0-9]{2}$`)
	uintRe     = regexp.MustCompile(`^[0-9]{1,18}$`)
	amountRe   = regexp.MustCompile(`^([0-9]{1,9})(?:\.([0-9]{1,2}))?$`)
)

var errOverBudget = errors.New("monthly budget exceeded")

type queryer interface {
	QueryRow(query string, args ...any) *sql.Row
	Exec(query string, args ...any) (sql.Result, error)
}

type expense struct {
	ID       int64  `json:"id"`
	Amount   int64  `json:"amount"`
	Category string `json:"category"`
	Date     string `json:"date"`
	Comment  string `json:"comment"`
}

type expenseIn struct {
	Amount   *int64  `json:"amount"`
	Category *string `json:"category"`
	Date     *string `json:"date"`
	Comment  *string `json:"comment"`
}

type credentials struct {
	Username *string `json:"username"`
	Password *string `json:"password"`
}

type monthRow struct {
	Month string `json:"month"`
	Count int64  `json:"count"`
	Total int64  `json:"total"`
}

type listResponse struct {
	Total int64     `json:"total"`
	Items []expense `json:"items"`
}

type filters struct {
	category string
	from     string
	to       string
	min      *int64
	max      *int64
}

type server struct {
	db *sql.DB
}

func main() {
	if len(os.Args) != 3 {
		fmt.Fprintln(os.Stderr, "usage: service PORT DATADIR")
		os.Exit(2)
	}
	port := os.Args[1]
	dir := os.Args[2]

	db, err := openDB(dir)
	if err != nil {
		log.Fatalf("open database: %v", err)
	}

	ln, err := net.Listen("tcp", net.JoinHostPort("127.0.0.1", port))
	if err != nil {
		log.Fatalf("listen: %v", err)
	}

	srv := &http.Server{
		Handler:           &server{db: db},
		ReadHeaderTimeout: 10 * time.Second,
		ReadTimeout:       30 * time.Second,
		WriteTimeout:      60 * time.Second,
		IdleTimeout:       60 * time.Second,
	}

	sigs := make(chan os.Signal, 1)
	signal.Notify(sigs, os.Interrupt, syscall.SIGTERM)
	go func() {
		<-sigs
		ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cancel()
		_ = srv.Shutdown(ctx)
		_ = db.Close()
		os.Exit(0)
	}()

	if err := srv.Serve(ln); err != nil && !errors.Is(err, http.ErrServerClosed) {
		log.Fatalf("serve: %v", err)
	}
	select {}
}

func openDB(dir string) (*sql.DB, error) {
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return nil, err
	}
	abs, err := filepath.Abs(filepath.Join(dir, "expenses.db"))
	if err != nil {
		return nil, err
	}
	dsn := "file:" + abs + "?_pragma=busy_timeout(5000)&_pragma=journal_mode(WAL)&_pragma=foreign_keys(1)&_txlock=immediate"
	db, err := sql.Open("sqlite", dsn)
	if err != nil {
		return nil, err
	}
	// A single connection serializes all database work; this keeps
	// the budget checks and writes free of races.
	db.SetMaxOpenConns(1)

	stmts := []string{
		`CREATE TABLE IF NOT EXISTS users (
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			username TEXT NOT NULL UNIQUE,
			salt BLOB NOT NULL,
			hash BLOB NOT NULL,
			monthly INTEGER
		)`,
		`CREATE TABLE IF NOT EXISTS expenses (
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			user_id INTEGER NOT NULL REFERENCES users(id),
			amount INTEGER NOT NULL,
			category TEXT NOT NULL,
			date TEXT NOT NULL,
			comment TEXT NOT NULL DEFAULT ''
		)`,
		`CREATE INDEX IF NOT EXISTS expenses_user_date ON expenses(user_id, date)`,
		`CREATE TABLE IF NOT EXISTS sessions (
			token TEXT PRIMARY KEY,
			user_id INTEGER NOT NULL
		)`,
	}
	for _, st := range stmts {
		if _, err := db.Exec(st); err != nil {
			db.Close()
			return nil, err
		}
	}
	return db, nil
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

func writeLineError(w http.ResponseWriter, msg string, line int) {
	writeJSON(w, http.StatusBadRequest, map[string]any{"error": msg, "line": line})
}

func allow(w http.ResponseWriter, r *http.Request, methods ...string) bool {
	for _, m := range methods {
		if r.Method == m {
			return true
		}
	}
	writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
	return false
}

func readBody(w http.ResponseWriter, r *http.Request) ([]byte, bool) {
	data, err := io.ReadAll(http.MaxBytesReader(w, r.Body, maxBodyBytes))
	if err != nil {
		var mbe *http.MaxBytesError
		if errors.As(err, &mbe) {
			writeErr(w, http.StatusRequestEntityTooLarge, "request body too large")
		} else {
			writeErr(w, http.StatusBadRequest, "cannot read request body")
		}
		return nil, false
	}
	return data, true
}

func randomBytes(n int) []byte {
	b := make([]byte, n)
	if _, err := rand.Read(b); err != nil {
		panic(err)
	}
	return b
}

func hashPassword(pw string, salt []byte) []byte {
	return argon2.IDKey([]byte(pw), salt, argonTime, argonMemory, argonThreads, argonKeyLen)
}

func parseUint(s string) (int64, bool) {
	if !uintRe.MatchString(s) {
		return 0, false
	}
	n, err := strconv.ParseInt(s, 10, 64)
	if err != nil {
		return 0, false
	}
	return n, true
}

func parseRange(s string, lo, hi int64) (int64, bool) {
	n, ok := parseUint(s)
	if !ok || n < lo || n > hi {
		return 0, false
	}
	return n, true
}

func parseID(s string) (int64, bool) {
	n, ok := parseUint(s)
	if !ok || n <= 0 {
		return 0, false
	}
	return n, true
}

func validDate(s string) bool {
	if !dateRe.MatchString(s) {
		return false
	}
	t, err := time.Parse("2006-01-02", s)
	if err != nil {
		return false
	}
	return t.Year() >= 2000 && t.Year() <= 2099
}

func checkExpense(e expense) string {
	if e.Amount < minAmount || e.Amount > maxAmount {
		return "amount must be an integer in cents between 1 and 100000000"
	}
	if n := utf8.RuneCountInString(e.Category); n < 1 || n > 50 {
		return "category must be 1-50 characters"
	}
	if !validDate(e.Date) {
		return "date must be an existing day in the form YYYY-MM-DD between 2000 and 2099"
	}
	if utf8.RuneCountInString(e.Comment) > 500 {
		return "comment must be at most 500 characters"
	}
	return ""
}

func decodeExpense(body []byte) (expense, string) {
	var in expenseIn
	if err := json.Unmarshal(body, &in); err != nil {
		return expense{}, "invalid JSON body: " + err.Error()
	}
	var missing []string
	if in.Amount == nil {
		missing = append(missing, "amount")
	}
	if in.Category == nil {
		missing = append(missing, "category")
	}
	if in.Date == nil {
		missing = append(missing, "date")
	}
	if len(missing) > 0 {
		return expense{}, "missing fields: " + strings.Join(missing, ", ")
	}
	e := expense{Amount: *in.Amount, Category: *in.Category, Date: *in.Date}
	if in.Comment != nil {
		e.Comment = *in.Comment
	}
	if msg := checkExpense(e); msg != "" {
		return expense{}, msg
	}
	return e, ""
}

func formatCents(c int64) string {
	return fmt.Sprintf("%d.%02d", c/100, c%100)
}

func parseEuros(s string) (int64, bool) {
	m := amountRe.FindStringSubmatch(s)
	if m == nil {
		return 0, false
	}
	euros, err := strconv.ParseInt(m[1], 10, 64)
	if err != nil {
		return 0, false
	}
	var frac int64
	if m[2] != "" {
		frac, _ = strconv.ParseInt(m[2], 10, 64)
		if len(m[2]) == 1 {
			frac *= 10
		}
	}
	return euros*100 + frac, true
}

func validName(s string) bool {
	n := utf8.RuneCountInString(s)
	if n < 1 || n > 50 {
		return false
	}
	for _, c := range s {
		if !(unicode.IsLetter(c) || unicode.IsDigit(c) || c == '_' || c == '-' || c == '.' || c == ' ') {
			return false
		}
	}
	return true
}

func contentDisposition(fname string) string {
	ascii := true
	for _, c := range fname {
		if c > 127 {
			ascii = false
			break
		}
	}
	if ascii {
		return `attachment; filename="` + fname + `"`
	}
	fallback := strings.Map(func(c rune) rune {
		if c > 127 {
			return '_'
		}
		return c
	}, fname)
	return `attachment; filename="` + fallback + `"; filename*=UTF-8''` + url.PathEscape(fname)
}

func isHeader(rec []string) bool {
	want := []string{"date", "amount", "category", "comment"}
	if len(rec) != len(want) {
		return false
	}
	for i := range want {
		if strings.ToLower(strings.TrimSpace(rec[i])) != want[i] {
			return false
		}
	}
	return true
}

func parseFilters(q url.Values) (filters, string) {
	var f filters
	f.category = q.Get("category")
	if utf8.RuneCountInString(f.category) > 50 {
		return f, "category filter must be at most 50 characters"
	}
	if v := q.Get("from"); v != "" {
		if !validDate(v) {
			return f, "from must be a date like 2026-03-31"
		}
		f.from = v
	}
	if v := q.Get("to"); v != "" {
		if !validDate(v) {
			return f, "to must be a date like 2026-03-31"
		}
		f.to = v
	}
	if v := q.Get("min"); v != "" {
		n, ok := parseRange(v, 0, maxAmount)
		if !ok {
			return f, "min must be an integer in cents"
		}
		f.min = &n
	}
	if v := q.Get("max"); v != "" {
		n, ok := parseRange(v, 0, maxAmount)
		if !ok {
			return f, "max must be an integer in cents"
		}
		f.max = &n
	}
	return f, ""
}

func buildWhere(uid int64, f filters) (string, []any) {
	conds := []string{"user_id = ?"}
	args := []any{uid}
	if f.category != "" {
		conds = append(conds, "category = ?")
		args = append(args, f.category)
	}
	if f.from != "" {
		conds = append(conds, "date >= ?")
		args = append(args, f.from)
	}
	if f.to != "" {
		conds = append(conds, "date <= ?")
		args = append(args, f.to)
	}
	if f.min != nil {
		conds = append(conds, "amount >= ?")
		args = append(args, *f.min)
	}
	if f.max != nil {
		conds = append(conds, "amount <= ?")
		args = append(args, *f.max)
	}
	return " WHERE " + strings.Join(conds, " AND "), args
}

func budgetOf(q queryer, uid int64) (sql.NullInt64, error) {
	var b sql.NullInt64
	err := q.QueryRow("SELECT monthly FROM users WHERE id = ?", uid).Scan(&b)
	return b, err
}

func monthTotal(q queryer, uid int64, month string, excludeID int64) (int64, error) {
	var sum int64
	err := q.QueryRow(
		"SELECT COALESCE(SUM(amount), 0) FROM expenses WHERE user_id = ? AND substr(date, 1, 7) = ? AND id <> ?",
		uid, month, excludeID).Scan(&sum)
	return sum, err
}

// checkBudget refuses the change if the month total would be above the budget
// and the change increases the month's total. newAmount is the amount the
// expense will contribute to this month, oldAmount what it contributed before.
func checkBudget(q queryer, uid int64, month string, excludeID, newAmount, oldAmount int64) error {
	b, err := budgetOf(q, uid)
	if err != nil {
		return err
	}
	if !b.Valid {
		return nil
	}
	sum, err := monthTotal(q, uid, month, excludeID)
	if err != nil {
		return err
	}
	if sum+newAmount > b.Int64 && newAmount > oldAmount {
		return errOverBudget
	}
	return nil
}

func (s *server) authenticate(w http.ResponseWriter, r *http.Request) (int64, bool) {
	h := r.Header.Get("Authorization")
	const prefix = "Bearer "
	if len(h) <= len(prefix) || !strings.EqualFold(h[:len(prefix)], prefix) {
		writeErr(w, http.StatusUnauthorized, "missing or invalid token")
		return 0, false
	}
	token := strings.TrimSpace(h[len(prefix):])
	var uid int64
	err := s.db.QueryRow("SELECT user_id FROM sessions WHERE token = ?", token).Scan(&uid)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, http.StatusUnauthorized, "missing or invalid token")
		return 0, false
	}
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return 0, false
	}
	return uid, true
}

func (s *server) queryExpenses(query string, args ...any) ([]expense, error) {
	rows, err := s.db.Query(query, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	items := []expense{}
	for rows.Next() {
		var e expense
		if err := rows.Scan(&e.ID, &e.Amount, &e.Category, &e.Date, &e.Comment); err != nil {
			return nil, err
		}
		items = append(items, e)
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	return items, nil
}

// ---------- routing ----------

func (s *server) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	defer func() {
		if rec := recover(); rec != nil {
			log.Printf("panic: %s %s: %v", r.Method, r.URL.Path, rec)
			writeErr(w, http.StatusInternalServerError, "internal error")
		}
	}()

	p := r.URL.Path
	switch {
	case p == "/health":
		if !allow(w, r, http.MethodGet) {
			return
		}
		writeJSON(w, http.StatusOK, map[string]string{"status": "ok"})

	case p == "/register":
		if !allow(w, r, http.MethodPost) {
			return
		}
		s.register(w, r)

	case p == "/login":
		if !allow(w, r, http.MethodPost) {
			return
		}
		s.login(w, r)

	case p == "/expenses":
		if !allow(w, r, http.MethodGet, http.MethodPost) {
			return
		}
		uid, ok := s.authenticate(w, r)
		if !ok {
			return
		}
		if r.Method == http.MethodGet {
			s.listExpenses(w, r, uid)
		} else {
			s.createExpense(w, r, uid)
		}

	case p == "/expenses/import":
		if !allow(w, r, http.MethodPost) {
			return
		}
		uid, ok := s.authenticate(w, r)
		if !ok {
			return
		}
		s.importExpenses(w, r, uid)

	case p == "/expenses/export":
		if !allow(w, r, http.MethodGet) {
			return
		}
		uid, ok := s.authenticate(w, r)
		if !ok {
			return
		}
		s.exportExpenses(w, r, uid)

	case strings.HasPrefix(p, "/expenses/"):
		id, ok := parseID(strings.TrimPrefix(p, "/expenses/"))
		if !ok {
			writeErr(w, http.StatusNotFound, "not found")
			return
		}
		if !allow(w, r, http.MethodGet, http.MethodPut, http.MethodDelete) {
			return
		}
		uid, ok := s.authenticate(w, r)
		if !ok {
			return
		}
		switch r.Method {
		case http.MethodGet:
			s.getExpense(w, uid, id)
		case http.MethodPut:
			s.updateExpense(w, r, uid, id)
		case http.MethodDelete:
			s.deleteExpense(w, uid, id)
		}

	case p == "/reports/monthly":
		if !allow(w, r, http.MethodGet) {
			return
		}
		uid, ok := s.authenticate(w, r)
		if !ok {
			return
		}
		s.monthlyReport(w, r, uid)

	case p == "/budget":
		if !allow(w, r, http.MethodGet, http.MethodPut) {
			return
		}
		uid, ok := s.authenticate(w, r)
		if !ok {
			return
		}
		if r.Method == http.MethodGet {
			s.getBudget(w, uid)
		} else {
			s.putBudget(w, r, uid)
		}

	default:
		writeErr(w, http.StatusNotFound, "not found")
	}
}

// ---------- users ----------

func (s *server) register(w http.ResponseWriter, r *http.Request) {
	body, ok := readBody(w, r)
	if !ok {
		return
	}
	var in credentials
	if err := json.Unmarshal(body, &in); err != nil {
		writeErr(w, http.StatusBadRequest, "invalid JSON body")
		return
	}
	if in.Username == nil || in.Password == nil {
		writeErr(w, http.StatusBadRequest, "username and password are required")
		return
	}
	if !usernameRe.MatchString(*in.Username) {
		writeErr(w, http.StatusBadRequest, "username must be 3-30 letters, digits, _ or -")
		return
	}
	if n := utf8.RuneCountInString(*in.Password); n < 8 || n > 100 {
		writeErr(w, http.StatusBadRequest, "password must be 8-100 characters")
		return
	}
	salt := randomBytes(16)
	hash := hashPassword(*in.Password, salt)
	res, err := s.db.Exec("INSERT INTO users (username, salt, hash) VALUES (?, ?, ?)", *in.Username, salt, hash)
	if err != nil {
		if strings.Contains(err.Error(), "UNIQUE") {
			writeErr(w, http.StatusConflict, "username already taken")
			return
		}
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	id, err := res.LastInsertId()
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	writeJSON(w, http.StatusCreated, map[string]any{"id": id, "username": *in.Username})
}

func (s *server) login(w http.ResponseWriter, r *http.Request) {
	body, ok := readBody(w, r)
	if !ok {
		return
	}
	var in credentials
	if err := json.Unmarshal(body, &in); err != nil {
		writeErr(w, http.StatusBadRequest, "invalid JSON body")
		return
	}
	if in.Username == nil || in.Password == nil || *in.Username == "" || *in.Password == "" {
		writeErr(w, http.StatusBadRequest, "username and password are required")
		return
	}
	var id int64
	var salt, hash []byte
	err := s.db.QueryRow("SELECT id, salt, hash FROM users WHERE username = ?", *in.Username).Scan(&id, &salt, &hash)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, http.StatusUnauthorized, "wrong username or password")
		return
	}
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	if subtle.ConstantTimeCompare(hashPassword(*in.Password, salt), hash) != 1 {
		writeErr(w, http.StatusUnauthorized, "wrong username or password")
		return
	}
	token := base64.RawURLEncoding.EncodeToString(randomBytes(32))
	if _, err := s.db.Exec("INSERT INTO sessions (token, user_id) VALUES (?, ?)", token, id); err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	writeJSON(w, http.StatusOK, map[string]string{"token": token})
}

// ---------- expenses ----------

func (s *server) createExpense(w http.ResponseWriter, r *http.Request, uid int64) {
	body, ok := readBody(w, r)
	if !ok {
		return
	}
	e, msg := decodeExpense(body)
	if msg != "" {
		writeErr(w, http.StatusBadRequest, msg)
		return
	}
	tx, err := s.db.Begin()
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	defer tx.Rollback()

	if err := checkBudget(tx, uid, e.Date[:7], 0, e.Amount, 0); err != nil {
		if errors.Is(err, errOverBudget) {
			writeErr(w, http.StatusConflict, "monthly budget would be exceeded")
			return
		}
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	res, err := tx.Exec(
		"INSERT INTO expenses (user_id, amount, category, date, comment) VALUES (?, ?, ?, ?, ?)",
		uid, e.Amount, e.Category, e.Date, e.Comment)
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	id, err := res.LastInsertId()
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	if err := tx.Commit(); err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	e.ID = id
	writeJSON(w, http.StatusCreated, e)
}

func (s *server) getExpense(w http.ResponseWriter, uid, id int64) {
	var e expense
	err := s.db.QueryRow(
		"SELECT id, amount, category, date, comment FROM expenses WHERE id = ? AND user_id = ?",
		id, uid).Scan(&e.ID, &e.Amount, &e.Category, &e.Date, &e.Comment)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, http.StatusNotFound, "expense not found")
		return
	}
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	writeJSON(w, http.StatusOK, e)
}

func (s *server) updateExpense(w http.ResponseWriter, r *http.Request, uid, id int64) {
	body, ok := readBody(w, r)
	if !ok {
		return
	}
	e, msg := decodeExpense(body)
	if msg != "" {
		writeErr(w, http.StatusBadRequest, msg)
		return
	}
	e.ID = id

	tx, err := s.db.Begin()
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	defer tx.Rollback()

	var oldAmount int64
	var oldDate string
	err = tx.QueryRow("SELECT amount, date FROM expenses WHERE id = ? AND user_id = ?", id, uid).Scan(&oldAmount, &oldDate)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, http.StatusNotFound, "expense not found")
		return
	}
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}

	newMonth := e.Date[:7]
	var oldContribution int64
	if oldDate[:7] == newMonth {
		oldContribution = oldAmount
	}
	if err := checkBudget(tx, uid, newMonth, id, e.Amount, oldContribution); err != nil {
		if errors.Is(err, errOverBudget) {
			writeErr(w, http.StatusConflict, "monthly budget would be exceeded")
			return
		}
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}

	if _, err := tx.Exec(
		"UPDATE expenses SET amount = ?, category = ?, date = ?, comment = ? WHERE id = ? AND user_id = ?",
		e.Amount, e.Category, e.Date, e.Comment, id, uid); err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	if err := tx.Commit(); err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	writeJSON(w, http.StatusOK, e)
}

func (s *server) deleteExpense(w http.ResponseWriter, uid, id int64) {
	res, err := s.db.Exec("DELETE FROM expenses WHERE id = ? AND user_id = ?", id, uid)
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	n, err := res.RowsAffected()
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	if n == 0 {
		writeErr(w, http.StatusNotFound, "expense not found")
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

func (s *server) listExpenses(w http.ResponseWriter, r *http.Request, uid int64) {
	q := r.URL.Query()
	f, msg := parseFilters(q)
	if msg != "" {
		writeErr(w, http.StatusBadRequest, msg)
		return
	}

	var sortCol string
	switch q.Get("sort") {
	case "", "date":
		sortCol = "date"
	case "amount":
		sortCol = "amount"
	case "category":
		sortCol = "category"
	default:
		writeErr(w, http.StatusBadRequest, "sort must be date, amount or category")
		return
	}

	var dir string
	switch q.Get("order") {
	case "", "desc":
		dir = "DESC"
	case "asc":
		dir = "ASC"
	default:
		writeErr(w, http.StatusBadRequest, "order must be asc or desc")
		return
	}

	limit := int64(50)
	if v := q.Get("limit"); v != "" {
		n, ok := parseRange(v, 1, 200)
		if !ok {
			writeErr(w, http.StatusBadRequest, "limit must be an integer from 1 to 200")
			return
		}
		limit = n
	}

	offset := int64(0)
	if v := q.Get("offset"); v != "" {
		n, ok := parseUint(v)
		if !ok {
			writeErr(w, http.StatusBadRequest, "offset must be a non-negative integer")
			return
		}
		offset = n
	}

	where, args := buildWhere(uid, f)
	var total int64
	if err := s.db.QueryRow("SELECT COUNT(*) FROM expenses"+where, args...).Scan(&total); err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}

	qargs := append(append([]any{}, args...), limit, offset)
	items, err := s.queryExpenses(
		"SELECT id, amount, category, date, comment FROM expenses"+where+
			" ORDER BY "+sortCol+" "+dir+", id "+dir+" LIMIT ? OFFSET ?",
		qargs...)
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	writeJSON(w, http.StatusOK, listResponse{Total: total, Items: items})
}

func (s *server) monthlyReport(w http.ResponseWriter, r *http.Request, uid int64) {
	ys := r.URL.Query().Get("year")
	if ys == "" {
		writeErr(w, http.StatusBadRequest, "year is required")
		return
	}
	y, ok := parseRange(ys, 2000, 2099)
	if !ok {
		writeErr(w, http.StatusBadRequest, "year must be between 2000 and 2099")
		return
	}
	from := fmt.Sprintf("%04d-01-01", y)
	to := fmt.Sprintf("%04d-12-31", y)

	rows, err := s.db.Query(
		"SELECT substr(date, 1, 7), COUNT(*), SUM(amount) FROM expenses "+
			"WHERE user_id = ? AND date >= ? AND date <= ? "+
			"GROUP BY substr(date, 1, 7) ORDER BY substr(date, 1, 7)",
		uid, from, to)
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	defer rows.Close()
	out := []monthRow{}
	for rows.Next() {
		var m monthRow
		if err := rows.Scan(&m.Month, &m.Count, &m.Total); err != nil {
			writeErr(w, http.StatusInternalServerError, "internal error")
			return
		}
		out = append(out, m)
	}
	if err := rows.Err(); err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	writeJSON(w, http.StatusOK, out)
}

// ---------- budget ----------

type budgetResponse struct {
	Monthly *int64 `json:"monthly"`
}

func (s *server) getBudget(w http.ResponseWriter, uid int64) {
	b, err := budgetOf(s.db, uid)
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	var out budgetResponse
	if b.Valid {
		v := b.Int64
		out.Monthly = &v
	}
	writeJSON(w, http.StatusOK, out)
}

func (s *server) putBudget(w http.ResponseWriter, r *http.Request, uid int64) {
	body, ok := readBody(w, r)
	if !ok {
		return
	}
	var m map[string]json.RawMessage
	if err := json.Unmarshal(body, &m); err != nil {
		writeErr(w, http.StatusBadRequest, "invalid JSON body")
		return
	}
	raw, present := m["monthly"]
	if !present {
		writeErr(w, http.StatusBadRequest, "monthly is required (integer cents or null)")
		return
	}
	var val sql.NullInt64
	t := bytes.TrimSpace(raw)
	if string(t) != "null" {
		var n int64
		if err := json.Unmarshal(t, &n); err != nil {
			writeErr(w, http.StatusBadRequest, "monthly must be an integer or null")
			return
		}
		if n < 1 || n > maxBudget {
			writeErr(w, http.StatusBadRequest, "monthly must be between 1 and 1000000000 cents")
			return
		}
		val = sql.NullInt64{Int64: n, Valid: true}
	}
	if _, err := s.db.Exec("UPDATE users SET monthly = ? WHERE id = ?", val, uid); err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	var out budgetResponse
	if val.Valid {
		v := val.Int64
		out.Monthly = &v
	}
	writeJSON(w, http.StatusOK, out)
}

// ---------- import / export ----------

func (s *server) importExpenses(w http.ResponseWriter, r *http.Request, uid int64) {
	body, ok := readBody(w, r)
	if !ok {
		return
	}
	body = bytes.TrimPrefix(body, []byte{0xEF, 0xBB, 0xBF})
	if !utf8.Valid(body) {
		writeErr(w, http.StatusBadRequest, "file must be UTF-8")
		return
	}

	cr := csv.NewReader(bytes.NewReader(body))
	cr.FieldsPerRecord = -1

	header, err := cr.Read()
	if errors.Is(err, io.EOF) {
		writeErr(w, http.StatusBadRequest, "file is empty")
		return
	}
	if err != nil {
		writeCSVError(w, err)
		return
	}
	if !isHeader(header) {
		writeLineError(w, "first line must be: date,amount,category,comment", 1)
		return
	}

	var rows []expense
	for {
		rec, err := cr.Read()
		if errors.Is(err, io.EOF) {
			break
		}
		if err != nil {
			writeCSVError(w, err)
			return
		}
		line, _ := cr.FieldPos(0)
		if len(rec) != 4 {
			writeLineError(w, "each line must have 4 fields: date,amount,category,comment", line)
			return
		}
		if len(rows) >= maxImportRows {
			writeLineError(w, "at most 1000 expenses per file", line)
			return
		}
		cents, ok := parseEuros(strings.TrimSpace(rec[1]))
		if !ok {
			writeLineError(w, "amount must look like 12.50 with at most two decimals", line)
			return
		}
		e := expense{
			Date:     strings.TrimSpace(rec[0]),
			Amount:   cents,
			Category: strings.TrimSpace(rec[2]),
			Comment:  rec[3],
		}
		if msg := checkExpense(e); msg != "" {
			writeLineError(w, msg, line)
			return
		}
		rows = append(rows, e)
	}

	tx, err := s.db.Begin()
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	defer tx.Rollback()

	added := map[string]int64{}
	for _, e := range rows {
		added[e.Date[:7]] += e.Amount
	}
	b, err := budgetOf(tx, uid)
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	if b.Valid {
		for month, sum := range added {
			total, err := monthTotal(tx, uid, month, 0)
			if err != nil {
				writeErr(w, http.StatusInternalServerError, "internal error")
				return
			}
			if total+sum > b.Int64 {
				writeErr(w, http.StatusConflict, "monthly budget would be exceeded in "+month)
				return
			}
		}
	}

	for _, e := range rows {
		if _, err := tx.Exec(
			"INSERT INTO expenses (user_id, amount, category, date, comment) VALUES (?, ?, ?, ?, ?)",
			uid, e.Amount, e.Category, e.Date, e.Comment); err != nil {
			writeErr(w, http.StatusInternalServerError, "internal error")
			return
		}
	}
	if err := tx.Commit(); err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	writeJSON(w, http.StatusCreated, map[string]int64{"imported": int64(len(rows))})
}

func writeCSVError(w http.ResponseWriter, err error) {
	var pe *csv.ParseError
	if errors.As(err, &pe) {
		writeLineError(w, "invalid CSV: "+pe.Err.Error(), pe.Line)
		return
	}
	writeErr(w, http.StatusBadRequest, "invalid CSV")
}

func (s *server) exportExpenses(w http.ResponseWriter, r *http.Request, uid int64) {
	q := r.URL.Query()
	f, msg := parseFilters(q)
	if msg != "" {
		writeErr(w, http.StatusBadRequest, msg)
		return
	}
	fname := "expenses.csv"
	if name := q.Get("name"); name != "" {
		if !validName(name) {
			writeErr(w, http.StatusBadRequest, "name must be 1-50 letters, digits, spaces, _, - or .")
			return
		}
		fname = name + ".csv"
	}

	where, args := buildWhere(uid, f)
	items, err := s.queryExpenses(
		"SELECT id, amount, category, date, comment FROM expenses"+where+" ORDER BY date ASC, id ASC",
		args...)
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}

	var buf bytes.Buffer
	cw := csv.NewWriter(&buf)
	cw.Write([]string{"date", "amount", "category", "comment"})
	for _, e := range items {
		cw.Write([]string{e.Date, formatCents(e.Amount), e.Category, e.Comment})
	}
	cw.Flush()
	if err := cw.Error(); err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}

	w.Header().Set("Content-Type", "text/csv; charset=utf-8")
	w.Header().Set("Content-Disposition", contentDisposition(fname))
	w.WriteHeader(http.StatusOK)
	_, _ = w.Write(buf.Bytes())
}
```