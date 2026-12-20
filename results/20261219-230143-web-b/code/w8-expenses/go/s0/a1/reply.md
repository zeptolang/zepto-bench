```go
package main

import (
	"bytes"
	"crypto/rand"
	"crypto/sha256"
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
	"unicode/utf8"

	"golang.org/x/crypto/bcrypt"
	_ "modernc.org/sqlite"
)

const (
	maxBodyBytes  = 1 << 20
	maxImportRows = 1000
	maxAmount     = 100000000
	maxBudget     = 1000000000
)

var (
	usernameRe = regexp.MustCompile(`^[A-Za-z0-9_-]{3,30}$`)
	dateRe     = regexp.MustCompile(`^\d{4}-\d{2}-\d{2}$`)
	yearRe     = regexp.MustCompile(`^\d{4}$`)
	amountRe   = regexp.MustCompile(`^[0-9]+(\.[0-9]{1,2})?$`)
	fileNameRe = regexp.MustCompile(`^[A-Za-z0-9_-]{1,50}$`)
)

type app struct {
	db *sql.DB
}

type dbtx interface {
	Exec(query string, args ...any) (sql.Result, error)
	Query(query string, args ...any) (*sql.Rows, error)
	QueryRow(query string, args ...any) *sql.Row
}

type expense struct {
	ID       int64  `json:"id"`
	Amount   int64  `json:"amount"`
	Category string `json:"category"`
	Date     string `json:"date"`
	Comment  string `json:"comment"`
}

type expenseReq struct {
	Amount   *int64  `json:"amount"`
	Category *string `json:"category"`
	Date     *string `json:"date"`
	Comment  *string `json:"comment"`
}

type filters struct {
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
		log.Fatalf("create data dir: %v", err)
	}
	db, err := sql.Open("sqlite", filepath.Join(dataDir, "expenses.db"))
	if err != nil {
		log.Fatalf("open database: %v", err)
	}
	db.SetMaxOpenConns(1)
	db.SetMaxIdleConns(1)
	db.SetConnMaxLifetime(0)
	if err := initDB(db); err != nil {
		log.Fatalf("init database: %v", err)
	}

	a := &app{db: db}
	mux := http.NewServeMux()
	mux.HandleFunc("GET /health", a.health)
	mux.HandleFunc("POST /register", a.register)
	mux.HandleFunc("POST /login", a.login)
	mux.HandleFunc("POST /expenses", a.createExpense)
	mux.HandleFunc("GET /expenses", a.listExpenses)
	mux.HandleFunc("POST /expenses/import", a.importExpenses)
	mux.HandleFunc("GET /expenses/export", a.exportExpenses)
	mux.HandleFunc("GET /expenses/{id}", a.getExpense)
	mux.HandleFunc("PUT /expenses/{id}", a.updateExpense)
	mux.HandleFunc("DELETE /expenses/{id}", a.deleteExpense)
	mux.HandleFunc("GET /reports/monthly", a.monthlyReport)
	mux.HandleFunc("GET /budget", a.getBudget)
	mux.HandleFunc("PUT /budget", a.putBudget)
	mux.HandleFunc("/", func(w http.ResponseWriter, r *http.Request) {
		writeErr(w, http.StatusNotFound, "not found")
	})

	ln, err := net.Listen("tcp", net.JoinHostPort("127.0.0.1", port))
	if err != nil {
		log.Fatalf("listen: %v", err)
	}
	srv := &http.Server{Handler: mux, ReadHeaderTimeout: 10 * time.Second}
	log.Fatal(srv.Serve(ln))
}

func initDB(db *sql.DB) error {
	if err := db.Ping(); err != nil {
		return err
	}
	pragmas := []string{
		"PRAGMA busy_timeout=5000",
		"PRAGMA journal_mode=WAL",
		"PRAGMA foreign_keys=ON",
		"PRAGMA synchronous=NORMAL",
	}
	for _, p := range pragmas {
		if _, err := db.Exec(p); err != nil {
			return err
		}
	}
	stmts := []string{
		`CREATE TABLE IF NOT EXISTS users (
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			username TEXT NOT NULL UNIQUE,
			pass_hash TEXT NOT NULL,
			budget INTEGER NULL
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
			return err
		}
	}
	return nil
}

// ---------- helpers ----------

func writeJSON(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(v)
}

func writeErr(w http.ResponseWriter, status int, msg string) {
	writeJSON(w, status, map[string]any{"error": msg})
}

func writeLineErr(w http.ResponseWriter, line int, msg string) {
	writeJSON(w, http.StatusBadRequest, map[string]any{"error": msg, "line": line})
}

func dbFail(w http.ResponseWriter, err error) {
	log.Printf("database error: %v", err)
	writeErr(w, http.StatusInternalServerError, "internal error")
}

// readBody decodes a single JSON object from the request body (max 1 MB).
func readBody(w http.ResponseWriter, r *http.Request, dst any) bool {
	r.Body = http.MaxBytesReader(w, r.Body, maxBodyBytes)
	dec := json.NewDecoder(r.Body)
	err := dec.Decode(dst)
	if err == nil {
		var extra json.RawMessage
		err = dec.Decode(&extra)
		if err == io.EOF {
			return true
		}
		if err == nil {
			err = errors.New("trailing data")
		}
	}
	var mbe *http.MaxBytesError
	if errors.As(err, &mbe) {
		writeErr(w, http.StatusRequestEntityTooLarge, "request body too large")
		return false
	}
	writeErr(w, http.StatusBadRequest, "invalid JSON body")
	return false
}

func (a *app) authenticate(w http.ResponseWriter, r *http.Request) (int64, bool) {
	h := r.Header.Get("Authorization")
	if len(h) <= 7 || !strings.EqualFold(h[:7], "Bearer ") {
		writeErr(w, http.StatusUnauthorized, "missing or invalid token")
		return 0, false
	}
	tok := strings.TrimSpace(h[7:])
	var uid int64
	err := a.db.QueryRow("SELECT user_id FROM tokens WHERE token = ?", tok).Scan(&uid)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, http.StatusUnauthorized, "missing or invalid token")
		return 0, false
	}
	if err != nil {
		dbFail(w, err)
		return 0, false
	}
	return uid, true
}

func parseID(w http.ResponseWriter, r *http.Request) (int64, bool) {
	id, err := strconv.ParseInt(r.PathValue("id"), 10, 64)
	if err != nil || id < 1 {
		writeErr(w, http.StatusBadRequest, "invalid id")
		return 0, false
	}
	return id, true
}

func newToken() (string, error) {
	b := make([]byte, 32)
	if _, err := rand.Read(b); err != nil {
		return "", err
	}
	return hex.EncodeToString(b), nil
}

func pwDigest(pw string) []byte {
	s := sha256.Sum256([]byte(pw))
	return []byte(hex.EncodeToString(s[:]))
}

func hashPassword(pw string) (string, error) {
	h, err := bcrypt.GenerateFromPassword(pwDigest(pw), bcrypt.DefaultCost)
	if err != nil {
		return "", err
	}
	return string(h), nil
}

func checkPassword(pw, hash string) bool {
	return bcrypt.CompareHashAndPassword([]byte(hash), pwDigest(pw)) == nil
}

func isUnique(err error) bool {
	return err != nil && strings.Contains(err.Error(), "UNIQUE constraint failed")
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

// validateFields returns an error message, or "" if the values are valid.
func validateFields(amount int64, category, date, comment string) string {
	if amount < 1 || amount > maxAmount {
		return "amount must be between 1 and 100000000 cents"
	}
	if n := utf8.RuneCountInString(category); n < 1 || n > 50 {
		return "category must be 1-50 characters"
	}
	if !validDate(date) {
		return "date must be an existing day between 2000-01-01 and 2099-12-31 in format YYYY-MM-DD"
	}
	if utf8.RuneCountInString(comment) > 500 {
		return "comment must be at most 500 characters"
	}
	return ""
}

func buildExpense(req *expenseReq) (expense, string) {
	if req.Amount == nil || req.Category == nil || req.Date == nil {
		return expense{}, "amount, category and date are required"
	}
	comment := ""
	if req.Comment != nil {
		comment = *req.Comment
	}
	e := expense{Amount: *req.Amount, Category: *req.Category, Date: *req.Date, Comment: comment}
	if msg := validateFields(e.Amount, e.Category, e.Date, e.Comment); msg != "" {
		return e, msg
	}
	return e, ""
}

func parseEuroCents(s string) (int64, bool) {
	if !amountRe.MatchString(s) {
		return 0, false
	}
	parts := strings.SplitN(s, ".", 2)
	intPart := parts[0]
	if len(intPart) > 12 {
		return 0, false
	}
	n, err := strconv.ParseInt(intPart, 10, 64)
	if err != nil {
		return 0, false
	}
	cents := n * 100
	if len(parts) == 2 {
		frac := parts[1]
		if len(frac) == 1 {
			frac += "0"
		}
		f, err := strconv.ParseInt(frac, 10, 64)
		if err != nil {
			return 0, false
		}
		cents += f
	}
	return cents, true
}

func formatCents(c int64) string {
	return fmt.Sprintf("%d.%02d", c/100, c%100)
}

func getParam(q url.Values, name string) (string, bool) {
	vs, ok := q[name]
	if !ok || len(vs) == 0 {
		return "", false
	}
	return vs[0], true
}

func parseFilters(q url.Values) (filters, string) {
	var f filters
	if v, ok := getParam(q, "category"); ok {
		if n := utf8.RuneCountInString(v); n < 1 || n > 50 {
			return f, "category filter must be 1-50 characters"
		}
		f.category = &v
	}
	if v, ok := getParam(q, "from"); ok {
		if !validDate(v) {
			return f, "from must be a valid date (YYYY-MM-DD)"
		}
		f.from = &v
	}
	if v, ok := getParam(q, "to"); ok {
		if !validDate(v) {
			return f, "to must be a valid date (YYYY-MM-DD)"
		}
		f.to = &v
	}
	if v, ok := getParam(q, "min"); ok {
		n, err := strconv.ParseInt(v, 10, 64)
		if err != nil || n < 1 || n > maxAmount {
			return f, "min must be an amount in cents between 1 and 100000000"
		}
		f.min = &n
	}
	if v, ok := getParam(q, "max"); ok {
		n, err := strconv.ParseInt(v, 10, 64)
		if err != nil || n < 1 || n > maxAmount {
			return f, "max must be an amount in cents between 1 and 100000000"
		}
		f.max = &n
	}
	return f, ""
}

func buildWhere(uid int64, f filters) (string, []any) {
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

func loadExpense(q dbtx, uid, id int64) (expense, error) {
	var e expense
	err := q.QueryRow("SELECT id, amount, category, date, comment FROM expenses WHERE id = ? AND user_id = ?", id, uid).
		Scan(&e.ID, &e.Amount, &e.Category, &e.Date, &e.Comment)
	return e, err
}

func userBudget(q dbtx, uid int64) (sql.NullInt64, error) {
	var b sql.NullInt64
	err := q.QueryRow("SELECT budget FROM users WHERE id = ?", uid).Scan(&b)
	return b, err
}

// monthTotal returns the sum of the user's expenses in month (YYYY-MM),
// ignoring the expense with id excludeID.
func monthTotal(q dbtx, uid int64, month string, excludeID int64) (int64, error) {
	var total int64
	err := q.QueryRow(
		`SELECT COALESCE(SUM(amount), 0) FROM expenses
		 WHERE user_id = ? AND date >= ? AND date <= ? AND id <> ?`,
		uid, month+"-01", month+"-31", excludeID).Scan(&total)
	return total, err
}

func budgetJSON(b sql.NullInt64) any {
	if !b.Valid {
		return nil
	}
	return b.Int64
}

// ---------- handlers ----------

func (a *app) health(w http.ResponseWriter, r *http.Request) {
	writeJSON(w, http.StatusOK, map[string]string{"status": "ok"})
}

type registerReq struct {
	Username *string `json:"username"`
	Password *string `json:"password"`
}

func (a *app) register(w http.ResponseWriter, r *http.Request) {
	var req registerReq
	if !readBody(w, r, &req) {
		return
	}
	if req.Username == nil || req.Password == nil {
		writeErr(w, http.StatusBadRequest, "username and password are required")
		return
	}
	if !usernameRe.MatchString(*req.Username) {
		writeErr(w, http.StatusBadRequest, "username must be 3-30 letters, digits, _ or -")
		return
	}
	if n := utf8.RuneCountInString(*req.Password); n < 8 || n > 100 {
		writeErr(w, http.StatusBadRequest, "password must be 8-100 characters")
		return
	}
	hash, err := hashPassword(*req.Password)
	if err != nil {
		dbFail(w, err)
		return
	}
	res, err := a.db.Exec("INSERT INTO users (username, pass_hash) VALUES (?, ?)", *req.Username, hash)
	if err != nil {
		if isUnique(err) {
			writeErr(w, http.StatusConflict, "username already taken")
			return
		}
		dbFail(w, err)
		return
	}
	id, _ := res.LastInsertId()
	writeJSON(w, http.StatusCreated, map[string]any{"id": id, "username": *req.Username})
}

type loginReq struct {
	Username *string `json:"username"`
	Password *string `json:"password"`
}

func (a *app) login(w http.ResponseWriter, r *http.Request) {
	var req loginReq
	if !readBody(w, r, &req) {
		return
	}
	if req.Username == nil || req.Password == nil {
		writeErr(w, http.StatusBadRequest, "username and password are required")
		return
	}
	var id int64
	var hash string
	err := a.db.QueryRow("SELECT id, pass_hash FROM users WHERE username = ?", *req.Username).Scan(&id, &hash)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, http.StatusUnauthorized, "wrong username or password")
		return
	}
	if err != nil {
		dbFail(w, err)
		return
	}
	if !checkPassword(*req.Password, hash) {
		writeErr(w, http.StatusUnauthorized, "wrong username or password")
		return
	}
	tok, err := newToken()
	if err != nil {
		dbFail(w, err)
		return
	}
	if _, err := a.db.Exec("INSERT INTO tokens (token, user_id) VALUES (?, ?)", tok, id); err != nil {
		dbFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]string{"token": tok})
}

func (a *app) createExpense(w http.ResponseWriter, r *http.Request) {
	uid, ok := a.authenticate(w, r)
	if !ok {
		return
	}
	var req expenseReq
	if !readBody(w, r, &req) {
		return
	}
	e, msg := buildExpense(&req)
	if msg != "" {
		writeErr(w, http.StatusBadRequest, msg)
		return
	}
	tx, err := a.db.Begin()
	if err != nil {
		dbFail(w, err)
		return
	}
	defer tx.Rollback()

	budget, err := userBudget(tx, uid)
	if err != nil {
		dbFail(w, err)
		return
	}
	if budget.Valid {
		total, err := monthTotal(tx, uid, e.Date[:7], 0)
		if err != nil {
			dbFail(w, err)
			return
		}
		if total+e.Amount > budget.Int64 {
			writeErr(w, http.StatusConflict, "monthly budget would be exceeded")
			return
		}
	}
	res, err := tx.Exec(
		"INSERT INTO expenses (user_id, amount, category, date, comment) VALUES (?, ?, ?, ?, ?)",
		uid, e.Amount, e.Category, e.Date, e.Comment)
	if err != nil {
		dbFail(w, err)
		return
	}
	if err := tx.Commit(); err != nil {
		dbFail(w, err)
		return
	}
	e.ID, _ = res.LastInsertId()
	writeJSON(w, http.StatusCreated, e)
}

func (a *app) getExpense(w http.ResponseWriter, r *http.Request) {
	uid, ok := a.authenticate(w, r)
	if !ok {
		return
	}
	id, ok := parseID(w, r)
	if !ok {
		return
	}
	e, err := loadExpense(a.db, uid, id)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, http.StatusNotFound, "expense not found")
		return
	}
	if err != nil {
		dbFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, e)
}

func (a *app) updateExpense(w http.ResponseWriter, r *http.Request) {
	uid, ok := a.authenticate(w, r)
	if !ok {
		return
	}
	id, ok := parseID(w, r)
	if !ok {
		return
	}
	var req expenseReq
	if !readBody(w, r, &req) {
		return
	}
	ne, msg := buildExpense(&req)
	if msg != "" {
		writeErr(w, http.StatusBadRequest, msg)
		return
	}
	tx, err := a.db.Begin()
	if err != nil {
		dbFail(w, err)
		return
	}
	defer tx.Rollback()

	old, err := loadExpense(tx, uid, id)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, http.StatusNotFound, "expense not found")
		return
	}
	if err != nil {
		dbFail(w, err)
		return
	}
	budget, err := userBudget(tx, uid)
	if err != nil {
		dbFail(w, err)
		return
	}
	if budget.Valid {
		newMonth := ne.Date[:7]
		total, err := monthTotal(tx, uid, newMonth, id)
		if err != nil {
			dbFail(w, err)
			return
		}
		if total+ne.Amount > budget.Int64 {
			writeErr(w, http.StatusConflict, "monthly budget would be exceeded")
			return
		}
		oldMonth := old.Date[:7]
		if oldMonth != newMonth {
			rem, err := monthTotal(tx, uid, oldMonth, id)
			if err != nil {
				dbFail(w, err)
				return
			}
			if rem > budget.Int64 {
				writeErr(w, http.StatusConflict, "monthly budget would be exceeded")
				return
			}
		}
	}
	if _, err := tx.Exec(
		"UPDATE expenses SET amount = ?, category = ?, date = ?, comment = ? WHERE id = ? AND user_id = ?",
		ne.Amount, ne.Category, ne.Date, ne.Comment, id, uid); err != nil {
		dbFail(w, err)
		return
	}
	if err := tx.Commit(); err != nil {
		dbFail(w, err)
		return
	}
	ne.ID = id
	writeJSON(w, http.StatusOK, ne)
}

func (a *app) deleteExpense(w http.ResponseWriter, r *http.Request) {
	uid, ok := a.authenticate(w, r)
	if !ok {
		return
	}
	id, ok := parseID(w, r)
	if !ok {
		return
	}
	res, err := a.db.Exec("DELETE FROM expenses WHERE id = ? AND user_id = ?", id, uid)
	if err != nil {
		dbFail(w, err)
		return
	}
	n, _ := res.RowsAffected()
	if n == 0 {
		writeErr(w, http.StatusNotFound, "expense not found")
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

func (a *app) listExpenses(w http.ResponseWriter, r *http.Request) {
	uid, ok := a.authenticate(w, r)
	if !ok {
		return
	}
	q := r.URL.Query()
	f, msg := parseFilters(q)
	if msg != "" {
		writeErr(w, http.StatusBadRequest, msg)
		return
	}

	sortCol := "date"
	if v, ok := getParam(q, "sort"); ok {
		switch v {
		case "date", "amount", "category":
			sortCol = v
		default:
			writeErr(w, http.StatusBadRequest, "sort must be date, amount or category")
			return
		}
	}
	order := "DESC"
	if v, ok := getParam(q, "order"); ok {
		switch strings.ToLower(v) {
		case "asc":
			order = "ASC"
		case "desc":
			order = "DESC"
		default:
			writeErr(w, http.StatusBadRequest, "order must be asc or desc")
			return
		}
	}
	limit := int64(50)
	if v, ok := getParam(q, "limit"); ok {
		n, err := strconv.ParseInt(v, 10, 64)
		if err != nil || n < 1 || n > 200 {
			writeErr(w, http.StatusBadRequest, "limit must be between 1 and 200")
			return
		}
		limit = n
	}
	offset := int64(0)
	if v, ok := getParam(q, "offset"); ok {
		n, err := strconv.ParseInt(v, 10, 64)
		if err != nil || n < 0 {
			writeErr(w, http.StatusBadRequest, "offset must be 0 or more")
			return
		}
		offset = n
	}

	where, args := buildWhere(uid, f)
	var total int64
	if err := a.db.QueryRow("SELECT COUNT(*) FROM expenses WHERE "+where, args...).Scan(&total); err != nil {
		dbFail(w, err)
		return
	}

	listArgs := make([]any, 0, len(args)+2)
	listArgs = append(listArgs, args...)
	listArgs = append(listArgs, limit, offset)
	rows, err := a.db.Query(
		"SELECT id, amount, category, date, comment FROM expenses WHERE "+where+
			" ORDER BY "+sortCol+" "+order+", id "+order+" LIMIT ? OFFSET ?", listArgs...)
	if err != nil {
		dbFail(w, err)
		return
	}
	defer rows.Close()
	items := []expense{}
	for rows.Next() {
		var e expense
		if err := rows.Scan(&e.ID, &e.Amount, &e.Category, &e.Date, &e.Comment); err != nil {
			dbFail(w, err)
			return
		}
		items = append(items, e)
	}
	if err := rows.Err(); err != nil {
		dbFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"total": total, "items": items})
}

func (a *app) importExpenses(w http.ResponseWriter, r *http.Request) {
	uid, ok := a.authenticate(w, r)
	if !ok {
		return
	}
	r.Body = http.MaxBytesReader(w, r.Body, maxBodyBytes)
	data, err := io.ReadAll(r.Body)
	if err != nil {
		var mbe *http.MaxBytesError
		if errors.As(err, &mbe) {
			writeErr(w, http.StatusRequestEntityTooLarge, "file too large")
			return
		}
		writeErr(w, http.StatusBadRequest, "cannot read body")
		return
	}
	data = bytes.TrimPrefix(data, []byte("\xef\xbb\xbf"))

	cr := csv.NewReader(bytes.NewReader(data))
	cr.FieldsPerRecord = -1

	wantHeader := []string{"date", "amount", "category", "comment"}
	header, err := cr.Read()
	headerOK := err == nil && len(header) == 4
	if headerOK {
		for i, h := range header {
			if strings.ToLower(strings.TrimSpace(h)) != wantHeader[i] {
				headerOK = false
				break
			}
		}
	}
	if !headerOK {
		writeLineErr(w, 1, "first line must be: date,amount,category,comment")
		return
	}

	type importRow struct {
		date     string
		amount   int64
		category string
		comment  string
	}
	var rows []importRow
	for {
		rec, err := cr.Read()
		if err == io.EOF {
			break
		}
		if err != nil {
			var pe *csv.ParseError
			if errors.As(err, &pe) {
				writeLineErr(w, pe.StartLine, "invalid CSV: "+pe.Err.Error())
				return
			}
			writeErr(w, http.StatusBadRequest, "invalid CSV")
			return
		}
		line, _ := cr.FieldPos(0)
		if len(rows) == maxImportRows {
			writeLineErr(w, line, "a file may contain at most 1000 expenses")
			return
		}
		if len(rec) != 3 && len(rec) != 4 {
			writeLineErr(w, line, "expected 4 fields: date,amount,category,comment")
			return
		}
		date := strings.TrimSpace(rec[0])
		cents, ok := parseEuroCents(strings.TrimSpace(rec[1]))
		if !ok {
			writeLineErr(w, line, "amount must be like 12.50 or 12 with at most two decimals")
			return
		}
		comment := ""
		if len(rec) == 4 {
			comment = rec[3]
		}
		if msg := validateFields(cents, rec[2], date, comment); msg != "" {
			writeLineErr(w, line, msg)
			return
		}
		rows = append(rows, importRow{date: date, amount: cents, category: rec[2], comment: comment})
	}

	tx, err := a.db.Begin()
	if err != nil {
		dbFail(w, err)
		return
	}
	defer tx.Rollback()

	budget, err := userBudget(tx, uid)
	if err != nil {
		dbFail(w, err)
		return
	}
	if budget.Valid {
		sums := map[string]int64{}
		for _, row := range rows {
			sums[row.date[:7]] += row.amount
		}
		for month, add := range sums {
			existing, err := monthTotal(tx, uid, month, 0)
			if err != nil {
				dbFail(w, err)
				return
			}
			if existing+add > budget.Int64 {
				writeErr(w, http.StatusConflict, "monthly budget would be exceeded by the import")
				return
			}
		}
	}
	for _, row := range rows {
		if _, err := tx.Exec(
			"INSERT INTO expenses (user_id, amount, category, date, comment) VALUES (?, ?, ?, ?, ?)",
			uid, row.amount, row.category, row.date, row.comment); err != nil {
			dbFail(w, err)
			return
		}
	}
	if err := tx.Commit(); err != nil {
		dbFail(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, map[string]any{"imported": len(rows)})
}

func (a *app) exportExpenses(w http.ResponseWriter, r *http.Request) {
	uid, ok := a.authenticate(w, r)
	if !ok {
		return
	}
	q := r.URL.Query()
	f, msg := parseFilters(q)
	if msg != "" {
		writeErr(w, http.StatusBadRequest, msg)
		return
	}
	name := "expenses"
	if v, ok := getParam(q, "name"); ok {
		if !fileNameRe.MatchString(v) {
			writeErr(w, http.StatusBadRequest, "name must be 1-50 letters, digits, _ or -")
			return
		}
		name = v
	}

	where, args := buildWhere(uid, f)
	rows, err := a.db.Query(
		"SELECT date, amount, category, comment FROM expenses WHERE "+where+" ORDER BY date ASC, id ASC", args...)
	if err != nil {
		dbFail(w, err)
		return
	}
	defer rows.Close()

	w.Header().Set("Content-Type", "text/csv; charset=utf-8")
	w.Header().Set("Content-Disposition", fmt.Sprintf(`attachment; filename="%s.csv"`, name))
	w.WriteHeader(http.StatusOK)

	cw := csv.NewWriter(w)
	_ = cw.Write([]string{"date", "amount", "category", "comment"})
	for rows.Next() {
		var date, category, comment string
		var amount int64
		if err := rows.Scan(&date, &amount, &category, &comment); err != nil {
			break
		}
		_ = cw.Write([]string{date, formatCents(amount), category, comment})
	}
	cw.Flush()
}

func (a *app) monthlyReport(w http.ResponseWriter, r *http.Request) {
	uid, ok := a.authenticate(w, r)
	if !ok {
		return
	}
	ys, ok := getParam(r.URL.Query(), "year")
	if !ok || !yearRe.MatchString(ys) {
		writeErr(w, http.StatusBadRequest, "year is required (4 digits)")
		return
	}
	year, err := strconv.Atoi(ys)
	if err != nil || year < 2000 || year > 2099 {
		writeErr(w, http.StatusBadRequest, "year must be between 2000 and 2099")
		return
	}
	type monthRow struct {
		Month string `json:"month"`
		Count int64  `json:"count"`
		Total int64  `json:"total"`
	}
	rows, err := a.db.Query(
		`SELECT substr(date, 1, 7), COUNT(*), SUM(amount) FROM expenses
		 WHERE user_id = ? AND date >= ? AND date <= ?
		 GROUP BY substr(date, 1, 7) ORDER BY substr(date, 1, 7)`,
		uid, fmt.Sprintf("%04d-01-01", year), fmt.Sprintf("%04d-12-31", year))
	if err != nil {
		dbFail(w, err)
		return
	}
	defer rows.Close()
	out := []monthRow{}
	for rows.Next() {
		var m monthRow
		if err := rows.Scan(&m.Month, &m.Count, &m.Total); err != nil {
			dbFail(w, err)
			return
		}
		out = append(out, m)
	}
	if err := rows.Err(); err != nil {
		dbFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, out)
}

func (a *app) getBudget(w http.ResponseWriter, r *http.Request) {
	uid, ok := a.authenticate(w, r)
	if !ok {
		return
	}
	b, err := userBudget(a.db, uid)
	if err != nil {
		dbFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"monthly": budgetJSON(b)})
}

func (a *app) putBudget(w http.ResponseWriter, r *http.Request) {
	uid, ok := a.authenticate(w, r)
	if !ok {
		return
	}
	var raw map[string]json.RawMessage
	if !readBody(w, r, &raw) {
		return
	}
	v, ok := raw["monthly"]
	if !ok {
		writeErr(w, http.StatusBadRequest, "monthly is required (cents or null)")
		return
	}
	var monthly sql.NullInt64
	if string(bytes.TrimSpace(v)) != "null" {
		var n int64
		if err := json.Unmarshal(v, &n); err != nil {
			writeErr(w, http.StatusBadRequest, "monthly must be an integer or null")
			return
		}
		if n < 1 || n > maxBudget {
			writeErr(w, http.StatusBadRequest, "monthly must be between 1 and 1000000000 cents")
			return
		}
		monthly = sql.NullInt64{Int64: n, Valid: true}
	}
	if _, err := a.db.Exec("UPDATE users SET budget = ? WHERE id = ?", monthly, uid); err != nil {
		dbFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"monthly": budgetJSON(monthly)})
}
```