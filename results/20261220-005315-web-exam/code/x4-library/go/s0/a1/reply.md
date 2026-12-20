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
	"io"
	"log"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"sync"
	"time"
	"unicode/utf8"

	"golang.org/x/crypto/bcrypt"
	_ "modernc.org/sqlite"
)

var (
	db       *sql.DB
	adminKey string
	mu       sync.Mutex
)

const (
	dateLayout  = "2006-01-02"
	loanDays    = 21
	finePerDay  = 20
	maxFine     = 1000
	maxOwed     = 500
	maxLoans    = 5
	maxRenewals = 2
)

var schema = []string{
	`CREATE TABLE IF NOT EXISTS readers (
		id INTEGER PRIMARY KEY AUTOINCREMENT,
		name TEXT NOT NULL,
		email TEXT NOT NULL,
		email_key TEXT NOT NULL UNIQUE,
		pass_hash TEXT NOT NULL,
		owed INTEGER NOT NULL DEFAULT 0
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
	`CREATE TABLE IF NOT EXISTS tokens (
		token TEXT PRIMARY KEY,
		reader_id INTEGER NOT NULL
	)`,
}

var isbnRe = regexp.MustCompile(`^[0-9](-?[0-9]){12}$`)

const bookSelect = `SELECT b.id, b.isbn, b.title, b.author, b.copies,
	b.copies
	- (SELECT COUNT(*) FROM loans l WHERE l.book_id = b.id AND l.returned IS NULL)
	- (SELECT COUNT(*) FROM reservations r WHERE r.book_id = b.id AND r.status = 'ready') AS available
	FROM books b`

const loanCols = `id, book_id, reader_id, date, due, returned, fine, renewals`

type scanner interface {
	Scan(dest ...any) error
}

type Book struct {
	ID        int64  `json:"id"`
	ISBN      string `json:"isbn"`
	Title     string `json:"title"`
	Author    string `json:"author"`
	Copies    int64  `json:"copies"`
	Available int64  `json:"available"`
}

type loanRow struct {
	ID        int64
	BookID    int64
	ReaderID  int64
	Date      string
	Due       string
	Returned  sql.NullString
	Fine      int64
	Renewals  int64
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

type resRow struct {
	ID       int64
	BookID   int64
	ReaderID int64
	Status   string
}

type resOut struct {
	ID     int64  `json:"id"`
	BookID int64  `json:"book_id"`
	Status string `json:"status"`
}

type readerRow struct {
	ID    int64
	Name  string
	Email string
	Owed  int64
}

func main() {
	if len(os.Args) < 3 {
		log.Fatal("usage: service PORT DATADIR")
	}
	port := os.Args[1]
	dataDir := os.Args[2]
	adminKey = os.Getenv("ADMIN_KEY")

	if err := os.MkdirAll(dataDir, 0o755); err != nil {
		log.Fatal(err)
	}
	var err error
	db, err = sql.Open("sqlite", filepath.Join(dataDir, "library.db"))
	if err != nil {
		log.Fatal(err)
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
			log.Printf("pragma %s: %v", p, err)
		}
	}
	for _, s := range schema {
		if _, err := db.Exec(s); err != nil {
			log.Fatal(err)
		}
	}

	mux := http.NewServeMux()
	mux.HandleFunc("GET /health", health)
	mux.HandleFunc("POST /readers", createReader)
	mux.HandleFunc("POST /login", login)
	mux.HandleFunc("POST /books", createBook)
	mux.HandleFunc("GET /books", listBooks)
	mux.HandleFunc("POST /loans", createLoan)
	mux.HandleFunc("POST /loans/{id}/return", returnLoan)
	mux.HandleFunc("POST /loans/{id}/renew", renewLoan)
	mux.HandleFunc("POST /readers/{id}/payments", payFines)
	mux.HandleFunc("POST /reservations", createReservation)
	mux.HandleFunc("DELETE /reservations/{id}", deleteReservation)
	mux.HandleFunc("GET /me", handleMe)
	mux.HandleFunc("/", func(w http.ResponseWriter, r *http.Request) {
		writeErr(w, http.StatusNotFound, "not found")
	})

	ln, err := net.Listen("tcp", "127.0.0.1:"+port)
	if err != nil {
		log.Fatal(err)
	}
	log.Fatal(http.Serve(ln, mux))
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

func readJSON(w http.ResponseWriter, r *http.Request, dst any) bool {
	dec := json.NewDecoder(io.LimitReader(r.Body, 1<<20))
	if err := dec.Decode(dst); err != nil {
		writeErr(w, http.StatusBadRequest, "invalid JSON")
		return false
	}
	return true
}

func parseDate(s string) (time.Time, bool) {
	t, err := time.Parse(dateLayout, s)
	if err != nil || t.Format(dateLayout) != s {
		return time.Time{}, false
	}
	return t, true
}

func pathID(r *http.Request) (int64, bool) {
	id, err := strconv.ParseInt(r.PathValue("id"), 10, 64)
	return id, err == nil
}

func runeLen(s string) int {
	return utf8.RuneCountInString(s)
}

func requireStaff(w http.ResponseWriter, r *http.Request) bool {
	k := r.Header.Get("X-Admin-Key")
	if adminKey == "" || subtle.ConstantTimeCompare([]byte(k), []byte(adminKey)) != 1 {
		writeErr(w, http.StatusForbidden, "forbidden")
		return false
	}
	return true
}

func requireReader(w http.ResponseWriter, r *http.Request) (int64, bool) {
	h := r.Header.Get("Authorization")
	const prefix = "Bearer "
	if len(h) < len(prefix) || !strings.EqualFold(h[:len(prefix)], prefix) {
		writeErr(w, http.StatusUnauthorized, "unauthorized")
		return 0, false
	}
	tok := strings.TrimSpace(h[len(prefix):])
	if tok == "" {
		writeErr(w, http.StatusUnauthorized, "unauthorized")
		return 0, false
	}
	var uid int64
	err := db.QueryRow("SELECT reader_id FROM tokens WHERE token = ?", tok).Scan(&uid)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, http.StatusUnauthorized, "unauthorized")
		return 0, false
	}
	if err != nil {
		serverError(w, err)
		return 0, false
	}
	return uid, true
}

func hashPassword(pw string) (string, error) {
	sum := sha256.Sum256([]byte(pw))
	h, err := bcrypt.GenerateFromPassword([]byte(hex.EncodeToString(sum[:])), bcrypt.DefaultCost)
	return string(h), err
}

func checkPassword(hash, pw string) bool {
	sum := sha256.Sum256([]byte(pw))
	return bcrypt.CompareHashAndPassword([]byte(hash), []byte(hex.EncodeToString(sum[:]))) == nil
}

func newToken() (string, error) {
	b := make([]byte, 32)
	if _, err := rand.Read(b); err != nil {
		return "", err
	}
	return hex.EncodeToString(b), nil
}

func count(query string, args ...any) (int64, error) {
	var n int64
	err := db.QueryRow(query, args...).Scan(&n)
	return n, err
}

func scanBook(s scanner) (Book, error) {
	var b Book
	err := s.Scan(&b.ID, &b.ISBN, &b.Title, &b.Author, &b.Copies, &b.Available)
	return b, err
}

func getBook(id int64) (*Book, error) {
	b, err := scanBook(db.QueryRow(bookSelect+" WHERE b.id = ?", id))
	if errors.Is(err, sql.ErrNoRows) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	return &b, nil
}

func scanLoan(s scanner) (loanRow, error) {
	var l loanRow
	err := s.Scan(&l.ID, &l.BookID, &l.ReaderID, &l.Date, &l.Due, &l.Returned, &l.Fine, &l.Renewals)
	return l, err
}

func getLoan(id int64) (*loanRow, error) {
	l, err := scanLoan(db.QueryRow("SELECT "+loanCols+" FROM loans WHERE id = ?", id))
	if errors.Is(err, sql.ErrNoRows) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	return &l, nil
}

func getReader(id int64) (*readerRow, error) {
	var rr readerRow
	err := db.QueryRow("SELECT id, name, email, owed FROM readers WHERE id = ?", id).
		Scan(&rr.ID, &rr.Name, &rr.Email, &rr.Owed)
	if errors.Is(err, sql.ErrNoRows) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	return &rr, nil
}

func scanRes(s scanner) (resRow, error) {
	var rr resRow
	err := s.Scan(&rr.ID, &rr.BookID, &rr.ReaderID, &rr.Status)
	return rr, err
}

func getRes(id int64) (*resRow, error) {
	rr, err := scanRes(db.QueryRow("SELECT id, book_id, reader_id, status FROM reservations WHERE id = ?", id))
	if errors.Is(err, sql.ErrNoRows) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	return &rr, nil
}

func findReservation(readerID, bookID int64) (*resRow, error) {
	rr, err := scanRes(db.QueryRow(
		"SELECT id, book_id, reader_id, status FROM reservations WHERE reader_id = ? AND book_id = ? ORDER BY id LIMIT 1",
		readerID, bookID))
	if errors.Is(err, sql.ErrNoRows) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	return &rr, nil
}

// promoteNext sets the longest waiting reservation of a book to ready.
func promoteNext(bookID int64) error {
	var id int64
	err := db.QueryRow(
		"SELECT id FROM reservations WHERE book_id = ? AND status = 'waiting' ORDER BY id LIMIT 1",
		bookID).Scan(&id)
	if errors.Is(err, sql.ErrNoRows) {
		return nil
	}
	if err != nil {
		return err
	}
	_, err = db.Exec("UPDATE reservations SET status = 'ready' WHERE id = ?", id)
	return err
}

func listLoans(uid int64) ([]loanOut, error) {
	rows, err := db.Query("SELECT "+loanCols+" FROM loans WHERE reader_id = ? AND returned IS NULL ORDER BY date, id", uid)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []loanOut{}
	for rows.Next() {
		l, err := scanLoan(rows)
		if err != nil {
			return nil, err
		}
		out = append(out, l.out())
	}
	return out, rows.Err()
}

func listReservations(uid int64) ([]resOut, error) {
	rows, err := db.Query("SELECT id, book_id, reader_id, status FROM reservations WHERE reader_id = ? ORDER BY id", uid)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []resOut{}
	for rows.Next() {
		rr, err := scanRes(rows)
		if err != nil {
			return nil, err
		}
		out = append(out, resOut{ID: rr.ID, BookID: rr.BookID, Status: rr.Status})
	}
	return out, rows.Err()
}

// ---------- handlers ----------

func health(w http.ResponseWriter, r *http.Request) {
	writeJSON(w, http.StatusOK, map[string]string{"status": "ok"})
}

type readerIn struct {
	Name     *string `json:"name"`
	Email    *string `json:"email"`
	Password *string `json:"password"`
}

func createReader(w http.ResponseWriter, r *http.Request) {
	if !requireStaff(w, r) {
		return
	}
	var in readerIn
	if !readJSON(w, r, &in) {
		return
	}
	if in.Name == nil || in.Email == nil || in.Password == nil {
		writeErr(w, http.StatusBadRequest, "missing field")
		return
	}
	if n := runeLen(*in.Name); n < 1 || n > 80 {
		writeErr(w, http.StatusBadRequest, "invalid name")
		return
	}
	if n := runeLen(*in.Email); n < 1 || n > 100 || !strings.Contains(*in.Email, "@") {
		writeErr(w, http.StatusBadRequest, "invalid email")
		return
	}
	if n := runeLen(*in.Password); n < 8 || n > 100 {
		writeErr(w, http.StatusBadRequest, "invalid password")
		return
	}
	hash, err := hashPassword(*in.Password)
	if err != nil {
		serverError(w, err)
		return
	}
	key := strings.ToLower(*in.Email)

	mu.Lock()
	defer mu.Unlock()
	n, err := count("SELECT COUNT(*) FROM readers WHERE email_key = ?", key)
	if err != nil {
		serverError(w, err)
		return
	}
	if n > 0 {
		writeErr(w, http.StatusConflict, "e-mail already registered")
		return
	}
	res, err := db.Exec("INSERT INTO readers(name, email, email_key, pass_hash, owed) VALUES(?, ?, ?, ?, 0)",
		*in.Name, *in.Email, key, hash)
	if err != nil {
		serverError(w, err)
		return
	}
	id, _ := res.LastInsertId()
	writeJSON(w, http.StatusCreated, map[string]any{"id": id, "name": *in.Name, "email": *in.Email})
}

func login(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Email    *string `json:"email"`
		Password *string `json:"password"`
	}
	if !readJSON(w, r, &in) {
		return
	}
	if in.Email == nil || in.Password == nil {
		writeErr(w, http.StatusBadRequest, "missing field")
		return
	}
	var uid int64
	var hash string
	mu.Lock()
	err := db.QueryRow("SELECT id, pass_hash FROM readers WHERE email_key = ?",
		strings.ToLower(*in.Email)).Scan(&uid, &hash)
	mu.Unlock()
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, http.StatusUnauthorized, "wrong e-mail or password")
		return
	}
	if err != nil {
		serverError(w, err)
		return
	}
	if !checkPassword(hash, *in.Password) {
		writeErr(w, http.StatusUnauthorized, "wrong e-mail or password")
		return
	}
	tok, err := newToken()
	if err != nil {
		serverError(w, err)
		return
	}
	mu.Lock()
	_, err = db.Exec("INSERT INTO tokens(token, reader_id) VALUES(?, ?)", tok, uid)
	mu.Unlock()
	if err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]string{"token": tok})
}

type bookIn struct {
	ISBN   *string `json:"isbn"`
	Title  *string `json:"title"`
	Author *string `json:"author"`
	Copies *int64  `json:"copies"`
}

// validISBN checks the format and the ISBN-13 checksum and returns the digits only.
func validISBN(s string) (string, bool) {
	if !isbnRe.MatchString(s) {
		return "", false
	}
	digits := strings.ReplaceAll(s, "-", "")
	sum := 0
	for i := 0; i < 13; i++ {
		d := int(digits[i] - '0')
		if i%2 == 0 {
			sum += d
		} else {
			sum += 3 * d
		}
	}
	return digits, sum%10 == 0
}

func createBook(w http.ResponseWriter, r *http.Request) {
	if !requireStaff(w, r) {
		return
	}
	var in bookIn
	if !readJSON(w, r, &in) {
		return
	}
	if in.ISBN == nil || in.Title == nil || in.Author == nil || in.Copies == nil {
		writeErr(w, http.StatusBadRequest, "missing field")
		return
	}
	digits, ok := validISBN(*in.ISBN)
	if !ok {
		writeErr(w, http.StatusBadRequest, "invalid ISBN")
		return
	}
	if n := runeLen(*in.Title); n < 1 || n > 200 {
		writeErr(w, http.StatusBadRequest, "invalid title")
		return
	}
	if n := runeLen(*in.Author); n < 1 || n > 200 {
		writeErr(w, http.StatusBadRequest, "invalid author")
		return
	}
	if *in.Copies < 1 || *in.Copies > 100 {
		writeErr(w, http.StatusBadRequest, "invalid copies")
		return
	}

	mu.Lock()
	defer mu.Unlock()
	n, err := count("SELECT COUNT(*) FROM books WHERE isbn = ?", digits)
	if err != nil {
		serverError(w, err)
		return
	}
	if n > 0 {
		writeErr(w, http.StatusConflict, "ISBN already exists")
		return
	}
	res, err := db.Exec("INSERT INTO books(isbn, title, author, copies) VALUES(?, ?, ?, ?)",
		digits, *in.Title, *in.Author, *in.Copies)
	if err != nil {
		serverError(w, err)
		return
	}
	id, _ := res.LastInsertId()
	book, err := getBook(id)
	if err != nil || book == nil {
		serverError(w, errors.New("book vanished after insert"))
		return
	}
	writeJSON(w, http.StatusCreated, book)
}

func listBooks(w http.ResponseWriter, r *http.Request) {
	q := r.URL.Query()
	order := "b.title COLLATE NOCASE, b.id"
	if q.Has("sort") {
		switch q.Get("sort") {
		case "title":
			order = "b.title COLLATE NOCASE, b.id"
		case "author":
			order = "b.author COLLATE NOCASE, b.id"
		default:
			writeErr(w, http.StatusBadRequest, "invalid sort")
			return
		}
	}
	onlyAvail := false
	if q.Has("available") {
		switch q.Get("available") {
		case "true":
			onlyAvail = true
		case "false":
			onlyAvail = false
		default:
			writeErr(w, http.StatusBadRequest, "invalid available")
			return
		}
	}
	search := strings.ToLower(q.Get("q"))

	mu.Lock()
	defer mu.Unlock()
	rows, err := db.Query(bookSelect + " ORDER BY " + order)
	if err != nil {
		serverError(w, err)
		return
	}
	defer rows.Close()
	books := []Book{}
	for rows.Next() {
		b, err := scanBook(rows)
		if err != nil {
			serverError(w, err)
			return
		}
		if search != "" &&
			!strings.Contains(strings.ToLower(b.Title), search) &&
			!strings.Contains(strings.ToLower(b.Author), search) {
			continue
		}
		if onlyAvail && b.Available <= 0 {
			continue
		}
		books = append(books, b)
	}
	if err := rows.Err(); err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, books)
}

type loanIn struct {
	BookID   *int64  `json:"book_id"`
	ReaderID *int64  `json:"reader_id"`
	Date     *string `json:"date"`
}

func createLoan(w http.ResponseWriter, r *http.Request) {
	if !requireStaff(w, r) {
		return
	}
	var in loanIn
	if !readJSON(w, r, &in) {
		return
	}
	if in.BookID == nil || in.ReaderID == nil || in.Date == nil {
		writeErr(w, http.StatusBadRequest, "missing field")
		return
	}
	if _, ok := parseDate(*in.Date); !ok {
		writeErr(w, http.StatusBadRequest, "invalid date")
		return
	}

	mu.Lock()
	defer mu.Unlock()
	book, err := getBook(*in.BookID)
	if err != nil {
		serverError(w, err)
		return
	}
	if book == nil {
		writeErr(w, http.StatusNotFound, "book not found")
		return
	}
	reader, err := getReader(*in.ReaderID)
	if err != nil {
		serverError(w, err)
		return
	}
	if reader == nil {
		writeErr(w, http.StatusNotFound, "reader not found")
		return
	}
	if reader.Owed > maxOwed {
		writeErr(w, http.StatusConflict, "reader owes too much")
		return
	}
	active, err := count("SELECT COUNT(*) FROM loans WHERE reader_id = ? AND returned IS NULL", reader.ID)
	if err != nil {
		serverError(w, err)
		return
	}
	if active >= maxLoans {
		writeErr(w, http.StatusConflict, "reader has too many books")
		return
	}
	hasBook, err := count("SELECT COUNT(*) FROM loans WHERE reader_id = ? AND book_id = ? AND returned IS NULL",
		reader.ID, book.ID)
	if err != nil {
		serverError(w, err)
		return
	}
	if hasBook > 0 {
		writeErr(w, http.StatusConflict, "reader already has this book")
		return
	}
	res, err := findReservation(reader.ID, book.ID)
	if err != nil {
		serverError(w, err)
		return
	}
	readyForMe := res != nil && res.Status == "ready"
	if !readyForMe && book.Available <= 0 {
		writeErr(w, http.StatusConflict, "no copy available")
		return
	}

	date, _ := parseDate(*in.Date)
	due := date.AddDate(0, 0, loanDays).Format(dateLayout)
	result, err := db.Exec(
		"INSERT INTO loans(book_id, reader_id, date, due, returned, fine, renewals) VALUES(?, ?, ?, ?, NULL, 0, 0)",
		book.ID, reader.ID, *in.Date, due)
	if err != nil {
		serverError(w, err)
		return
	}
	id, _ := result.LastInsertId()
	if res != nil {
		if _, err := db.Exec("DELETE FROM reservations WHERE id = ?", res.ID); err != nil {
			serverError(w, err)
			return
		}
	}
	loan, err := getLoan(id)
	if err != nil || loan == nil {
		serverError(w, errors.New("loan vanished after insert"))
		return
	}
	writeJSON(w, http.StatusCreated, loan.out())
}

func returnLoan(w http.ResponseWriter, r *http.Request) {
	if !requireStaff(w, r) {
		return
	}
	var in struct {
		Date *string `json:"date"`
	}
	if !readJSON(w, r, &in) {
		return
	}
	if in.Date == nil {
		writeErr(w, http.StatusBadRequest, "missing field")
		return
	}
	ret, ok := parseDate(*in.Date)
	if !ok {
		writeErr(w, http.StatusBadRequest, "invalid date")
		return
	}
	id, ok := pathID(r)
	if !ok {
		writeErr(w, http.StatusNotFound, "loan not found")
		return
	}

	mu.Lock()
	defer mu.Unlock()
	loan, err := getLoan(id)
	if err != nil {
		serverError(w, err)
		return
	}
	if loan == nil {
		writeErr(w, http.StatusNotFound, "loan not found")
		return
	}
	if loan.Returned.Valid {
		writeErr(w, http.StatusConflict, "already returned")
		return
	}
	loanDate, _ := parseDate(loan.Date)
	if ret.Before(loanDate) {
		writeErr(w, http.StatusBadRequest, "return date before loan date")
		return
	}
	due, _ := parseDate(loan.Due)
	var fine int64
	if ret.After(due) {
		days := int64(ret.Sub(due) / (24 * time.Hour))
		fine = days * finePerDay
		if fine > maxFine {
			fine = maxFine
		}
	}
	if _, err := db.Exec("UPDATE loans SET returned = ?, fine = ? WHERE id = ?", *in.Date, fine, id); err != nil {
		serverError(w, err)
		return
	}
	if fine > 0 {
		if _, err := db.Exec("UPDATE readers SET owed = owed + ? WHERE id = ?", fine, loan.ReaderID); err != nil {
			serverError(w, err)
			return
		}
	}
	if err := promoteNext(loan.BookID); err != nil {
		serverError(w, err)
		return
	}
	loan.Returned = sql.NullString{String: *in.Date, Valid: true}
	loan.Fine = fine
	writeJSON(w, http.StatusOK, loan.out())
}

func renewLoan(w http.ResponseWriter, r *http.Request) {
	mu.Lock()
	defer mu.Unlock()
	uid, ok := requireReader(w, r)
	if !ok {
		return
	}
	id, ok := pathID(r)
	if !ok {
		writeErr(w, http.StatusNotFound, "loan not found")
		return
	}
	loan, err := getLoan(id)
	if err != nil {
		serverError(w, err)
		return
	}
	if loan == nil || loan.ReaderID != uid {
		writeErr(w, http.StatusNotFound, "loan not found")
		return
	}
	if loan.Returned.Valid {
		writeErr(w, http.StatusConflict, "already returned")
		return
	}
	if loan.Renewals >= maxRenewals {
		writeErr(w, http.StatusConflict, "already renewed twice")
		return
	}
	waiting, err := count("SELECT COUNT(*) FROM reservations WHERE book_id = ? AND status = 'waiting'", loan.BookID)
	if err != nil {
		serverError(w, err)
		return
	}
	if waiting > 0 {
		writeErr(w, http.StatusConflict, "someone is waiting for this book")
		return
	}
	due, _ := parseDate(loan.Due)
	newDue := due.AddDate(0, 0, loanDays).Format(dateLayout)
	if _, err := db.Exec("UPDATE loans SET due = ?, renewals = renewals + 1 WHERE id = ?", newDue, id); err != nil {
		serverError(w, err)
		return
	}
	loan.Due = newDue
	loan.Renewals++
	writeJSON(w, http.StatusOK, loan.out())
}

func payFines(w http.ResponseWriter, r *http.Request) {
	if !requireStaff(w, r) {
		return
	}
	var in struct {
		Amount *int64 `json:"amount"`
	}
	if !readJSON(w, r, &in) {
		return
	}
	if in.Amount == nil || *in.Amount < 1 {
		writeErr(w, http.StatusBadRequest, "invalid amount")
		return
	}
	id, ok := pathID(r)
	if !ok {
		writeErr(w, http.StatusNotFound, "reader not found")
		return
	}

	mu.Lock()
	defer mu.Unlock()
	reader, err := getReader(id)
	if err != nil {
		serverError(w, err)
		return
	}
	if reader == nil {
		writeErr(w, http.StatusNotFound, "reader not found")
		return
	}
	if *in.Amount > reader.Owed {
		writeErr(w, http.StatusConflict, "amount exceeds what is owed")
		return
	}
	newOwed := reader.Owed - *in.Amount
	if _, err := db.Exec("UPDATE readers SET owed = ? WHERE id = ?", newOwed, id); err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]int64{"owed": newOwed})
}

func createReservation(w http.ResponseWriter, r *http.Request) {
	mu.Lock()
	defer mu.Unlock()
	uid, ok := requireReader(w, r)
	if !ok {
		return
	}
	var in struct {
		BookID *int64 `json:"book_id"`
	}
	if !readJSON(w, r, &in) {
		return
	}
	if in.BookID == nil {
		writeErr(w, http.StatusBadRequest, "missing field")
		return
	}
	book, err := getBook(*in.BookID)
	if err != nil {
		serverError(w, err)
		return
	}
	if book == nil {
		writeErr(w, http.StatusNotFound, "book not found")
		return
	}
	if book.Available > 0 {
		writeErr(w, http.StatusConflict, "a copy is available")
		return
	}
	hasBook, err := count("SELECT COUNT(*) FROM loans WHERE reader_id = ? AND book_id = ? AND returned IS NULL", uid, book.ID)
	if err != nil {
		serverError(w, err)
		return
	}
	if hasBook > 0 {
		writeErr(w, http.StatusConflict, "you already have this book")
		return
	}
	existing, err := findReservation(uid, book.ID)
	if err != nil {
		serverError(w, err)
		return
	}
	if existing != nil {
		writeErr(w, http.StatusConflict, "already reserved")
		return
	}
	result, err := db.Exec("INSERT INTO reservations(book_id, reader_id, status) VALUES(?, ?, 'waiting')", book.ID, uid)
	if err != nil {
		serverError(w, err)
		return
	}
	id, _ := result.LastInsertId()
	writeJSON(w, http.StatusCreated, resOut{ID: id, BookID: book.ID, Status: "waiting"})
}

func deleteReservation(w http.ResponseWriter, r *http.Request) {
	mu.Lock()
	defer mu.Unlock()
	uid, ok := requireReader(w, r)
	if !ok {
		return
	}
	id, ok := pathID(r)
	if !ok {
		writeErr(w, http.StatusNotFound, "reservation not found")
		return
	}
	res, err := getRes(id)
	if err != nil {
		serverError(w, err)
		return
	}
	if res == nil || res.ReaderID != uid {
		writeErr(w, http.StatusNotFound, "reservation not found")
		return
	}
	if _, err := db.Exec("DELETE FROM reservations WHERE id = ?", id); err != nil {
		serverError(w, err)
		return
	}
	if res.Status == "ready" {
		if err := promoteNext(res.BookID); err != nil {
			serverError(w, err)
			return
		}
	}
	w.WriteHeader(http.StatusNoContent)
}

func handleMe(w http.ResponseWriter, r *http.Request) {
	mu.Lock()
	defer mu.Unlock()
	uid, ok := requireReader(w, r)
	if !ok {
		return
	}
	reader, err := getReader(uid)
	if err != nil {
		serverError(w, err)
		return
	}
	if reader == nil {
		writeErr(w, http.StatusNotFound, "reader not found")
		return
	}
	loans, err := listLoans(uid)
	if err != nil {
		serverError(w, err)
		return
	}
	reservations, err := listReservations(uid)
	if err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{
		"id":           reader.ID,
		"name":         reader.Name,
		"email":        reader.Email,
		"owed":         reader.Owed,
		"loans":        loans,
		"reservations": reservations,
	})
}
```