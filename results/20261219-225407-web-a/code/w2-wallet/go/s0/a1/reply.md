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
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"sync"
	"time"
	"unicode/utf8"

	"golang.org/x/crypto/argon2"
	_ "modernc.org/sqlite"
)

const (
	maxBalance = 1000000000
	maxAmount  = 100000000
	maxNoteLen = 200
)

var (
	db         *sql.DB
	writeMu    sync.Mutex
	usernameRe = regexp.MustCompile(`^[A-Za-z0-9_]{3,30}$`)
	intRe      = regexp.MustCompile(`^-?(0|[1-9][0-9]*)$`)
	digitsRe   = regexp.MustCompile(`^[0-9]+$`)
)

var schema = []string{
	`CREATE TABLE IF NOT EXISTS users (
		username TEXT PRIMARY KEY,
		password_hash TEXT NOT NULL,
		balance INTEGER NOT NULL DEFAULT 0,
		created_at INTEGER NOT NULL
	)`,
	`CREATE TABLE IF NOT EXISTS sessions (
		token TEXT PRIMARY KEY,
		username TEXT NOT NULL,
		created_at INTEGER NOT NULL
	)`,
	`CREATE TABLE IF NOT EXISTS transfers (
		id INTEGER PRIMARY KEY AUTOINCREMENT,
		from_user TEXT NOT NULL,
		to_user TEXT NOT NULL,
		amount INTEGER NOT NULL,
		note TEXT NOT NULL,
		created_at INTEGER NOT NULL,
		idem_key TEXT
	)`,
	`CREATE UNIQUE INDEX IF NOT EXISTS transfers_idem ON transfers (from_user, idem_key)`,
	`CREATE INDEX IF NOT EXISTS transfers_from ON transfers (from_user)`,
	`CREATE INDEX IF NOT EXISTS transfers_to ON transfers (to_user)`,
}

type transferOut struct {
	ID        int64  `json:"id"`
	From      string `json:"from"`
	To        string `json:"to"`
	Amount    int64  `json:"amount"`
	Note      string `json:"note"`
	CreatedAt int64  `json:"created_at"`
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

func readObject(r *http.Request) (map[string]json.RawMessage, error) {
	body, err := io.ReadAll(io.LimitReader(r.Body, 1<<20))
	if err != nil {
		return nil, errors.New("cannot read body")
	}
	var m map[string]json.RawMessage
	if err := json.Unmarshal(body, &m); err != nil || m == nil {
		return nil, errors.New("body must be a JSON object")
	}
	return m, nil
}

func isNull(raw json.RawMessage) bool {
	return strings.TrimSpace(string(raw)) == "null"
}

func reqString(m map[string]json.RawMessage, key string) (string, error) {
	raw, ok := m[key]
	if !ok {
		return "", fmt.Errorf("%s is required", key)
	}
	if isNull(raw) {
		return "", fmt.Errorf("%s must not be null", key)
	}
	var s string
	if err := json.Unmarshal(raw, &s); err != nil {
		return "", fmt.Errorf("%s must be a string", key)
	}
	return s, nil
}

func reqAmount(m map[string]json.RawMessage, key string) (int64, error) {
	raw, ok := m[key]
	if !ok {
		return 0, fmt.Errorf("%s is required", key)
	}
	s := strings.TrimSpace(string(raw))
	if !intRe.MatchString(s) {
		return 0, fmt.Errorf("%s must be an integer", key)
	}
	n, err := strconv.ParseInt(s, 10, 64)
	if err != nil || n < 1 || n > maxAmount {
		return 0, fmt.Errorf("%s is out of range", key)
	}
	return n, nil
}

func optNote(m map[string]json.RawMessage) (string, error) {
	raw, ok := m["note"]
	if !ok {
		return "", nil
	}
	if isNull(raw) {
		return "", errors.New("note must not be null")
	}
	var s string
	if err := json.Unmarshal(raw, &s); err != nil {
		return "", errors.New("note must be a string")
	}
	if utf8.RuneCountInString(s) > maxNoteLen {
		return "", errors.New("note is too long")
	}
	return s, nil
}

func newToken() string {
	b := make([]byte, 32)
	if _, err := rand.Read(b); err != nil {
		panic(err)
	}
	return hex.EncodeToString(b)
}

func hashPassword(pw string) string {
	salt := make([]byte, 16)
	if _, err := rand.Read(salt); err != nil {
		panic(err)
	}
	key := argon2.IDKey([]byte(pw), salt, 1, 32*1024, 4, 32)
	return hex.EncodeToString(salt) + "$" + hex.EncodeToString(key)
}

func checkPassword(pw, stored string) bool {
	parts := strings.SplitN(stored, "$", 2)
	if len(parts) != 2 {
		return false
	}
	salt, err1 := hex.DecodeString(parts[0])
	want, err2 := hex.DecodeString(parts[1])
	if err1 != nil || err2 != nil || len(want) == 0 {
		return false
	}
	key := argon2.IDKey([]byte(pw), salt, 1, 32*1024, 4, uint32(len(want)))
	return subtle.ConstantTimeCompare(key, want) == 1
}

func authUser(r *http.Request) (string, bool) {
	h := r.Header.Get("Authorization")
	const prefix = "bearer "
	if len(h) <= len(prefix) || !strings.EqualFold(h[:len(prefix)], prefix) {
		return "", false
	}
	tok := strings.TrimSpace(h[len(prefix):])
	if tok == "" {
		return "", false
	}
	var user string
	if err := db.QueryRow("SELECT username FROM sessions WHERE token = ?", tok).Scan(&user); err != nil {
		return "", false
	}
	return user, true
}

func requireUser(w http.ResponseWriter, r *http.Request) (string, bool) {
	user, ok := authUser(r)
	if !ok {
		writeErr(w, http.StatusUnauthorized, "unauthorized")
		return "", false
	}
	return user, true
}

func allowMethod(w http.ResponseWriter, r *http.Request, method string) bool {
	if r.Method != method {
		w.Header().Set("Allow", method)
		writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
		return false
	}
	return true
}

// ---------- handlers ----------

func handleRegister(w http.ResponseWriter, r *http.Request) {
	m, err := readObject(r)
	if err != nil {
		writeErr(w, 400, err.Error())
		return
	}
	username, err := reqString(m, "username")
	if err != nil {
		writeErr(w, 400, err.Error())
		return
	}
	password, err := reqString(m, "password")
	if err != nil {
		writeErr(w, 400, err.Error())
		return
	}
	if !usernameRe.MatchString(username) {
		writeErr(w, 400, "invalid username")
		return
	}
	pl := utf8.RuneCountInString(password)
	if pl < 8 || pl > 200 {
		writeErr(w, 400, "password must have 8 to 200 characters")
		return
	}
	hash := hashPassword(password)

	writeMu.Lock()
	defer writeMu.Unlock()
	var cnt int
	if err := db.QueryRow("SELECT COUNT(*) FROM users WHERE username = ?", username).Scan(&cnt); err != nil {
		writeErr(w, 500, "internal error")
		return
	}
	if cnt > 0 {
		writeErr(w, 409, "username already taken")
		return
	}
	if _, err := db.Exec("INSERT INTO users (username, password_hash, balance, created_at) VALUES (?, ?, 0, ?)",
		username, hash, time.Now().UnixMilli()); err != nil {
		writeErr(w, 500, "internal error")
		return
	}
	writeJSON(w, 201, map[string]any{"username": username, "balance": 0})
}

func handleLogin(w http.ResponseWriter, r *http.Request) {
	m, err := readObject(r)
	if err != nil {
		writeErr(w, 400, err.Error())
		return
	}
	username, err := reqString(m, "username")
	if err != nil {
		writeErr(w, 400, err.Error())
		return
	}
	password, err := reqString(m, "password")
	if err != nil {
		writeErr(w, 400, err.Error())
		return
	}
	var stored string
	err = db.QueryRow("SELECT password_hash FROM users WHERE username = ?", username).Scan(&stored)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, 401, "invalid username or password")
		return
	}
	if err != nil {
		writeErr(w, 500, "internal error")
		return
	}
	if !checkPassword(password, stored) {
		writeErr(w, 401, "invalid username or password")
		return
	}
	tok := newToken()
	writeMu.Lock()
	defer writeMu.Unlock()
	if _, err := db.Exec("INSERT INTO sessions (token, username, created_at) VALUES (?, ?, ?)",
		tok, username, time.Now().UnixMilli()); err != nil {
		writeErr(w, 500, "internal error")
		return
	}
	writeJSON(w, 200, map[string]string{"token": tok})
}

func handleAccount(w http.ResponseWriter, r *http.Request, user string) {
	var bal int64
	if err := db.QueryRow("SELECT balance FROM users WHERE username = ?", user).Scan(&bal); err != nil {
		writeErr(w, 500, "internal error")
		return
	}
	writeJSON(w, 200, map[string]any{"username": user, "balance": bal})
}

func handleDeposit(w http.ResponseWriter, r *http.Request, user string) {
	m, err := readObject(r)
	if err != nil {
		writeErr(w, 400, err.Error())
		return
	}
	amount, err := reqAmount(m, "amount")
	if err != nil {
		writeErr(w, 400, err.Error())
		return
	}
	writeMu.Lock()
	defer writeMu.Unlock()
	tx, err := db.Begin()
	if err != nil {
		writeErr(w, 500, "internal error")
		return
	}
	defer tx.Rollback()
	var bal int64
	if err := tx.QueryRow("SELECT balance FROM users WHERE username = ?", user).Scan(&bal); err != nil {
		writeErr(w, 500, "internal error")
		return
	}
	if bal+amount > maxBalance {
		writeErr(w, 409, "balance would exceed the maximum")
		return
	}
	nb := bal + amount
	if _, err := tx.Exec("UPDATE users SET balance = ? WHERE username = ?", nb, user); err != nil {
		writeErr(w, 500, "internal error")
		return
	}
	if err := tx.Commit(); err != nil {
		writeErr(w, 500, "internal error")
		return
	}
	writeJSON(w, 201, map[string]any{"amount": amount, "balance": nb})
}

func handleCreateTransfer(w http.ResponseWriter, r *http.Request, user string) {
	var key *string
	if vals, ok := r.Header["Idempotency-Key"]; ok {
		k := ""
		if len(vals) > 0 {
			k = vals[0]
		}
		n := utf8.RuneCountInString(k)
		if n < 1 || n > 100 {
			writeErr(w, 400, "Idempotency-Key must have 1 to 100 characters")
			return
		}
		key = &k
	}
	m, err := readObject(r)
	if err != nil {
		writeErr(w, 400, err.Error())
		return
	}
	to, err := reqString(m, "to")
	if err != nil {
		writeErr(w, 400, err.Error())
		return
	}
	amount, err := reqAmount(m, "amount")
	if err != nil {
		writeErr(w, 400, err.Error())
		return
	}
	note, err := optNote(m)
	if err != nil {
		writeErr(w, 400, err.Error())
		return
	}
	if to == user {
		writeErr(w, 400, "cannot send money to yourself")
		return
	}

	writeMu.Lock()
	defer writeMu.Unlock()
	tx, err := db.Begin()
	if err != nil {
		writeErr(w, 500, "internal error")
		return
	}
	defer tx.Rollback()

	if key != nil {
		var t transferOut
		err := tx.QueryRow(`SELECT id, from_user, to_user, amount, note, created_at
			FROM transfers WHERE from_user = ? AND idem_key = ?`, user, *key).
			Scan(&t.ID, &t.From, &t.To, &t.Amount, &t.Note, &t.CreatedAt)
		switch {
		case err == nil:
			if t.To == to && t.Amount == amount && t.Note == note {
				writeJSON(w, 201, t)
			} else {
				writeErr(w, 422, "Idempotency-Key was already used with different parameters")
			}
			return
		case errors.Is(err, sql.ErrNoRows):
			// no earlier transfer with this key
		default:
			writeErr(w, 500, "internal error")
			return
		}
	}

	var recv int64
	err = tx.QueryRow("SELECT balance FROM users WHERE username = ?", to).Scan(&recv)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, 404, "recipient not found")
		return
	}
	if err != nil {
		writeErr(w, 500, "internal error")
		return
	}
	var sender int64
	if err := tx.QueryRow("SELECT balance FROM users WHERE username = ?", user).Scan(&sender); err != nil {
		writeErr(w, 500, "internal error")
		return
	}
	if sender < amount {
		writeErr(w, 409, "insufficient funds")
		return
	}
	if recv+amount > maxBalance {
		writeErr(w, 409, "receiver balance would exceed the maximum")
		return
	}
	if _, err := tx.Exec("UPDATE users SET balance = balance - ? WHERE username = ?", amount, user); err != nil {
		writeErr(w, 500, "internal error")
		return
	}
	if _, err := tx.Exec("UPDATE users SET balance = balance + ? WHERE username = ?", amount, to); err != nil {
		writeErr(w, 500, "internal error")
		return
	}
	now := time.Now().UnixMilli()
	var keyVal any
	if key != nil {
		keyVal = *key
	}
	res, err := tx.Exec(`INSERT INTO transfers (from_user, to_user, amount, note, created_at, idem_key)
		VALUES (?, ?, ?, ?, ?, ?)`, user, to, amount, note, now, keyVal)
	if err != nil {
		writeErr(w, 500, "internal error")
		return
	}
	id, err := res.LastInsertId()
	if err != nil {
		writeErr(w, 500, "internal error")
		return
	}
	if err := tx.Commit(); err != nil {
		writeErr(w, 500, "internal error")
		return
	}
	writeJSON(w, 201, transferOut{ID: id, From: user, To: to, Amount: amount, Note: note, CreatedAt: now})
}

func handleGetTransfer(w http.ResponseWriter, r *http.Request, user string, idStr string) {
	if !digitsRe.MatchString(idStr) {
		writeErr(w, 404, "transfer not found")
		return
	}
	id, err := strconv.ParseInt(idStr, 10, 64)
	if err != nil {
		writeErr(w, 404, "transfer not found")
		return
	}
	var t transferOut
	err = db.QueryRow(`SELECT id, from_user, to_user, amount, note, created_at
		FROM transfers WHERE id = ? AND (from_user = ? OR to_user = ?)`, id, user, user).
		Scan(&t.ID, &t.From, &t.To, &t.Amount, &t.Note, &t.CreatedAt)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, 404, "transfer not found")
		return
	}
	if err != nil {
		writeErr(w, 500, "internal error")
		return
	}
	writeJSON(w, 200, t)
}

func handleListTransfers(w http.ResponseWriter, r *http.Request, user string) {
	q := r.URL.Query()

	direction := "all"
	if q.Has("direction") {
		direction = q.Get("direction")
	}
	switch direction {
	case "in", "out", "all":
	default:
		writeErr(w, 400, "invalid direction")
		return
	}

	sortBy := "created_at"
	if q.Has("sort") {
		sortBy = q.Get("sort")
	}
	switch sortBy {
	case "created_at", "amount":
	default:
		writeErr(w, 400, "invalid sort")
		return
	}

	order := "desc"
	if q.Has("order") {
		order = q.Get("order")
	}
	switch order {
	case "desc", "asc":
	default:
		writeErr(w, 400, "invalid order")
		return
	}

	limit := 50
	if q.Has("limit") {
		v := q.Get("limit")
		if !digitsRe.MatchString(v) {
			writeErr(w, 400, "invalid limit")
			return
		}
		n, err := strconv.Atoi(v)
		if err != nil || n < 1 || n > 100 {
			writeErr(w, 400, "invalid limit")
			return
		}
		limit = n
	}

	offset := 0
	if q.Has("offset") {
		v := q.Get("offset")
		if !digitsRe.MatchString(v) {
			writeErr(w, 400, "invalid offset")
			return
		}
		n, err := strconv.Atoi(v)
		if err != nil {
			writeErr(w, 400, "invalid offset")
			return
		}
		offset = n
	}

	where := []string{"(from_user = ? OR to_user = ?)"}
	args := []any{user, user}
	switch direction {
	case "in":
		where = append(where, "to_user = ?")
		args = append(args, user)
	case "out":
		where = append(where, "from_user = ?")
		args = append(args, user)
	}
	if q.Has("with") {
		other := q.Get("with")
		where = append(where, "((from_user = ? AND to_user = ?) OR (from_user = ? AND to_user = ?))")
		args = append(args, user, other, other, user)
	}

	dir := "DESC"
	if order == "asc" {
		dir = "ASC"
	}
	query := "SELECT id, from_user, to_user, amount, note, created_at FROM transfers WHERE " +
		strings.Join(where, " AND ") +
		" ORDER BY " + sortBy + " " + dir + ", id " + dir +
		" LIMIT ? OFFSET ?"
	args = append(args, limit, offset)

	rows, err := db.Query(query, args...)
	if err != nil {
		writeErr(w, 500, "internal error")
		return
	}
	defer rows.Close()
	list := make([]transferOut, 0)
	for rows.Next() {
		var t transferOut
		if err := rows.Scan(&t.ID, &t.From, &t.To, &t.Amount, &t.Note, &t.CreatedAt); err != nil {
			writeErr(w, 500, "internal error")
			return
		}
		list = append(list, t)
	}
	if err := rows.Err(); err != nil {
		writeErr(w, 500, "internal error")
		return
	}
	writeJSON(w, 200, map[string]any{"transfers": list})
}

// ---------- routing ----------

func route(w http.ResponseWriter, r *http.Request) {
	defer func() {
		if rec := recover(); rec != nil {
			log.Printf("panic: %v", rec)
			writeErr(w, 500, "internal error")
		}
	}()

	p := r.URL.Path
	switch p {
	case "/health":
		if !allowMethod(w, r, http.MethodGet) {
			return
		}
		writeJSON(w, 200, map[string]string{"status": "ok"})
	case "/register":
		if !allowMethod(w, r, http.MethodPost) {
			return
		}
		handleRegister(w, r)
	case "/login":
		if !allowMethod(w, r, http.MethodPost) {
			return
		}
		handleLogin(w, r)
	case "/account":
		if !allowMethod(w, r, http.MethodGet) {
			return
		}
		user, ok := requireUser(w, r)
		if !ok {
			return
		}
		handleAccount(w, r, user)
	case "/deposits":
		if !allowMethod(w, r, http.MethodPost) {
			return
		}
		user, ok := requireUser(w, r)
		if !ok {
			return
		}
		handleDeposit(w, r, user)
	case "/transfers":
		switch r.Method {
		case http.MethodGet:
			user, ok := requireUser(w, r)
			if !ok {
				return
			}
			handleListTransfers(w, r, user)
		case http.MethodPost:
			user, ok := requireUser(w, r)
			if !ok {
				return
			}
			handleCreateTransfer(w, r, user)
		default:
			w.Header().Set("Allow", "GET, POST")
			writeErr(w, 405, "method not allowed")
		}
	default:
		if strings.HasPrefix(p, "/transfers/") {
			id := p[len("/transfers/"):]
			if id == "" || strings.Contains(id, "/") {
				writeErr(w, 404, "not found")
				return
			}
			if !allowMethod(w, r, http.MethodGet) {
				return
			}
			user, ok := requireUser(w, r)
			if !ok {
				return
			}
			handleGetTransfer(w, r, user, id)
			return
		}
		writeErr(w, 404, "not found")
	}
}

// ---------- startup ----------

func openDB(dir string) error {
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return err
	}
	var err error
	db, err = sql.Open("sqlite", filepath.Join(dir, "wallet.db"))
	if err != nil {
		return err
	}
	db.SetMaxOpenConns(1)
	db.SetMaxIdleConns(1)
	db.SetConnMaxLifetime(0)
	for _, p := range []string{
		"PRAGMA busy_timeout = 5000",
		"PRAGMA journal_mode = WAL",
		"PRAGMA foreign_keys = ON",
	} {
		if _, err := db.Exec(p); err != nil {
			return err
		}
	}
	for _, s := range schema {
		if _, err := db.Exec(s); err != nil {
			return err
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
	dir := os.Args[2]

	if err := openDB(dir); err != nil {
		log.Fatalf("database: %v", err)
	}

	srv := &http.Server{
		Addr:              "127.0.0.1:" + port,
		Handler:           http.HandlerFunc(route),
		ReadHeaderTimeout: 10 * time.Second,
	}
	log.Fatal(srv.ListenAndServe())
}
```