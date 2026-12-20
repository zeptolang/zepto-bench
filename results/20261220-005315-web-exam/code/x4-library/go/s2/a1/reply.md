```go
package main

import (
	"bytes"
	"crypto/rand"
	"crypto/sha256"
	"crypto/subtle"
	"database/sql"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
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

	"golang.org/x/crypto/bcrypt"
)

const (
	loanDays    = 21
	maxLoans    = 5
	maxOwed     = 500
	finePerDay  = 20
	maxFine     = 1000
	maxRenewals = 2
	dateLayout  = "2006-01-02"
	loanCols    = "id, book_id, reader_id, date, due, returned, fine, renewals"
	// availExpr is evaluated for the books table aliased as b.
	availExpr = `(b.copies - (SELECT COUNT(*) FROM loans l WHERE l.book_id = b.id AND l.returned IS NULL) - (SELECT COUNT(*) FROM reservations r WHERE r.book_id = b.id AND r.status = 'ready'))`
)

var (
	isbnRe = regexp.MustCompile(`^[0-9](-?[0-9]){12}$`)
	dateRe = regexp.MustCompile(`^[0-9]{4}-[0-9]{2}-[0-9]{2}$`)
)

type app struct {
	db       *sql.DB
	mu       sync.Mutex
	adminKey string
}

type bookOut struct {
	ID        int64  `json:"id"`
	ISBN      string `json:"isbn"`
	Title     string `json:"title"`
	Author    string `json:"author"`
	Copies    int64  `json:"copies"`
	Available int64  `json:"available"`
}

type loanOut struct {
	ID       int64   `json:"id"`
	BookID   int64   `json:"book_id"`
	ReaderID int64   `json:"reader_id"`
	Date     string  `json:"date"`
	Due      string  `json:"due"`
	Returned *string `json:"returned"`
	Fine     int64   `json:"fine"`
}

type loanRec struct {
	ID, BookID, ReaderID int64
	Date, Due            string
	Returned             sql.NullString
	Fine, Renewals       int64
}

func (l loanRec) out() loanOut {
	o := loanOut{ID: l.ID, BookID: l.BookID, ReaderID: l.ReaderID, Date: l.Date, Due: l.Due, Fine: l.Fine}
	if l.Returned.Valid {
		s := l.Returned.String
		o.Returned = &s
	}
	return o
}

type resOut struct {
	ID     int64  `json:"id"`
	BookID int64  `json:"book_id"`
	Status string `json:"status"`
}

type meOut struct {
	ID           int64     `json:"id"`
	Name         string    `json:"name"`
	Email        string    `json:"email"`
	Owed         int64     `json:"owed"`
	Loans        []loanOut `json:"loans"`
	Reservations []resOut  `json:"reservations"`
}

type scanner interface {
	Scan(dest ...any) error
}

func scanLoan(s scanner) (loanRec, error) {
	var l loanRec
	err := s.Scan(&l.ID, &l.BookID, &l.ReaderID, &l.Date, &l.Due, &l.Returned, &l.Fine, &l.Renewals)
	return l, err
}

func main() {
	if len(os.Args) != 3 {
		log.Fatalf("usage: %s PORT DATADIR", os.Args[0])
	}
	port, dataDir := os.Args[1], os.Args[2]
	if err := os.MkdirAll(dataDir, 0o755); err != nil {
		log.Fatal(err)
	}
	db, err := openDB(dataDir)
	if err != nil {
		log.Fatal(err)
	}
	a := &app{db: db, adminKey: os.Getenv("ADMIN_KEY")}
	ln, err := net.Listen("tcp", net.JoinHostPort("127.0.0.1", port))
	if err != nil {
		log.Fatal(err)
	}
	srv := &http.Server{Handler: a, ReadHeaderTimeout: 10 * time.Second}
	log.Fatal(srv.Serve(ln))
}

func openDB(dir string) (*sql.DB, error) {
	db, err := sql.Open("sqlite", filepath.Join(dir, "library.db"))
	if err != nil {
		return nil, err
	}
	// A single connection serialises access to SQLite.
	db.SetMaxOpenConns(1)
	db.SetMaxIdleConns(1)
	db.SetConnMaxLifetime(0)
	stmts := []string{
		`PRAGMA busy_timeout = 5000`,
		`PRAGMA journal_mode = WAL`,
		`PRAGMA synchronous = NORMAL`,
		`CREATE TABLE IF NOT EXISTS readers (
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			name TEXT NOT NULL,
			email TEXT NOT NULL,
			email_key TEXT NOT NULL UNIQUE,
			pass_hash TEXT NOT NULL,
			paid INTEGER NOT NULL DEFAULT 0
		)`,
		`CREATE TABLE IF NOT EXISTS sessions (
			token TEXT PRIMARY KEY,
			reader_id INTEGER NOT NULL
		)`,
		`CREATE TABLE IF NOT EXISTS books (
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			isbn TEXT NOT NULL UNIQUE,
			title TEXT NOT NULL,
			author TEXT NOT NULL,
			copies INTEGER NOT NULL
		)`,
		`CREATE TABLE IF NOT EXISTS loans (
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			book_id INTEGER NOT NULL,
			reader_id INTEGER NOT NULL,
			date TEXT NOT NULL,
			due TEXT NOT NULL,
			returned TEXT,
			fine INTEGER NOT NULL DEFAULT 0,
			renewals INTEGER NOT NULL DEFAULT 0
		)`,
		`CREATE TABLE IF NOT EXISTS reservations (
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			book_id INTEGER NOT NULL,
			reader_id INTEGER NOT NULL,
			status TEXT NOT NULL
		)`,
	}
	for _, s := range stmts {
		if _, err := db.Exec(s); err != nil {
			db.Close()
			return nil, fmt.Errorf("init database: %w", err)
		}
	}
	return db, nil
}

// ---------- routing ----------

func is(seg []string, want ...string) bool {
	if len(seg) != len(want) {
		return false
	}
	for i := range seg {
		if seg[i] != want[i] {
			return false
		}
	}
	return true
}

func parseID(s string) int64 {
	n, err := strconv.ParseInt(s, 10, 64)
	if err != nil {
		return 0
	}
	return n
}

func (a *app) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	p := strings.Trim(r.URL.Path, "/")
	var seg []string
	if p != "" {
		seg = strings.Split(p, "/")
	}
	var handlers map[string]http.HandlerFunc
	switch {
	case is(seg, "health"):
		handlers = map[string]http.HandlerFunc{
			"GET": func(w http.ResponseWriter, r *http.Request) {
				writeJSON(w, 200, map[string]string{"status": "ok"})
			},
		}
	case is(seg, "readers"):
		handlers = map[string]http.HandlerFunc{"POST": a.createReader}
	case len(seg) == 3 && seg[0] == "readers" && seg[2] == "payments":
		id := parseID(seg[1])
		handlers = map[string]http.HandlerFunc{
			"POST": func(w http.ResponseWriter, r *http.Request) { a.payReader(w, r, id) },
		}
	case is(seg, "login"):
		handlers = map[string]http.HandlerFunc{"POST": a.login}
	case is(seg, "books"):
		handlers = map[string]http.HandlerFunc{"GET": a.listBooks, "POST": a.createBook}
	case is(seg, "loans"):
		handlers = map[string]http.HandlerFunc{"POST": a.createLoan}
	case len(seg) == 3 && seg[0] == "loans" && seg[2] == "return":
		id := parseID(seg[1])
		handlers = map[string]http.HandlerFunc{
			"POST": func(w http.ResponseWriter, r *http.Request) { a.returnLoan(w, r, id) },
		}
	case len(seg) == 3 && seg[0] == "loans" && seg[2] == "renew":
		id := parseID(seg[1])
		handlers = map[string]http.HandlerFunc{
			"POST": func(w http.ResponseWriter, r *http.Request) { a.renewLoan(w, r, id) },
		}
	case is(seg, "reservations"):
		handlers = map[string]http.HandlerFunc{"POST": a.createReservation}
	case len(seg) == 2 && seg[0] == "reservations":
		id := parseID(seg[1])
		handlers = map[string]http.HandlerFunc{
			"DELETE": func(w http.ResponseWriter, r *http.Request) { a.deleteReservation(w, r, id) },
		}
	case is(seg, "me"):
		handlers = map[string]http.HandlerFunc{"GET": a.me}
	default:
		writeErr(w, http.StatusNotFound, "not found")
		return
	}
	h, ok := handlers[r.Method]
	if !ok {
		writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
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

func writeErr(w http.ResponseWriter, status int, msg string) {
	writeJSON(w, status, map[string]string{"error": msg})
}

func serverErr(w http.ResponseWriter, err error) {
	log.Printf("internal error: %v", err)
	writeErr(w, http.StatusInternalServerError, "internal error")
}

func readBody(w http.ResponseWriter, r *http.Request) (map[string]any, bool) {
	data, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 1<<20))
	if err != nil {
		writeErr(w, 400, "unreadable body")
		return nil, false
	}
	dec := json.NewDecoder(bytes.NewReader(data))
	dec.UseNumber()
	var v any
	if err := dec.Decode(&v); err != nil {
		writeErr(w, 400, "invalid JSON")
		return nil, false
	}
	if _, err := dec.Token(); !errors.Is(err, io.EOF) {
		writeErr(w, 400, "invalid JSON: trailing data")
		return nil, false
	}
	m, ok := v.(map[string]any)
	if !ok {
		writeErr(w, 400, "body must be a JSON object")
		return nil, false
	}
	return m, true
}

func reqString(m map[string]any, key string) (string, error) {
	v, ok := m[key]
	if !ok || v == nil {
		return "", fmt.Errorf("%s is required", key)
	}
	s, ok := v.(string)
	if !ok {
		return "", fmt.Errorf("%s must be a string", key)
	}
	return s, nil
}

func strField(m map[string]any, key string, lo, hi int) (string, error) {
	s, err := reqString(m, key)
	if err != nil {
		return "", err
	}
	n := utf8.RuneCountInString(s)
	if n < lo || n > hi {
		return "", fmt.Errorf("%s must be %d-%d characters", key, lo, hi)
	}
	return s, nil
}

func intField(m map[string]any, key string) (int64, error) {
	v, ok := m[key]
	if !ok || v == nil {
		return 0, fmt.Errorf("%s is required", key)
	}
	n, ok := v.(json.Number)
	if !ok {
		return 0, fmt.Errorf("%s must be an integer", key)
	}
	i, err := strconv.ParseInt(n.String(), 10, 64)
	if err != nil {
		return 0, fmt.Errorf("%s must be an integer", key)
	}
	return i, nil
}

func parseDate(s string) (time.Time, bool) {
	if !dateRe.MatchString(s) {
		return time.Time{}, false
	}
	t, err := time.Parse(dateLayout, s)
	if err != nil {
		return time.Time{}, false
	}
	return t, true
}

func validISBN13(s string) bool {
	sum := 0
	for i := 0; i < 13; i++ {
		d := int(s[i] - '0')
		if i%2 == 0 {
			sum += d
		} else {
			sum += 3 * d
		}
	}
	return sum%10 == 0
}

// pwDigest keeps passwords of any allowed length below bcrypt's 72-byte limit.
func pwDigest(pw string) []byte {
	s := sha256.Sum256([]byte(pw))
	return []byte(hex.EncodeToString(s[:]))
}

func newToken() (string, error) {
	b := make([]byte, 32)
	if _, err := rand.Read(b); err != nil {
		return "", err
	}
	return hex.EncodeToString(b), nil
}

func bearerToken(r *http.Request) string {
	h := r.Header.Get("Authorization")
	const p = "Bearer "
	if len(h) > len(p) && strings.EqualFold(h[:len(p)], p) {
		return strings.TrimSpace(h[len(p):])
	}
	return ""
}

// staff checks the admin key. Must be called with the lock not required (no DB use).
func (a *app) staff(w http.ResponseWriter, r *http.Request) bool {
	key := r.Header.Get("X-Admin-Key")
	if a.adminKey == "" || subtle.ConstantTimeCompare([]byte(key), []byte(a.adminKey)) != 1 {
		writeErr(w, http.StatusForbidden, "forbidden")
		return false
	}
	return true
}

// reader authenticates a reader token. Must be called with a.mu held.
func (a *app) reader(w http.ResponseWriter, r *http.Request) (int64, bool) {
	tok := bearerToken(r)
	if tok == "" {
		writeErr(w, 401, "unauthorized")
		return 0, false
	}
	var id int64
	err := a.db.QueryRow("SELECT reader_id FROM sessions WHERE token = ?", tok).Scan(&id)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, 401, "unauthorized")
		return 0, false
	}
	if err != nil {
		serverErr(w, err)
		return 0, false
	}
	return id, true
}

// count runs a scalar query. Must be called with a.mu held.
func (a *app) count(q string, args ...any) (int64, error) {
	var n int64
	err := a.db.QueryRow(q, args...).Scan(&n)
	return n, err
}

// bookState returns the number of copies and the available copies.
func (a *app) bookState(id int64) (copies, avail int64, found bool, err error) {
	err = a.db.QueryRow("SELECT b.copies, "+availExpr+" FROM books b WHERE b.id = ?", id).Scan(&copies, &avail)
	if errors.Is(err, sql.ErrNoRows) {
		return 0, 0, false, nil
	}
	if err != nil {
		return 0, 0, false, err
	}
	return copies, avail, true, nil
}

// owed returns the unpaid fines of a reader.
func (a *app) owed(readerID int64) (int64, error) {
	fines, err := a.count("SELECT COALESCE(SUM(fine), 0) FROM loans WHERE reader_id = ?", readerID)
	if err != nil {
		return 0, err
	}
	paid, err := a.count("SELECT paid FROM readers WHERE id = ?", readerID)
	if err != nil {
		return 0, err
	}
	o := fines - paid
	if o < 0 {
		o = 0
	}
	return o, nil
}

func (a *app) loanByID(id int64) (loanRec, error) {
	return scanLoan(a.db.QueryRow("SELECT "+loanCols+" FROM loans WHERE id = ?", id))
}

func (a *app) loansWhere(q string, args ...any) ([]loanOut, error) {
	rows, err := a.db.Query(q, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := make([]loanOut, 0)
	for rows.Next() {
		l, err := scanLoan(rows)
		if err != nil {
			return nil, err
		}
		out = append(out, l.out())
	}
	return out, rows.Err()
}

func (a *app) resWhere(q string, args ...any) ([]resOut, error) {
	rows, err := a.db.Query(q, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := make([]resOut, 0)
	for rows.Next() {
		var rs resOut
		if err := rows.Scan(&rs.ID, &rs.BookID, &rs.Status); err != nil {
			return nil, err
		}
		out = append(out, rs)
	}
	return out, rows.Err()
}

// assignNext sets aside free copies of a book for the longest waiting readers.
// Must be called with a.mu held.
func (a *app) assignNext(bookID int64) error {
	for {
		_, avail, found, err := a.bookState(bookID)
		if err != nil {
			return err
		}
		if !found || avail <= 0 {
			return nil
		}
		var resID int64
		err = a.db.QueryRow("SELECT id FROM reservations WHERE book_id = ? AND status = 'waiting' ORDER BY id LIMIT 1", bookID).Scan(&resID)
		if errors.Is(err, sql.ErrNoRows) {
			return nil
		}
		if err != nil {
			return err
		}
		if _, err := a.db.Exec("UPDATE reservations SET status = 'ready' WHERE id = ?", resID); err != nil {
			return err
		}
	}
}

// ---------- readers and login ----------

func (a *app) createReader(w http.ResponseWriter, r *http.Request) {
	if !a.staff(w, r) {
		return
	}
	m, ok := readBody(w, r)
	if !ok {
		return
	}
	name, err := strField(m, "name", 1, 80)
	if err != nil {
		writeErr(w, 400, err.Error())
		return
	}
	email, err := strField(m, "email", 1, 100)
	if err != nil {
		writeErr(w, 400, err.Error())
		return
	}
	if !strings.Contains(email, "@") {
		writeErr(w, 400, "email must contain @")
		return
	}
	pw, err := strField(m, "password", 8, 100)
	if err != nil {
		writeErr(w, 400, err.Error())
		return
	}
	hash, err := bcrypt.GenerateFromPassword(pwDigest(pw), bcrypt.DefaultCost)
	if err != nil {
		serverErr(w, err)
		return
	}
	key := strings.ToLower(email)

	a.mu.Lock()
	defer a.mu.Unlock()
	n, err := a.count("SELECT COUNT(*) FROM readers WHERE email_key = ?", key)
	if err != nil {
		serverErr(w, err)
		return
	}
	if n > 0 {
		writeErr(w, 409, "e-mail already registered")
		return
	}
	res, err := a.db.Exec("INSERT INTO readers (name, email, email_key, pass_hash, paid) VALUES (?, ?, ?, ?, 0)",
		name, email, key, string(hash))
	if err != nil {
		serverErr(w, err)
		return
	}
	id, err := res.LastInsertId()
	if err != nil {
		serverErr(w, err)
		return
	}
	writeJSON(w, 201, map[string]any{"id": id, "name": name, "email": email})
}

func (a *app) login(w http.ResponseWriter, r *http.Request) {
	m, ok := readBody(w, r)
	if !ok {
		return
	}
	email, err := reqString(m, "email")
	if err != nil {
		writeErr(w, 400, err.Error())
		return
	}
	pw, err := reqString(m, "password")
	if err != nil {
		writeErr(w, 400, err.Error())
		return
	}

	a.mu.Lock()
	var id int64
	var hash string
	err = a.db.QueryRow("SELECT id, pass_hash FROM readers WHERE email_key = ?", strings.ToLower(email)).Scan(&id, &hash)
	a.mu.Unlock()
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, 401, "wrong e-mail or password")
		return
	}
	if err != nil {
		serverErr(w, err)
		return
	}
	if bcrypt.CompareHashAndPassword([]byte(hash), pwDigest(pw)) != nil {
		writeErr(w, 401, "wrong e-mail or password")
		return
	}
	tok, err := newToken()
	if err != nil {
		serverErr(w, err)
		return
	}
	a.mu.Lock()
	_, err = a.db.Exec("INSERT INTO sessions (token, reader_id) VALUES (?, ?)", tok, id)
	a.mu.Unlock()
	if err != nil {
		serverErr(w, err)
		return
	}
	writeJSON(w, 200, map[string]string{"token": tok})
}

func (a *app) payReader(w http.ResponseWriter, r *http.Request, id int64) {
	if !a.staff(w, r) {
		return
	}
	m, ok := readBody(w, r)
	if !ok {
		return
	}
	amount, err := intField(m, "amount")
	if err != nil {
		writeErr(w, 400, err.Error())
		return
	}
	if amount < 1 {
		writeErr(w, 400, "amount must be at least 1")
		return
	}

	a.mu.Lock()
	defer a.mu.Unlock()
	n, err := a.count("SELECT COUNT(*) FROM readers WHERE id = ?", id)
	if err != nil {
		serverErr(w, err)
		return
	}
	if n == 0 {
		writeErr(w, 404, "reader not found")
		return
	}
	owed, err := a.owed(id)
	if err != nil {
		serverErr(w, err)
		return
	}
	if amount > owed {
		writeErr(w, 409, "payment exceeds amount owed")
		return
	}
	if _, err := a.db.Exec("UPDATE readers SET paid = paid + ? WHERE id = ?", amount, id); err != nil {
		serverErr(w, err)
		return
	}
	writeJSON(w, 200, map[string]int64{"owed": owed - amount})
}

// ---------- books ----------

func (a *app) createBook(w http.ResponseWriter, r *http.Request) {
	if !a.staff(w, r) {
		return
	}
	m, ok := readBody(w, r)
	if !ok {
		return
	}
	raw, err := reqString(m, "isbn")
	if err != nil {
		writeErr(w, 400, err.Error())
		return
	}
	if !isbnRe.MatchString(raw) {
		writeErr(w, 400, "isbn must have 13 digits")
		return
	}
	isbn := strings.ReplaceAll(raw, "-", "")
	if !validISBN13(isbn) {
		writeErr(w, 400, "invalid isbn check digit")
		return
	}
	title, err := strField(m, "title", 1, 200)
	if err != nil {
		writeErr(w, 400, err.Error())
		return
	}
	author, err := strField(m, "author", 1, 200)
	if err != nil {
		writeErr(w, 400, err.Error())
		return
	}
	copies, err := intField(m, "copies")
	if err != nil {
		writeErr(w, 400, err.Error())
		return
	}
	if copies < 1 || copies > 100 {
		writeErr(w, 400, "copies must be 1-100")
		return
	}

	a.mu.Lock()
	defer a.mu.Unlock()
	n, err := a.count("SELECT COUNT(*) FROM books WHERE isbn = ?", isbn)
	if err != nil {
		serverErr(w, err)
		return
	}
	if n > 0 {
		writeErr(w, 409, "isbn already exists")
		return
	}
	res, err := a.db.Exec("INSERT INTO books (isbn, title, author, copies) VALUES (?, ?, ?, ?)", isbn, title, author, copies)
	if err != nil {
		serverErr(w, err)
		return
	}
	id, err := res.LastInsertId()
	if err != nil {
		serverErr(w, err)
		return
	}
	writeJSON(w, 201, bookOut{ID: id, ISBN: isbn, Title: title, Author: author, Copies: copies, Available: copies})
}

func (a *app) listBooks(w http.ResponseWriter, r *http.Request) {
	q := r.URL.Query()
	sortBy := "title"
	if q.Has("sort") {
		sortBy = q.Get("sort")
		if sortBy != "title" && sortBy != "author" {
			writeErr(w, 400, "sort must be title or author")
			return
		}
	}
	search := strings.ToLower(q.Get("q"))
	onlyAvail := false
	if q.Has("available") {
		switch q.Get("available") {
		case "true":
			onlyAvail = true
		case "false":
		default:
			writeErr(w, 400, "available must be true or false")
			return
		}
	}

	a.mu.Lock()
	defer a.mu.Unlock()
	rows, err := a.db.Query("SELECT b.id, b.isbn, b.title, b.author, b.copies, " + availExpr + " FROM books b")
	if err != nil {
		serverErr(w, err)
		return
	}
	list := make([]bookOut, 0)
	for rows.Next() {
		var bk bookOut
		if err := rows.Scan(&bk.ID, &bk.ISBN, &bk.Title, &bk.Author, &bk.Copies, &bk.Available); err != nil {
			rows.Close()
			serverErr(w, err)
			return
		}
		if search != "" && !strings.Contains(strings.ToLower(bk.Title), search) &&
			!strings.Contains(strings.ToLower(bk.Author), search) {
			continue
		}
		if onlyAvail && bk.Available <= 0 {
			continue
		}
		list = append(list, bk)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		serverErr(w, err)
		return
	}
	rows.Close()

	key := func(b bookOut) (string, string) {
		if sortBy == "author" {
			return strings.ToLower(b.Author), strings.ToLower(b.Title)
		}
		return strings.ToLower(b.Title), ""
	}
	sort.Slice(list, func(i, j int) bool {
		ai, ati := key(list[i])
		aj, atj := key(list[j])
		if ai != aj {
			return ai < aj
		}
		if ati != atj {
			return ati < atj
		}
		return list[i].ID < list[j].ID
	})
	writeJSON(w, 200, list)
}

// ---------- loans ----------

func (a *app) createLoan(w http.ResponseWriter, r *http.Request) {
	if !a.staff(w, r) {
		return
	}
	m, ok := readBody(w, r)
	if !ok {
		return
	}
	bookID, err := intField(m, "book_id")
	if err != nil {
		writeErr(w, 400, err.Error())
		return
	}
	readerID, err := intField(m, "reader_id")
	if err != nil {
		writeErr(w, 400, err.Error())
		return
	}
	ds, err := reqString(m, "date")
	if err != nil {
		writeErr(w, 400, err.Error())
		return
	}
	date, ok := parseDate(ds)
	if !ok {
		writeErr(w, 400, "date must be YYYY-MM-DD")
		return
	}

	a.mu.Lock()
	defer a.mu.Unlock()
	_, avail, found, err := a.bookState(bookID)
	if err != nil {
		serverErr(w, err)
		return
	}
	if !found {
		writeErr(w, 404, "book not found")
		return
	}
	n, err := a.count("SELECT COUNT(*) FROM readers WHERE id = ?", readerID)
	if err != nil {
		serverErr(w, err)
		return
	}
	if n == 0 {
		writeErr(w, 404, "reader not found")
		return
	}
	ready, err := a.count("SELECT COUNT(*) FROM reservations WHERE book_id = ? AND reader_id = ? AND status = 'ready'", bookID, readerID)
	if err != nil {
		serverErr(w, err)
		return
	}
	if ready == 0 && avail <= 0 {
		writeErr(w, 409, "no copy available")
		return
	}
	have, err := a.count("SELECT COUNT(*) FROM loans WHERE book_id = ? AND reader_id = ? AND returned IS NULL", bookID, readerID)
	if err != nil {
		serverErr(w, err)
		return
	}
	if have > 0 {
		writeErr(w, 409, "reader already has this book")
		return
	}
	active, err := a.count("SELECT COUNT(*) FROM loans WHERE reader_id = ? AND returned IS NULL", readerID)
	if err != nil {
		serverErr(w, err)
		return
	}
	if active >= maxLoans {
		writeErr(w, 409, "reader has too many books")
		return
	}
	owed, err := a.owed(readerID)
	if err != nil {
		serverErr(w, err)
		return
	}
	if owed > maxOwed {
		writeErr(w, 409, "reader owes too much")
		return
	}

	start := date.Format(dateLayout)
	due := date.AddDate(0, 0, loanDays).Format(dateLayout)
	res, err := a.db.Exec("INSERT INTO loans (book_id, reader_id, date, due, returned, fine, renewals) VALUES (?, ?, ?, ?, NULL, 0, 0)",
		bookID, readerID, start, due)
	if err != nil {
		serverErr(w, err)
		return
	}
	id, err := res.LastInsertId()
	if err != nil {
		serverErr(w, err)
		return
	}
	// Lending to this reader ends any reservation of theirs for this book.
	if _, err := a.db.Exec("DELETE FROM reservations WHERE book_id = ? AND reader_id = ?", bookID, readerID); err != nil {
		serverErr(w, err)
		return
	}
	l, err := a.loanByID(id)
	if err != nil {
		serverErr(w, err)
		return
	}
	writeJSON(w, 201, l.out())
}

func (a *app) returnLoan(w http.ResponseWriter, r *http.Request, id int64) {
	if !a.staff(w, r) {
		return
	}
	m, ok := readBody(w, r)
	if !ok {
		return
	}
	ds, err := reqString(m, "date")
	if err != nil {
		writeErr(w, 400, err.Error())
		return
	}
	date, ok := parseDate(ds)
	if !ok {
		writeErr(w, 400, "date must be YYYY-MM-DD")
		return
	}

	a.mu.Lock()
	defer a.mu.Unlock()
	l, err := a.loanByID(id)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, 404, "loan not found")
		return
	}
	if err != nil {
		serverErr(w, err)
		return
	}
	loanDate, ok := parseDate(l.Date)
	if !ok {
		serverErr(w, fmt.Errorf("corrupt loan date %q", l.Date))
		return
	}
	if date.Before(loanDate) {
		writeErr(w, 400, "return date is before the loan date")
		return
	}
	if l.Returned.Valid {
		writeErr(w, 409, "loan already returned")
		return
	}
	due, ok := parseDate(l.Due)
	if !ok {
		serverErr(w, fmt.Errorf("corrupt due date %q", l.Due))
		return
	}
	var fine int64
	if late := int64(date.Sub(due) / (24 * time.Hour)); late > 0 {
		fine = min(late*finePerDay, maxFine)
	}
	back := date.Format(dateLayout)
	if _, err := a.db.Exec("UPDATE loans SET returned = ?, fine = ? WHERE id = ?", back, fine, id); err != nil {
		serverErr(w, err)
		return
	}
	if err := a.assignNext(l.BookID); err != nil {
		serverErr(w, err)
		return
	}
	l.Returned = sql.NullString{String: back, Valid: true}
	l.Fine = fine
	writeJSON(w, 200, l.out())
}

func (a *app) renewLoan(w http.ResponseWriter, r *http.Request, id int64) {
	a.mu.Lock()
	defer a.mu.Unlock()
	rid, ok := a.reader(w, r)
	if !ok {
		return
	}
	l, err := a.loanByID(id)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, 404, "loan not found")
		return
	}
	if err != nil {
		serverErr(w, err)
		return
	}
	if l.ReaderID != rid {
		writeErr(w, 404, "loan not found")
		return
	}
	if l.Returned.Valid {
		writeErr(w, 409, "loan already returned")
		return
	}
	if l.Renewals >= maxRenewals {
		writeErr(w, 409, "loan already renewed twice")
		return
	}
	waiting, err := a.count("SELECT COUNT(*) FROM reservations WHERE book_id = ? AND status = 'waiting'", l.BookID)
	if err != nil {
		serverErr(w, err)
		return
	}
	if waiting > 0 {
		writeErr(w, 409, "someone is waiting for this book")
		return
	}
	due, ok := parseDate(l.Due)
	if !ok {
		serverErr(w, fmt.Errorf("corrupt due date %q", l.Due))
		return
	}
	newDue := due.AddDate(0, 0, loanDays).Format(dateLayout)
	if _, err := a.db.Exec("UPDATE loans SET due = ?, renewals = renewals + 1 WHERE id = ?", newDue, id); err != nil {
		serverErr(w, err)
		return
	}
	l.Due = newDue
	l.Renewals++
	writeJSON(w, 200, l.out())
}

// ---------- reservations ----------

func (a *app) createReservation(w http.ResponseWriter, r *http.Request) {
	a.mu.Lock()
	defer a.mu.Unlock()
	rid, ok := a.reader(w, r)
	if !ok {
		return
	}
	m, ok := readBody(w, r)
	if !ok {
		return
	}
	bookID, err := intField(m, "book_id")
	if err != nil {
		writeErr(w, 400, err.Error())
		return
	}
	_, avail, found, err := a.bookState(bookID)
	if err != nil {
		serverErr(w, err)
		return
	}
	if !found {
		writeErr(w, 404, "book not found")
		return
	}
	if avail > 0 {
		writeErr(w, 409, "a copy is available")
		return
	}
	have, err := a.count("SELECT COUNT(*) FROM loans WHERE book_id = ? AND reader_id = ? AND returned IS NULL", bookID, rid)
	if err != nil {
		serverErr(w, err)
		return
	}
	if have > 0 {
		writeErr(w, 409, "reader already has this book")
		return
	}
	already, err := a.count("SELECT COUNT(*) FROM reservations WHERE book_id = ? AND reader_id = ?", bookID, rid)
	if err != nil {
		serverErr(w, err)
		return
	}
	if already > 0 {
		writeErr(w, 409, "reader already reserved this book")
		return
	}
	res, err := a.db.Exec("INSERT INTO reservations (book_id, reader_id, status) VALUES (?, ?, 'waiting')", bookID, rid)
	if err != nil {
		serverErr(w, err)
		return
	}
	id, err := res.LastInsertId()
	if err != nil {
		serverErr(w, err)
		return
	}
	writeJSON(w, 201, resOut{ID: id, BookID: bookID, Status: "waiting"})
}

func (a *app) deleteReservation(w http.ResponseWriter, r *http.Request, id int64) {
	a.mu.Lock()
	defer a.mu.Unlock()
	rid, ok := a.reader(w, r)
	if !ok {
		return
	}
	var bookID, readerID int64
	var status string
	err := a.db.QueryRow("SELECT book_id, reader_id, status FROM reservations WHERE id = ?", id).
		Scan(&bookID, &readerID, &status)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, 404, "reservation not found")
		return
	}
	if err != nil {
		serverErr(w, err)
		return
	}
	if readerID != rid {
		writeErr(w, 404, "reservation not found")
		return
	}
	if _, err := a.db.Exec("DELETE FROM reservations WHERE id = ?", id); err != nil {
		serverErr(w, err)
		return
	}
	if status == "ready" {
		if err := a.assignNext(bookID); err != nil {
			serverErr(w, err)
			return
		}
	}
	w.WriteHeader(http.StatusNoContent)
}

// ---------- me ----------

func (a *app) me(w http.ResponseWriter, r *http.Request) {
	a.mu.Lock()
	defer a.mu.Unlock()
	rid, ok := a.reader(w, r)
	if !ok {
		return
	}
	var out meOut
	err := a.db.QueryRow("SELECT id, name, email FROM readers WHERE id = ?", rid).
		Scan(&out.ID, &out.Name, &out.Email)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, 401, "unauthorized")
		return
	}
	if err != nil {
		serverErr(w, err)
		return
	}
	owed, err := a.owed(rid)
	if err != nil {
		serverErr(w, err)
		return
	}
	out.Owed = owed
	out.Loans, err = a.loansWhere("SELECT "+loanCols+" FROM loans WHERE reader_id = ? AND returned IS NULL ORDER BY date, id", rid)
	if err != nil {
		serverErr(w, err)
		return
	}
	out.Reservations, err = a.resWhere("SELECT id, book_id, status FROM reservations WHERE reader_id = ? ORDER BY id", rid)
	if err != nil {
		serverErr(w, err)
		return
	}
	writeJSON(w, 200, out)
}
```