```go
package main

import (
	"crypto/rand"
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

	"golang.org/x/crypto/argon2"
)

const (
	dateLayout = "2006-01-02"
	maxBody    = 1 << 20
	loanDays   = 21
	maxLoans   = 5
	maxOwed    = 500
	finePerDay = 20
	maxFine    = 1000
)

var isbnRe = regexp.MustCompile(`^[0-9](-?[0-9]){12}$`)

var schema = []string{
	`CREATE TABLE IF NOT EXISTS readers (
		id INTEGER PRIMARY KEY AUTOINCREMENT,
		name TEXT NOT NULL,
		email TEXT NOT NULL,
		email_lc TEXT NOT NULL UNIQUE,
		pass_hash TEXT NOT NULL,
		paid INTEGER NOT NULL DEFAULT 0)`,
	`CREATE TABLE IF NOT EXISTS tokens (
		token TEXT PRIMARY KEY,
		reader_id INTEGER NOT NULL)`,
	`CREATE TABLE IF NOT EXISTS books (
		id INTEGER PRIMARY KEY AUTOINCREMENT,
		isbn TEXT NOT NULL UNIQUE,
		title TEXT NOT NULL,
		author TEXT NOT NULL,
		copies INTEGER NOT NULL)`,
	`CREATE TABLE IF NOT EXISTS loans (
		id INTEGER PRIMARY KEY AUTOINCREMENT,
		book_id INTEGER NOT NULL,
		reader_id INTEGER NOT NULL,
		date TEXT NOT NULL,
		due TEXT NOT NULL,
		returned TEXT,
		fine INTEGER NOT NULL DEFAULT 0,
		renewals INTEGER NOT NULL DEFAULT 0)`,
	`CREATE INDEX IF NOT EXISTS loans_book ON loans(book_id, returned)`,
	`CREATE INDEX IF NOT EXISTS loans_reader ON loans(reader_id, returned)`,
	`CREATE TABLE IF NOT EXISTS reservations (
		id INTEGER PRIMARY KEY AUTOINCREMENT,
		book_id INTEGER NOT NULL,
		reader_id INTEGER NOT NULL,
		status TEXT NOT NULL)`,
	`CREATE INDEX IF NOT EXISTS res_book ON reservations(book_id, status)`,
	`CREATE INDEX IF NOT EXISTS res_reader ON reservations(reader_id)`,
}

type App struct {
	mu       sync.Mutex
	db       *sql.DB
	adminKey string
}

// querier is implemented by both *sql.DB and *sql.Tx.
type querier interface {
	Exec(query string, args ...any) (sql.Result, error)
	Query(query string, args ...any) (*sql.Rows, error)
	QueryRow(query string, args ...any) *sql.Row
}

func main() {
	if len(os.Args) != 3 {
		fmt.Fprintln(os.Stderr, "usage: service PORT DATADIR")
		os.Exit(2)
	}
	port, dir := os.Args[1], os.Args[2]
	if err := os.MkdirAll(dir, 0o755); err != nil {
		log.Fatalf("data dir: %v", err)
	}
	dsn := filepath.Join(dir, "library.db") + "?_pragma=busy_timeout(5000)&_pragma=journal_mode(WAL)"
	db, err := sql.Open("sqlite", dsn)
	if err != nil {
		log.Fatalf("open db: %v", err)
	}
	db.SetMaxOpenConns(1)
	for _, s := range schema {
		if _, err := db.Exec(s); err != nil {
			log.Fatalf("schema: %v", err)
		}
	}
	app := &App{db: db, adminKey: os.Getenv("ADMIN_KEY")}
	ln, err := net.Listen("tcp", "127.0.0.1:"+port)
	if err != nil {
		log.Fatalf("listen: %v", err)
	}
	srv := &http.Server{Handler: app, ReadHeaderTimeout: 10 * time.Second}
	log.Fatal(srv.Serve(ln))
}

// ---------- plumbing ----------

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

func decodeBody(w http.ResponseWriter, r *http.Request, v any) bool {
	r.Body = http.MaxBytesReader(w, r.Body, maxBody)
	dec := json.NewDecoder(r.Body)
	if err := dec.Decode(v); err != nil {
		writeErr(w, 400, "invalid JSON body")
		return false
	}
	var rest json.RawMessage
	if err := dec.Decode(&rest); !errors.Is(err, io.EOF) {
		writeErr(w, 400, "invalid JSON body")
		return false
	}
	return true
}

func parseID(s string) (int64, bool) {
	id, err := strconv.ParseInt(s, 10, 64)
	return id, err == nil
}

func lenIn(s string, lo, hi int) bool {
	n := utf8.RuneCountInString(s)
	return n >= lo && n <= hi
}

func parseDate(s string) (time.Time, bool) {
	t, err := time.Parse(dateLayout, s)
	if err != nil || t.Format(dateLayout) != s {
		return time.Time{}, false
	}
	return t, true
}

func dayNum(t time.Time) int64 {
	return t.Unix() / 86400
}

func count(q querier, query string, args ...any) (int64, error) {
	var n int64
	err := q.QueryRow(query, args...).Scan(&n)
	return n, err
}

// availability returns copies minus lent minus set aside.
func availability(q querier, bookID int64) (int64, bool, error) {
	var avail int64
	err := q.QueryRow(`SELECT b.copies
		- (SELECT COUNT(*) FROM loans l WHERE l.book_id = b.id AND l.returned IS NULL)
		- (SELECT COUNT(*) FROM reservations v WHERE v.book_id = b.id AND v.status = 'ready')
		FROM books b WHERE b.id = ?`, bookID).Scan(&avail)
	if errors.Is(err, sql.ErrNoRows) {
		return 0, false, nil
	}
	if err != nil {
		return 0, false, err
	}
	return avail, true, nil
}

// promote sets aside free copies for the longest waiting readers.
func promote(q querier, bookID int64) error {
	for {
		avail, found, err := availability(q, bookID)
		if err != nil {
			return err
		}
		if !found || avail <= 0 {
			return nil
		}
		var wid int64
		err = q.QueryRow("SELECT id FROM reservations WHERE book_id = ? AND status = 'waiting' ORDER BY id LIMIT 1", bookID).Scan(&wid)
		if errors.Is(err, sql.ErrNoRows) {
			return nil
		}
		if err != nil {
			return err
		}
		if _, err := q.Exec("UPDATE reservations SET status = 'ready' WHERE id = ?", wid); err != nil {
			return err
		}
	}
}

func readerOwed(q querier, readerID int64) (int64, error) {
	var owed int64
	err := q.QueryRow(`SELECT COALESCE((SELECT SUM(fine) FROM loans WHERE reader_id = ?), 0) - paid
		FROM readers WHERE id = ?`, readerID, readerID).Scan(&owed)
	return owed, err
}

// ---------- passwords and tokens ----------

func hashPassword(pw string) (string, error) {
	salt := make([]byte, 16)
	if _, err := rand.Read(salt); err != nil {
		return "", err
	}
	key := argon2.IDKey([]byte(pw), salt, 1, 32*1024, 2, 32)
	return hex.EncodeToString(salt) + "$" + hex.EncodeToString(key), nil
}

func checkPassword(pw, stored string) bool {
	parts := strings.SplitN(stored, "$", 2)
	if len(parts) != 2 {
		return false
	}
	salt, err1 := hex.DecodeString(parts[0])
	want, err2 := hex.DecodeString(parts[1])
	if err1 != nil || err2 != nil {
		return false
	}
	got := argon2.IDKey([]byte(pw), salt, 1, 32*1024, 2, 32)
	return subtle.ConstantTimeCompare(got, want) == 1
}

func newToken() (string, error) {
	b := make([]byte, 32)
	if _, err := rand.Read(b); err != nil {
		return "", err
	}
	return hex.EncodeToString(b), nil
}

// ---------- auth ----------

func (a *App) staffOK(r *http.Request) bool {
	if a.adminKey == "" {
		return false
	}
	got := r.Header.Get("X-Admin-Key")
	return subtle.ConstantTimeCompare([]byte(got), []byte(a.adminKey)) == 1
}

func (a *App) readerAuth(w http.ResponseWriter, r *http.Request) (int64, bool) {
	h := r.Header.Get("Authorization")
	const prefix = "bearer "
	if len(h) <= len(prefix) || !strings.EqualFold(h[:len(prefix)], prefix) {
		writeErr(w, 401, "unauthorized")
		return 0, false
	}
	tok := strings.TrimSpace(h[len(prefix):])
	var id int64
	err := a.db.QueryRow("SELECT reader_id FROM tokens WHERE token = ?", tok).Scan(&id)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, 401, "unauthorized")
		return 0, false
	}
	if err != nil {
		serverError(w, err)
		return 0, false
	}
	return id, true
}

// ---------- routing ----------

func (a *App) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	a.mu.Lock()
	defer a.mu.Unlock()

	segs := strings.Split(strings.Trim(r.URL.Path, "/"), "/")
	n := len(segs)
	routes := map[string]http.HandlerFunc{}

	switch {
	case n == 1 && segs[0] == "health":
		routes["GET"] = a.health
	case n == 1 && segs[0] == "readers":
		routes["POST"] = a.createReader
	case n == 1 && segs[0] == "login":
		routes["POST"] = a.login
	case n == 1 && segs[0] == "books":
		routes["GET"] = a.listBooks
		routes["POST"] = a.createBook
	case n == 1 && segs[0] == "loans":
		routes["POST"] = a.createLoan
	case n == 1 && segs[0] == "reservations":
		routes["POST"] = a.createReservation
	case n == 1 && segs[0] == "me":
		routes["GET"] = a.me
	case n == 3 && segs[0] == "readers" && segs[2] == "payments":
		if id, ok := parseID(segs[1]); ok {
			routes["POST"] = func(w http.ResponseWriter, r *http.Request) { a.payment(w, r, id) }
		}
	case n == 3 && segs[0] == "loans" && segs[2] == "return":
		if id, ok := parseID(segs[1]); ok {
			routes["POST"] = func(w http.ResponseWriter, r *http.Request) { a.returnLoan(w, r, id) }
		}
	case n == 3 && segs[0] == "loans" && segs[2] == "renew":
		if id, ok := parseID(segs[1]); ok {
			routes["POST"] = func(w http.ResponseWriter, r *http.Request) { a.renewLoan(w, r, id) }
		}
	case n == 2 && segs[0] == "reservations":
		if id, ok := parseID(segs[1]); ok {
			routes["DELETE"] = func(w http.ResponseWriter, r *http.Request) { a.cancelReservation(w, r, id) }
		}
	}

	if len(routes) == 0 {
		writeErr(w, http.StatusNotFound, "not found")
		return
	}
	h, ok := routes[r.Method]
	if !ok {
		writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
		return
	}
	h(w, r)
}

func (a *App) health(w http.ResponseWriter, r *http.Request) {
	writeJSON(w, 200, map[string]string{"status": "ok"})
}

// ---------- readers and login ----------

func (a *App) createReader(w http.ResponseWriter, r *http.Request) {
	if !a.staffOK(r) {
		writeErr(w, 403, "forbidden")
		return
	}
	var in struct {
		Name     *string `json:"name"`
		Email    *string `json:"email"`
		Password *string `json:"password"`
	}
	if !decodeBody(w, r, &in) {
		return
	}
	if in.Name == nil || in.Email == nil || in.Password == nil {
		writeErr(w, 400, "missing field")
		return
	}
	if !lenIn(*in.Name, 1, 80) {
		writeErr(w, 400, "name must be 1-80 characters")
		return
	}
	if !lenIn(*in.Email, 1, 100) || !strings.Contains(*in.Email, "@") {
		writeErr(w, 400, "invalid e-mail")
		return
	}
	if !lenIn(*in.Password, 8, 100) {
		writeErr(w, 400, "password must be 8-100 characters")
		return
	}
	lc := strings.ToLower(*in.Email)
	n, err := count(a.db, "SELECT COUNT(*) FROM readers WHERE email_lc = ?", lc)
	if err != nil {
		serverError(w, err)
		return
	}
	if n > 0 {
		writeErr(w, 409, "e-mail already registered")
		return
	}
	hash, err := hashPassword(*in.Password)
	if err != nil {
		serverError(w, err)
		return
	}
	res, err := a.db.Exec("INSERT INTO readers(name, email, email_lc, pass_hash) VALUES (?, ?, ?, ?)",
		*in.Name, *in.Email, lc, hash)
	if err != nil {
		serverError(w, err)
		return
	}
	id, err := res.LastInsertId()
	if err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, 201, map[string]any{"id": id, "name": *in.Name, "email": *in.Email})
}

func (a *App) login(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Email    *string `json:"email"`
		Password *string `json:"password"`
	}
	if !decodeBody(w, r, &in) {
		return
	}
	if in.Email == nil || in.Password == nil {
		writeErr(w, 400, "missing field")
		return
	}
	var id int64
	var hash string
	err := a.db.QueryRow("SELECT id, pass_hash FROM readers WHERE email_lc = ?",
		strings.ToLower(*in.Email)).Scan(&id, &hash)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, 401, "wrong e-mail or password")
		return
	}
	if err != nil {
		serverError(w, err)
		return
	}
	if !checkPassword(*in.Password, hash) {
		writeErr(w, 401, "wrong e-mail or password")
		return
	}
	tok, err := newToken()
	if err != nil {
		serverError(w, err)
		return
	}
	if _, err := a.db.Exec("INSERT INTO tokens(token, reader_id) VALUES (?, ?)", tok, id); err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, 200, map[string]string{"token": tok})
}

// ---------- books ----------

type bookOut struct {
	ID        int64  `json:"id"`
	ISBN      string `json:"isbn"`
	Title     string `json:"title"`
	Author    string `json:"author"`
	Copies    int64  `json:"copies"`
	Available int64  `json:"available"`
}

func (a *App) createBook(w http.ResponseWriter, r *http.Request) {
	if !a.staffOK(r) {
		writeErr(w, 403, "forbidden")
		return
	}
	var in struct {
		ISBN   *string `json:"isbn"`
		Title  *string `json:"title"`
		Author *string `json:"author"`
		Copies *int64  `json:"copies"`
	}
	if !decodeBody(w, r, &in) {
		return
	}
	if in.ISBN == nil || in.Title == nil || in.Author == nil || in.Copies == nil {
		writeErr(w, 400, "missing field")
		return
	}
	if !lenIn(*in.Title, 1, 200) || !lenIn(*in.Author, 1, 200) {
		writeErr(w, 400, "title and author must be 1-200 characters")
		return
	}
	if *in.Copies < 1 || *in.Copies > 100 {
		writeErr(w, 400, "copies must be 1-100")
		return
	}
	if !isbnRe.MatchString(*in.ISBN) {
		writeErr(w, 400, "ISBN must have 13 digits")
		return
	}
	isbn := strings.ReplaceAll(*in.ISBN, "-", "")
	sum := 0
	for i := 0; i < 13; i++ {
		d := int(isbn[i] - '0')
		if i%2 == 0 {
			sum += d
		} else {
			sum += 3 * d
		}
	}
	if sum%10 != 0 {
		writeErr(w, 400, "invalid ISBN checksum")
		return
	}
	n, err := count(a.db, "SELECT COUNT(*) FROM books WHERE isbn = ?", isbn)
	if err != nil {
		serverError(w, err)
		return
	}
	if n > 0 {
		writeErr(w, 409, "ISBN already exists")
		return
	}
	res, err := a.db.Exec("INSERT INTO books(isbn, title, author, copies) VALUES (?, ?, ?, ?)",
		isbn, *in.Title, *in.Author, *in.Copies)
	if err != nil {
		serverError(w, err)
		return
	}
	id, err := res.LastInsertId()
	if err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, 201, bookOut{
		ID: id, ISBN: isbn, Title: *in.Title, Author: *in.Author,
		Copies: *in.Copies, Available: *in.Copies,
	})
}

func (a *App) listBooks(w http.ResponseWriter, r *http.Request) {
	q := r.URL.Query()
	sortBy := "title"
	if q.Has("sort") {
		sortBy = q.Get("sort")
		if sortBy != "title" && sortBy != "author" {
			writeErr(w, 400, "sort must be title or author")
			return
		}
	}
	availOnly := false
	if q.Has("available") {
		switch q.Get("available") {
		case "true":
			availOnly = true
		case "false":
		default:
			writeErr(w, 400, "available must be true or false")
			return
		}
	}
	search := strings.ToLower(q.Get("q"))

	rows, err := a.db.Query(`SELECT b.id, b.isbn, b.title, b.author, b.copies,
		b.copies
		- (SELECT COUNT(*) FROM loans l WHERE l.book_id = b.id AND l.returned IS NULL)
		- (SELECT COUNT(*) FROM reservations v WHERE v.book_id = b.id AND v.status = 'ready')
		FROM books b`)
	if err != nil {
		serverError(w, err)
		return
	}
	defer rows.Close()
	list := []bookOut{}
	for rows.Next() {
		var b bookOut
		if err := rows.Scan(&b.ID, &b.ISBN, &b.Title, &b.Author, &b.Copies, &b.Available); err != nil {
			serverError(w, err)
			return
		}
		if search != "" &&
			!strings.Contains(strings.ToLower(b.Title), search) &&
			!strings.Contains(strings.ToLower(b.Author), search) {
			continue
		}
		if availOnly && b.Available <= 0 {
			continue
		}
		list = append(list, b)
	}
	if err := rows.Err(); err != nil {
		serverError(w, err)
		return
	}
	sort.SliceStable(list, func(i, j int) bool {
		ki, kj := strings.ToLower(list[i].Title), strings.ToLower(list[j].Title)
		if sortBy == "author" {
			ki, kj = strings.ToLower(list[i].Author), strings.ToLower(list[j].Author)
		}
		if ki != kj {
			return ki < kj
		}
		return list[i].ID < list[j].ID
	})
	writeJSON(w, 200, list)
}

// ---------- loans ----------

type loanRow struct {
	ID       int64
	BookID   int64
	ReaderID int64
	Date     string
	Due      string
	Returned sql.NullString
	Fine     int64
	Renewals int64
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

func (l loanRow) out() loanOut {
	o := loanOut{
		ID: l.ID, BookID: l.BookID, ReaderID: l.ReaderID,
		Date: l.Date, Due: l.Due, Fine: l.Fine,
	}
	if l.Returned.Valid {
		s := l.Returned.String
		o.Returned = &s
	}
	return o
}

const loanCols = "id, book_id, reader_id, date, due, returned, fine, renewals"

type rowScanner interface {
	Scan(dest ...any) error
}

func scanLoan(s rowScanner) (loanRow, error) {
	var l loanRow
	err := s.Scan(&l.ID, &l.BookID, &l.ReaderID, &l.Date, &l.Due, &l.Returned, &l.Fine, &l.Renewals)
	return l, err
}

func getLoan(q querier, id int64) (loanRow, error) {
	return scanLoan(q.QueryRow("SELECT "+loanCols+" FROM loans WHERE id = ?", id))
}

func (a *App) createLoan(w http.ResponseWriter, r *http.Request) {
	if !a.staffOK(r) {
		writeErr(w, 403, "forbidden")
		return
	}
	var in struct {
		BookID   *int64  `json:"book_id"`
		ReaderID *int64  `json:"reader_id"`
		Date     *string `json:"date"`
	}
	if !decodeBody(w, r, &in) {
		return
	}
	if in.BookID == nil || in.ReaderID == nil || in.Date == nil {
		writeErr(w, 400, "missing field")
		return
	}
	date, ok := parseDate(*in.Date)
	if !ok {
		writeErr(w, 400, "invalid date")
		return
	}
	bookID, readerID := *in.BookID, *in.ReaderID

	tx, err := a.db.Begin()
	if err != nil {
		serverError(w, err)
		return
	}
	defer tx.Rollback()

	avail, found, err := availability(tx, bookID)
	if err != nil {
		serverError(w, err)
		return
	}
	if !found {
		writeErr(w, 404, "book not found")
		return
	}
	n, err := count(tx, "SELECT COUNT(*) FROM readers WHERE id = ?", readerID)
	if err != nil {
		serverError(w, err)
		return
	}
	if n == 0 {
		writeErr(w, 404, "reader not found")
		return
	}
	n, err = count(tx, "SELECT COUNT(*) FROM loans WHERE reader_id = ? AND book_id = ? AND returned IS NULL", readerID, bookID)
	if err != nil {
		serverError(w, err)
		return
	}
	if n > 0 {
		writeErr(w, 409, "reader already has this book")
		return
	}
	n, err = count(tx, "SELECT COUNT(*) FROM loans WHERE reader_id = ? AND returned IS NULL", readerID)
	if err != nil {
		serverError(w, err)
		return
	}
	if n >= maxLoans {
		writeErr(w, 409, "reader has too many books")
		return
	}
	owed, err := readerOwed(tx, readerID)
	if err != nil {
		serverError(w, err)
		return
	}
	if owed > maxOwed {
		writeErr(w, 409, "reader owes too much")
		return
	}
	var resID int64
	hasRes := true
	err = tx.QueryRow("SELECT id FROM reservations WHERE book_id = ? AND reader_id = ? AND status = 'ready' ORDER BY id LIMIT 1",
		bookID, readerID).Scan(&resID)
	if errors.Is(err, sql.ErrNoRows) {
		hasRes = false
	} else if err != nil {
		serverError(w, err)
		return
	}
	if !hasRes && avail <= 0 {
		writeErr(w, 409, "no copy available")
		return
	}
	due := date.AddDate(0, 0, loanDays).Format(dateLayout)
	res, err := tx.Exec("INSERT INTO loans(book_id, reader_id, date, due, returned, fine, renewals) VALUES (?, ?, ?, ?, NULL, 0, 0)",
		bookID, readerID, *in.Date, due)
	if err != nil {
		serverError(w, err)
		return
	}
	lid, err := res.LastInsertId()
	if err != nil {
		serverError(w, err)
		return
	}
	if hasRes {
		if _, err := tx.Exec("DELETE FROM reservations WHERE id = ?", resID); err != nil {
			serverError(w, err)
			return
		}
	}
	if err := tx.Commit(); err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, 201, loanOut{
		ID: lid, BookID: bookID, ReaderID: readerID,
		Date: *in.Date, Due: due, Returned: nil, Fine: 0,
	})
}

func (a *App) returnLoan(w http.ResponseWriter, r *http.Request, id int64) {
	if !a.staffOK(r) {
		writeErr(w, 403, "forbidden")
		return
	}
	var in struct {
		Date *string `json:"date"`
	}
	if !decodeBody(w, r, &in) {
		return
	}
	if in.Date == nil {
		writeErr(w, 400, "missing field")
		return
	}
	ret, ok := parseDate(*in.Date)
	if !ok {
		writeErr(w, 400, "invalid date")
		return
	}
	tx, err := a.db.Begin()
	if err != nil {
		serverError(w, err)
		return
	}
	defer tx.Rollback()

	l, err := getLoan(tx, id)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, 404, "loan not found")
		return
	}
	if err != nil {
		serverError(w, err)
		return
	}
	if l.Returned.Valid {
		writeErr(w, 409, "already returned")
		return
	}
	loanDate, ok := parseDate(l.Date)
	if !ok {
		serverError(w, errors.New("corrupt loan date"))
		return
	}
	if ret.Before(loanDate) {
		writeErr(w, 400, "return date is before loan date")
		return
	}
	due, ok := parseDate(l.Due)
	if !ok {
		serverError(w, errors.New("corrupt due date"))
		return
	}
	var fine int64
	if late := dayNum(ret) - dayNum(due); late > 0 {
		fine = late * finePerDay
		if fine > maxFine {
			fine = maxFine
		}
	}
	if _, err := tx.Exec("UPDATE loans SET returned = ?, fine = ? WHERE id = ?", *in.Date, fine, id); err != nil {
		serverError(w, err)
		return
	}
	if err := promote(tx, l.BookID); err != nil {
		serverError(w, err)
		return
	}
	if err := tx.Commit(); err != nil {
		serverError(w, err)
		return
	}
	l.Returned = sql.NullString{String: *in.Date, Valid: true}
	l.Fine = fine
	writeJSON(w, 200, l.out())
}

func (a *App) renewLoan(w http.ResponseWriter, r *http.Request, id int64) {
	readerID, ok := a.readerAuth(w, r)
	if !ok {
		return
	}
	tx, err := a.db.Begin()
	if err != nil {
		serverError(w, err)
		return
	}
	defer tx.Rollback()

	l, err := getLoan(tx, id)
	if errors.Is(err, sql.ErrNoRows) || (err == nil && l.ReaderID != readerID) {
		writeErr(w, 404, "loan not found")
		return
	}
	if err != nil {
		serverError(w, err)
		return
	}
	if l.Returned.Valid {
		writeErr(w, 409, "loan already returned")
		return
	}
	if l.Renewals >= 2 {
		writeErr(w, 409, "loan already renewed twice")
		return
	}
	n, err := count(tx, "SELECT COUNT(*) FROM reservations WHERE book_id = ?", l.BookID)
	if err != nil {
		serverError(w, err)
		return
	}
	if n > 0 {
		writeErr(w, 409, "someone is waiting for this book")
		return
	}
	due, ok := parseDate(l.Due)
	if !ok {
		serverError(w, errors.New("corrupt due date"))
		return
	}
	newDue := due.AddDate(0, 0, loanDays).Format(dateLayout)
	if _, err := tx.Exec("UPDATE loans SET due = ?, renewals = renewals + 1 WHERE id = ?", newDue, id); err != nil {
		serverError(w, err)
		return
	}
	if err := tx.Commit(); err != nil {
		serverError(w, err)
		return
	}
	l.Due = newDue
	l.Renewals++
	writeJSON(w, 200, l.out())
}

// ---------- payments ----------

func (a *App) payment(w http.ResponseWriter, r *http.Request, readerID int64) {
	if !a.staffOK(r) {
		writeErr(w, 403, "forbidden")
		return
	}
	var in struct {
		Amount *int64 `json:"amount"`
	}
	if !decodeBody(w, r, &in) {
		return
	}
	if in.Amount == nil || *in.Amount < 1 {
		writeErr(w, 400, "amount must be an integer from 1")
		return
	}
	amount := *in.Amount
	tx, err := a.db.Begin()
	if err != nil {
		serverError(w, err)
		return
	}
	defer tx.Rollback()

	n, err := count(tx, "SELECT COUNT(*) FROM readers WHERE id = ?", readerID)
	if err != nil {
		serverError(w, err)
		return
	}
	if n == 0 {
		writeErr(w, 404, "reader not found")
		return
	}
	owed, err := readerOwed(tx, readerID)
	if err != nil {
		serverError(w, err)
		return
	}
	if amount > owed {
		writeErr(w, 409, "payment exceeds amount owed")
		return
	}
	if _, err := tx.Exec("UPDATE readers SET paid = paid + ? WHERE id = ?", amount, readerID); err != nil {
		serverError(w, err)
		return
	}
	if err := tx.Commit(); err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, 200, map[string]int64{"owed": owed - amount})
}

// ---------- reservations ----------

type resOut struct {
	ID     int64  `json:"id"`
	BookID int64  `json:"book_id"`
	Status string `json:"status"`
}

func (a *App) createReservation(w http.ResponseWriter, r *http.Request) {
	readerID, ok := a.readerAuth(w, r)
	if !ok {
		return
	}
	var in struct {
		BookID *int64 `json:"book_id"`
	}
	if !decodeBody(w, r, &in) {
		return
	}
	if in.BookID == nil {
		writeErr(w, 400, "missing field")
		return
	}
	bookID := *in.BookID
	tx, err := a.db.Begin()
	if err != nil {
		serverError(w, err)
		return
	}
	defer tx.Rollback()

	avail, found, err := availability(tx, bookID)
	if err != nil {
		serverError(w, err)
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
	n, err := count(tx, "SELECT COUNT(*) FROM loans WHERE reader_id = ? AND book_id = ? AND returned IS NULL", readerID, bookID)
	if err != nil {
		serverError(w, err)
		return
	}
	if n > 0 {
		writeErr(w, 409, "reader already has this book")
		return
	}
	n, err = count(tx, "SELECT COUNT(*) FROM reservations WHERE reader_id = ? AND book_id = ?", readerID, bookID)
	if err != nil {
		serverError(w, err)
		return
	}
	if n > 0 {
		writeErr(w, 409, "already reserved")
		return
	}
	res, err := tx.Exec("INSERT INTO reservations(book_id, reader_id, status) VALUES (?, ?, 'waiting')", bookID, readerID)
	if err != nil {
		serverError(w, err)
		return
	}
	rid, err := res.LastInsertId()
	if err != nil {
		serverError(w, err)
		return
	}
	if err := tx.Commit(); err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, 201, resOut{ID: rid, BookID: bookID, Status: "waiting"})
}

func (a *App) cancelReservation(w http.ResponseWriter, r *http.Request, id int64) {
	readerID, ok := a.readerAuth(w, r)
	if !ok {
		return
	}
	tx, err := a.db.Begin()
	if err != nil {
		serverError(w, err)
		return
	}
	defer tx.Rollback()

	var bookID int64
	err = tx.QueryRow("SELECT book_id FROM reservations WHERE id = ? AND reader_id = ?", id, readerID).Scan(&bookID)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, 404, "reservation not found")
		return
	}
	if err != nil {
		serverError(w, err)
		return
	}
	if _, err := tx.Exec("DELETE FROM reservations WHERE id = ?", id); err != nil {
		serverError(w, err)
		return
	}
	if err := promote(tx, bookID); err != nil {
		serverError(w, err)
		return
	}
	if err := tx.Commit(); err != nil {
		serverError(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

// ---------- me ----------

func (a *App) me(w http.ResponseWriter, r *http.Request) {
	readerID, ok := a.readerAuth(w, r)
	if !ok {
		return
	}
	var name, email string
	err := a.db.QueryRow("SELECT name, email FROM readers WHERE id = ?", readerID).Scan(&name, &email)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, 401, "unauthorized")
		return
	}
	if err != nil {
		serverError(w, err)
		return
	}
	owed, err := readerOwed(a.db, readerID)
	if err != nil {
		serverError(w, err)
		return
	}

	loans := []loanOut{}
	rows, err := a.db.Query("SELECT "+loanCols+" FROM loans WHERE reader_id = ? AND returned IS NULL ORDER BY date, id", readerID)
	if err != nil {
		serverError(w, err)
		return
	}
	for rows.Next() {
		l, err := scanLoan(rows)
		if err != nil {
			rows.Close()
			serverError(w, err)
			return
		}
		loans = append(loans, l.out())
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		serverError(w, err)
		return
	}
	rows.Close()

	resList := []resOut{}
	rows, err = a.db.Query("SELECT id, book_id, status FROM reservations WHERE reader_id = ? ORDER BY id", readerID)
	if err != nil {
		serverError(w, err)
		return
	}
	for rows.Next() {
		var ro resOut
		if err := rows.Scan(&ro.ID, &ro.BookID, &ro.Status); err != nil {
			rows.Close()
			serverError(w, err)
			return
		}
		resList = append(resList, ro)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		serverError(w, err)
		return
	}
	rows.Close()

	writeJSON(w, 200, map[string]any{
		"id":           readerID,
		"name":         name,
		"email":        email,
		"owed":         owed,
		"loans":        loans,
		"reservations": resList,
	})
}
```