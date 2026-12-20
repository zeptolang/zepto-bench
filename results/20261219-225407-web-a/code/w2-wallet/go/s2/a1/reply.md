```go
package main

import (
	"bytes"
	"crypto/rand"
	"crypto/subtle"
	"database/sql"
	"encoding/base64"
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
)

var usernameRe = regexp.MustCompile(`^[A-Za-z0-9_]{3,30}$`)

type app struct {
	mu sync.Mutex
	db *sql.DB
}

type transfer struct {
	ID        int64  `json:"id"`
	From      string `json:"from"`
	To        string `json:"to"`
	Amount    int64  `json:"amount"`
	Note      string `json:"note"`
	CreatedAt int64  `json:"created_at"`
}

type scanner interface {
	Scan(dest ...any) error
}

func scanTransfer(s scanner, t *transfer) error {
	return s.Scan(&t.ID, &t.From, &t.To, &t.Amount, &t.Note, &t.CreatedAt)
}

func writeJSON(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(v)
}

func writeErr(w http.ResponseWriter, status int, msg string) {
	writeJSON(w, status, map[string]string{"error": msg})
}

func writeInternal(w http.ResponseWriter, err error) {
	log.Printf("internal error: %v", err)
	writeErr(w, http.StatusInternalServerError, "internal error")
}

// readJSONObject reads the request body and returns it if it is exactly one JSON object.
func readJSONObject(w http.ResponseWriter, r *http.Request) (map[string]any, bool) {
	data, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 1<<20))
	if err != nil {
		return nil, false
	}
	dec := json.NewDecoder(bytes.NewReader(data))
	dec.UseNumber()
	var v any
	if err := dec.Decode(&v); err != nil {
		return nil, false
	}
	if _, err := dec.Token(); err != io.EOF {
		return nil, false
	}
	m, ok := v.(map[string]any)
	if !ok || m == nil {
		return nil, false
	}
	return m, true
}

func getString(m map[string]any, key string) (string, bool) {
	v, ok := m[key]
	if !ok {
		return "", false
	}
	s, ok := v.(string)
	return s, ok
}

func getAmount(m map[string]any, key string) (int64, bool) {
	v, ok := m[key].(json.Number)
	if !ok {
		return 0, false
	}
	n, err := strconv.ParseInt(v.String(), 10, 64)
	if err != nil || n < 1 || n > maxAmount {
		return 0, false
	}
	return n, true
}

func getNote(m map[string]any) (string, bool) {
	v, present := m["note"]
	if !present {
		return "", true
	}
	s, ok := v.(string)
	if !ok || utf8.RuneCountInString(s) > 200 {
		return "", false
	}
	return s, true
}

func parseDigits(s string) (int64, bool) {
	if s == "" {
		return 0, false
	}
	for _, c := range s {
		if c < '0' || c > '9' {
			return 0, false
		}
	}
	n, err := strconv.ParseInt(s, 10, 64)
	if err != nil {
		return 0, false
	}
	return n, true
}

func idemHeader(r *http.Request) (string, bool, bool) {
	vals := r.Header.Values("Idempotency-Key")
	if len(vals) == 0 {
		return "", false, true
	}
	k := vals[0]
	n := utf8.RuneCountInString(k)
	if n < 1 || n > 100 {
		return "", false, false
	}
	return k, true, true
}

func hashPassword(pw string) (string, error) {
	salt := make([]byte, 16)
	if _, err := rand.Read(salt); err != nil {
		return "", err
	}
	key := argon2.IDKey([]byte(pw), salt, 1, 16*1024, 1, 32)
	return hex.EncodeToString(salt) + "$" + hex.EncodeToString(key), nil
}

func verifyPassword(pw, stored string) bool {
	parts := strings.Split(stored, "$")
	if len(parts) != 2 {
		return false
	}
	salt, err := hex.DecodeString(parts[0])
	if err != nil {
		return false
	}
	want, err := hex.DecodeString(parts[1])
	if err != nil {
		return false
	}
	key := argon2.IDKey([]byte(pw), salt, 1, 16*1024, 1, 32)
	return subtle.ConstantTimeCompare(key, want) == 1
}

func newToken() (string, error) {
	b := make([]byte, 32)
	if _, err := rand.Read(b); err != nil {
		return "", err
	}
	return base64.RawURLEncoding.EncodeToString(b), nil
}

func (a *app) currentUser(r *http.Request) (string, bool) {
	h := r.Header.Get("Authorization")
	const prefix = "Bearer "
	if len(h) <= len(prefix) || !strings.EqualFold(h[:len(prefix)], prefix) {
		return "", false
	}
	tok := strings.TrimSpace(h[len(prefix):])
	if tok == "" {
		return "", false
	}
	var user string
	if err := a.db.QueryRow("SELECT username FROM sessions WHERE token = ?", tok).Scan(&user); err != nil {
		return "", false
	}
	return user, true
}

func (a *app) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	p := r.URL.Path
	if p == "/health" {
		if r.Method != http.MethodGet {
			writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
			return
		}
		writeJSON(w, http.StatusOK, map[string]string{"status": "ok"})
		return
	}

	a.mu.Lock()
	defer a.mu.Unlock()

	var allowed string
	var h func(http.ResponseWriter, *http.Request)
	switch {
	case p == "/register":
		allowed, h = http.MethodPost, a.register
	case p == "/login":
		allowed, h = http.MethodPost, a.login
	case p == "/account":
		allowed, h = http.MethodGet, a.account
	case p == "/deposits":
		allowed, h = http.MethodPost, a.deposit
	case p == "/transfers" && r.Method == http.MethodGet:
		allowed, h = http.MethodGet, a.listTransfers
	case p == "/transfers":
		allowed, h = http.MethodPost, a.createTransfer
	case strings.HasPrefix(p, "/transfers/") && !strings.Contains(p[len("/transfers/"):], "/"):
		allowed, h = http.MethodGet, a.getTransfer
	default:
		writeErr(w, http.StatusNotFound, "not found")
		return
	}
	if r.Method != allowed {
		writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
		return
	}
	h(w, r)
}

func (a *app) register(w http.ResponseWriter, r *http.Request) {
	m, ok := readJSONObject(w, r)
	if !ok {
		writeErr(w, http.StatusBadRequest, "body must be a JSON object")
		return
	}
	username, ok := getString(m, "username")
	if !ok {
		writeErr(w, http.StatusBadRequest, "invalid username")
		return
	}
	password, ok := getString(m, "password")
	if !ok {
		writeErr(w, http.StatusBadRequest, "invalid password")
		return
	}
	if !usernameRe.MatchString(username) {
		writeErr(w, http.StatusBadRequest, "invalid username")
		return
	}
	n := utf8.RuneCountInString(password)
	if n < 8 || n > 200 {
		writeErr(w, http.StatusBadRequest, "password must be 8 to 200 characters")
		return
	}
	hash, err := hashPassword(password)
	if err != nil {
		writeInternal(w, err)
		return
	}
	var exists int
	if err := a.db.QueryRow("SELECT COUNT(*) FROM users WHERE username = ?", username).Scan(&exists); err != nil {
		writeInternal(w, err)
		return
	}
	if exists > 0 {
		writeErr(w, http.StatusConflict, "username already taken")
		return
	}
	if _, err := a.db.Exec(
		"INSERT INTO users (username, password_hash, balance, created_at) VALUES (?, ?, 0, ?)",
		username, hash, time.Now().UnixMilli()); err != nil {
		writeInternal(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, map[string]any{"username": username, "balance": 0})
}

func (a *app) login(w http.ResponseWriter, r *http.Request) {
	m, ok := readJSONObject(w, r)
	if !ok {
		writeErr(w, http.StatusBadRequest, "body must be a JSON object")
		return
	}
	username, ok := getString(m, "username")
	if !ok {
		writeErr(w, http.StatusBadRequest, "invalid username")
		return
	}
	password, ok := getString(m, "password")
	if !ok {
		writeErr(w, http.StatusBadRequest, "invalid password")
		return
	}
	var stored string
	err := a.db.QueryRow("SELECT password_hash FROM users WHERE username = ?", username).Scan(&stored)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, http.StatusUnauthorized, "invalid username or password")
		return
	}
	if err != nil {
		writeInternal(w, err)
		return
	}
	if !verifyPassword(password, stored) {
		writeErr(w, http.StatusUnauthorized, "invalid username or password")
		return
	}
	tok, err := newToken()
	if err != nil {
		writeInternal(w, err)
		return
	}
	if _, err := a.db.Exec("INSERT INTO sessions (token, username, created_at) VALUES (?, ?, ?)",
		tok, username, time.Now().UnixMilli()); err != nil {
		writeInternal(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]string{"token": tok})
}

func (a *app) account(w http.ResponseWriter, r *http.Request) {
	me, ok := a.currentUser(r)
	if !ok {
		writeErr(w, http.StatusUnauthorized, "unauthorized")
		return
	}
	var bal int64
	if err := a.db.QueryRow("SELECT balance FROM users WHERE username = ?", me).Scan(&bal); err != nil {
		writeInternal(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"username": me, "balance": bal})
}

func (a *app) deposit(w http.ResponseWriter, r *http.Request) {
	me, ok := a.currentUser(r)
	if !ok {
		writeErr(w, http.StatusUnauthorized, "unauthorized")
		return
	}
	m, ok := readJSONObject(w, r)
	if !ok {
		writeErr(w, http.StatusBadRequest, "body must be a JSON object")
		return
	}
	amount, ok := getAmount(m, "amount")
	if !ok {
		writeErr(w, http.StatusBadRequest, "invalid amount")
		return
	}
	tx, err := a.db.Begin()
	if err != nil {
		writeInternal(w, err)
		return
	}
	defer tx.Rollback()

	var bal int64
	if err := tx.QueryRow("SELECT balance FROM users WHERE username = ?", me).Scan(&bal); err != nil {
		writeInternal(w, err)
		return
	}
	if bal+amount > maxBalance {
		writeErr(w, http.StatusConflict, "balance limit exceeded")
		return
	}
	if _, err := tx.Exec("UPDATE users SET balance = balance + ? WHERE username = ?", amount, me); err != nil {
		writeInternal(w, err)
		return
	}
	if err := tx.Commit(); err != nil {
		writeInternal(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, map[string]any{"amount": amount, "balance": bal + amount})
}

func (a *app) createTransfer(w http.ResponseWriter, r *http.Request) {
	me, ok := a.currentUser(r)
	if !ok {
		writeErr(w, http.StatusUnauthorized, "unauthorized")
		return
	}
	key, hasKey, ok := idemHeader(r)
	if !ok {
		writeErr(w, http.StatusBadRequest, "Idempotency-Key must be 1 to 100 characters")
		return
	}
	m, ok := readJSONObject(w, r)
	if !ok {
		writeErr(w, http.StatusBadRequest, "body must be a JSON object")
		return
	}
	to, ok := getString(m, "to")
	if !ok || !usernameRe.MatchString(to) {
		writeErr(w, http.StatusBadRequest, "invalid recipient")
		return
	}
	amount, ok := getAmount(m, "amount")
	if !ok {
		writeErr(w, http.StatusBadRequest, "invalid amount")
		return
	}
	note, ok := getNote(m)
	if !ok {
		writeErr(w, http.StatusBadRequest, "invalid note")
		return
	}
	if to == me {
		writeErr(w, http.StatusBadRequest, "cannot send money to yourself")
		return
	}

	tx, err := a.db.Begin()
	if err != nil {
		writeInternal(w, err)
		return
	}
	defer tx.Rollback()

	if hasKey {
		var t transfer
		err := scanTransfer(tx.QueryRow(
			`SELECT id, from_user, to_user, amount, note, created_at FROM transfers
			 WHERE from_user = ? AND idem_key = ?`, me, key), &t)
		switch {
		case err == nil:
			if t.To == to && t.Amount == amount && t.Note == note {
				writeJSON(w, http.StatusCreated, t)
			} else {
				writeErr(w, http.StatusUnprocessableEntity, "Idempotency-Key was already used with different parameters")
			}
			return
		case errors.Is(err, sql.ErrNoRows):
			// new key, continue
		default:
			writeInternal(w, err)
			return
		}
	}

	var recvBal int64
	err = tx.QueryRow("SELECT balance FROM users WHERE username = ?", to).Scan(&recvBal)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, http.StatusNotFound, "recipient not found")
		return
	}
	if err != nil {
		writeInternal(w, err)
		return
	}
	var sendBal int64
	if err := tx.QueryRow("SELECT balance FROM users WHERE username = ?", me).Scan(&sendBal); err != nil {
		writeInternal(w, err)
		return
	}
	if sendBal < amount {
		writeErr(w, http.StatusConflict, "insufficient funds")
		return
	}
	if recvBal+amount > maxBalance {
		writeErr(w, http.StatusConflict, "recipient balance limit exceeded")
		return
	}
	if _, err := tx.Exec("UPDATE users SET balance = balance - ? WHERE username = ?", amount, me); err != nil {
		writeInternal(w, err)
		return
	}
	if _, err := tx.Exec("UPDATE users SET balance = balance + ? WHERE username = ?", amount, to); err != nil {
		writeInternal(w, err)
		return
	}
	var keyArg any
	if hasKey {
		keyArg = key
	}
	now := time.Now().UnixMilli()
	res, err := tx.Exec(
		"INSERT INTO transfers (from_user, to_user, amount, note, created_at, idem_key) VALUES (?, ?, ?, ?, ?, ?)",
		me, to, amount, note, now, keyArg)
	if err != nil {
		writeInternal(w, err)
		return
	}
	id, err := res.LastInsertId()
	if err != nil {
		writeInternal(w, err)
		return
	}
	if err := tx.Commit(); err != nil {
		writeInternal(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, transfer{
		ID: id, From: me, To: to, Amount: amount, Note: note, CreatedAt: now,
	})
}

func (a *app) getTransfer(w http.ResponseWriter, r *http.Request) {
	me, ok := a.currentUser(r)
	if !ok {
		writeErr(w, http.StatusUnauthorized, "unauthorized")
		return
	}
	id, ok := parseDigits(strings.TrimPrefix(r.URL.Path, "/transfers/"))
	if !ok {
		writeErr(w, http.StatusNotFound, "transfer not found")
		return
	}
	var t transfer
	err := scanTransfer(a.db.QueryRow(
		`SELECT id, from_user, to_user, amount, note, created_at FROM transfers WHERE id = ?`, id), &t)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, http.StatusNotFound, "transfer not found")
		return
	}
	if err != nil {
		writeInternal(w, err)
		return
	}
	if t.From != me && t.To != me {
		writeErr(w, http.StatusNotFound, "transfer not found")
		return
	}
	writeJSON(w, http.StatusOK, t)
}

func (a *app) listTransfers(w http.ResponseWriter, r *http.Request) {
	me, ok := a.currentUser(r)
	if !ok {
		writeErr(w, http.StatusUnauthorized, "unauthorized")
		return
	}
	q := r.URL.Query()
	get := func(k string) (string, bool) {
		vs, ok := q[k]
		if !ok || len(vs) == 0 {
			return "", false
		}
		return vs[0], true
	}

	direction := "all"
	if v, ok := get("direction"); ok {
		direction = v
	}
	if direction != "in" && direction != "out" && direction != "all" {
		writeErr(w, http.StatusBadRequest, "invalid direction")
		return
	}

	sortCol := "created_at"
	if v, ok := get("sort"); ok {
		sortCol = v
	}
	if sortCol != "created_at" && sortCol != "amount" {
		writeErr(w, http.StatusBadRequest, "invalid sort")
		return
	}

	order := "DESC"
	if v, ok := get("order"); ok {
		switch v {
		case "desc":
			order = "DESC"
		case "asc":
			order = "ASC"
		default:
			writeErr(w, http.StatusBadRequest, "invalid order")
			return
		}
	}

	limit := int64(50)
	if v, ok := get("limit"); ok {
		n, ok := parseDigits(v)
		if !ok || n < 1 || n > 100 {
			writeErr(w, http.StatusBadRequest, "invalid limit")
			return
		}
		limit = n
	}

	offset := int64(0)
	if v, ok := get("offset"); ok {
		n, ok := parseDigits(v)
		if !ok {
			writeErr(w, http.StatusBadRequest, "invalid offset")
			return
		}
		offset = n
	}

	with, hasWith := get("with")

	var conds []string
	var args []any
	switch direction {
	case "in":
		conds = append(conds, "to_user = ?")
		args = append(args, me)
	case "out":
		conds = append(conds, "from_user = ?")
		args = append(args, me)
	default:
		conds = append(conds, "(from_user = ? OR to_user = ?)")
		args = append(args, me, me)
	}
	if hasWith {
		conds = append(conds, "((from_user = ? AND to_user = ?) OR (from_user = ? AND to_user = ?))")
		args = append(args, me, with, with, me)
	}
	args = append(args, limit, offset)

	query := "SELECT id, from_user, to_user, amount, note, created_at FROM transfers WHERE " +
		strings.Join(conds, " AND ") +
		" ORDER BY " + sortCol + " " + order + ", id " + order +
		" LIMIT ? OFFSET ?"

	rows, err := a.db.Query(query, args...)
	if err != nil {
		writeInternal(w, err)
		return
	}
	list := make([]transfer, 0)
	for rows.Next() {
		var t transfer
		if err := scanTransfer(rows, &t); err != nil {
			rows.Close()
			writeInternal(w, err)
			return
		}
		list = append(list, t)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		writeInternal(w, err)
		return
	}
	rows.Close()
	writeJSON(w, http.StatusOK, map[string]any{"transfers": list})
}

func initDB(db *sql.DB) error {
	stmts := []string{
		"PRAGMA journal_mode = WAL",
		"PRAGMA busy_timeout = 5000",
		`CREATE TABLE IF NOT EXISTS users (
			username TEXT PRIMARY KEY,
			password_hash TEXT NOT NULL,
			balance INTEGER NOT NULL DEFAULT 0 CHECK (balance >= 0 AND balance <= 1000000000),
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
		`CREATE UNIQUE INDEX IF NOT EXISTS transfers_idem
			ON transfers(from_user, idem_key) WHERE idem_key IS NOT NULL`,
		`CREATE INDEX IF NOT EXISTS transfers_from ON transfers(from_user)`,
		`CREATE INDEX IF NOT EXISTS transfers_to ON transfers(to_user)`,
	}
	for _, s := range stmts {
		if _, err := db.Exec(s); err != nil {
			return fmt.Errorf("init db: %w", err)
		}
	}
	return nil
}

func main() {
	if len(os.Args) != 3 {
		fmt.Fprintln(os.Stderr, "usage: service PORT DATADIR")
		os.Exit(2)
	}
	port, dir := os.Args[1], os.Args[2]
	if err := os.MkdirAll(dir, 0o755); err != nil {
		log.Fatalf("create data dir: %v", err)
	}
	db, err := sql.Open("sqlite", filepath.Join(dir, "wallet.db"))
	if err != nil {
		log.Fatalf("open db: %v", err)
	}
	db.SetMaxOpenConns(1)
	if err := initDB(db); err != nil {
		log.Fatalf("%v", err)
	}
	ln, err := net.Listen("tcp", net.JoinHostPort("127.0.0.1", port))
	if err != nil {
		log.Fatalf("listen: %v", err)
	}
	srv := &http.Server{
		Handler:           &app{db: db},
		ReadHeaderTimeout: 10 * time.Second,
	}
	log.Fatal(srv.Serve(ln))
}
```