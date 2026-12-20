```go
package main

import (
	"bytes"
	"crypto/rand"
	"crypto/subtle"
	"database/sql"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"io"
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
	maxBalance     = 1000000000
	maxAmount      = 100000000
	maxNoteRunes   = 200
	maxBodyBytes   = 1 << 20
	argonTime      = 1
	argonMemory    = 32 * 1024
	argonThreads   = 4
	argonKeyLength = 32
)

var amountRe = regexp.MustCompile(`^-?[0-9]+$`)

type server struct {
	db *sql.DB
	mu sync.Mutex // serializes all writes
}

type transfer struct {
	ID        int64  `json:"id"`
	From      string `json:"from"`
	To        string `json:"to"`
	Amount    int64  `json:"amount"`
	Note      string `json:"note"`
	CreatedAt int64  `json:"created_at"`
}

func main() {
	if len(os.Args) != 3 {
		fmt.Fprintln(os.Stderr, "usage: service PORT DATADIR")
		os.Exit(2)
	}
	port, dir := os.Args[1], os.Args[2]

	if err := os.MkdirAll(dir, 0o755); err != nil {
		fmt.Fprintln(os.Stderr, "cannot create data dir:", err)
		os.Exit(1)
	}
	db, err := sql.Open("sqlite", filepath.Join(dir, "wallet.db"))
	if err != nil {
		fmt.Fprintln(os.Stderr, "cannot open database:", err)
		os.Exit(1)
	}
	db.SetMaxOpenConns(1)
	db.SetMaxIdleConns(1)
	db.SetConnMaxLifetime(0)

	if err := initDB(db); err != nil {
		fmt.Fprintln(os.Stderr, "cannot initialise database:", err)
		os.Exit(1)
	}

	ln, err := net.Listen("tcp", "127.0.0.1:"+port)
	if err != nil {
		fmt.Fprintln(os.Stderr, "cannot listen:", err)
		os.Exit(1)
	}
	srv := &server{db: db}
	httpServer := &http.Server{Handler: srv, ReadHeaderTimeout: 10 * time.Second}
	if err := httpServer.Serve(ln); err != nil {
		fmt.Fprintln(os.Stderr, "server error:", err)
		os.Exit(1)
	}
}

func initDB(db *sql.DB) error {
	stmts := []string{
		"PRAGMA busy_timeout = 5000",
		"PRAGMA journal_mode = WAL",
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
			ON transfers (from_user, idem_key) WHERE idem_key IS NOT NULL`,
		`CREATE INDEX IF NOT EXISTS transfers_to ON transfers (to_user)`,
		`CREATE INDEX IF NOT EXISTS transfers_from ON transfers (from_user)`,
	}
	for _, s := range stmts {
		if _, err := db.Exec(s); err != nil {
			return err
		}
	}
	return nil
}

// ---------- HTTP plumbing ----------

func writeJSON(w http.ResponseWriter, code int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(code)
	_ = json.NewEncoder(w).Encode(v)
}

func writeErr(w http.ResponseWriter, code int, msg string) {
	writeJSON(w, code, map[string]string{"error": msg})
}

func allowMethods(w http.ResponseWriter, r *http.Request, methods ...string) bool {
	for _, m := range methods {
		if r.Method == m {
			return true
		}
	}
	w.Header().Set("Allow", strings.Join(methods, ", "))
	writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
	return false
}

func (s *server) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	defer func() {
		if rec := recover(); rec != nil {
			writeErr(w, http.StatusInternalServerError, "internal error")
		}
	}()
	p := r.URL.Path
	switch {
	case p == "/health":
		if !allowMethods(w, r, http.MethodGet) {
			return
		}
		writeJSON(w, http.StatusOK, map[string]string{"status": "ok"})
	case p == "/register":
		if !allowMethods(w, r, http.MethodPost) {
			return
		}
		s.register(w, r)
	case p == "/login":
		if !allowMethods(w, r, http.MethodPost) {
			return
		}
		s.login(w, r)
	case p == "/account":
		if !allowMethods(w, r, http.MethodGet) {
			return
		}
		s.account(w, r)
	case p == "/deposits":
		if !allowMethods(w, r, http.MethodPost) {
			return
		}
		s.deposit(w, r)
	case p == "/transfers":
		if r.Method == http.MethodGet {
			s.listTransfers(w, r)
		} else if r.Method == http.MethodPost {
			s.createTransfer(w, r)
		} else {
			allowMethods(w, r, http.MethodGet, http.MethodPost)
		}
	case strings.HasPrefix(p, "/transfers/"):
		if !allowMethods(w, r, http.MethodGet) {
			return
		}
		s.getTransfer(w, r)
	default:
		writeErr(w, http.StatusNotFound, "not found")
	}
}

// authenticate checks the Bearer token and returns the username.
func (s *server) authenticate(w http.ResponseWriter, r *http.Request) (string, bool) {
	h := r.Header.Get("Authorization")
	const pfx = "bearer "
	if len(h) <= len(pfx) || !strings.EqualFold(h[:len(pfx)], pfx) {
		writeErr(w, http.StatusUnauthorized, "unauthorized")
		return "", false
	}
	token := strings.TrimSpace(h[len(pfx):])
	if token == "" {
		writeErr(w, http.StatusUnauthorized, "unauthorized")
		return "", false
	}
	var user string
	err := s.db.QueryRow("SELECT username FROM sessions WHERE token = ?", token).Scan(&user)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, http.StatusUnauthorized, "unauthorized")
		return "", false
	}
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return "", false
	}
	return user, true
}

// readObject reads the body and requires a JSON object. On failure it writes 400.
func readObject(w http.ResponseWriter, r *http.Request) (map[string]json.RawMessage, bool) {
	body, err := io.ReadAll(io.LimitReader(r.Body, maxBodyBytes))
	if err != nil {
		writeErr(w, http.StatusBadRequest, "invalid body")
		return nil, false
	}
	dec := json.NewDecoder(bytes.NewReader(body))
	var m map[string]json.RawMessage
	if err := dec.Decode(&m); err != nil || m == nil {
		writeErr(w, http.StatusBadRequest, "body must be a JSON object")
		return nil, false
	}
	var extra json.RawMessage
	if err := dec.Decode(&extra); err != io.EOF {
		writeErr(w, http.StatusBadRequest, "body must be a single JSON object")
		return nil, false
	}
	return m, true
}

func isJSONString(raw json.RawMessage) bool {
	t := bytes.TrimSpace(raw)
	return len(t) > 0 && t[0] == '"'
}

// reqString returns a required string field.
func reqString(m map[string]json.RawMessage, key string) (string, bool) {
	raw, ok := m[key]
	if !ok || !isJSONString(raw) {
		return "", false
	}
	var s string
	if err := json.Unmarshal(raw, &s); err != nil {
		return "", false
	}
	return s, true
}

// optNote returns the optional note field (default "").
func optNote(m map[string]json.RawMessage) (string, bool) {
	raw, ok := m["note"]
	if !ok {
		return "", true
	}
	if !isJSONString(raw) {
		return "", false
	}
	var s string
	if err := json.Unmarshal(raw, &s); err != nil {
		return "", false
	}
	if utf8.RuneCountInString(s) > maxNoteRunes {
		return "", false
	}
	return s, true
}

// reqAmount returns a required amount: a plain JSON integer from 1 to 100,000,000.
func reqAmount(m map[string]json.RawMessage, key string) (int64, bool) {
	raw, ok := m[key]
	if !ok {
		return 0, false
	}
	s := strings.TrimSpace(string(raw))
	if !amountRe.MatchString(s) {
		return 0, false
	}
	n, err := strconv.ParseInt(s, 10, 64)
	if err != nil || n < 1 || n > maxAmount {
		return 0, false
	}
	return n, true
}

func validUsername(u string) bool {
	if len(u) < 3 || len(u) > 30 {
		return false
	}
	for i := 0; i < len(u); i++ {
		c := u[i]
		switch {
		case c >= 'A' && c <= 'Z', c >= 'a' && c <= 'z', c >= '0' && c <= '9', c == '_':
		default:
			return false
		}
	}
	return true
}

// ---------- crypto helpers ----------

func hashPassword(pw string) (string, error) {
	salt := make([]byte, 16)
	if _, err := rand.Read(salt); err != nil {
		return "", err
	}
	key := argon2.IDKey([]byte(pw), salt, argonTime, argonMemory, argonThreads, argonKeyLength)
	return base64.RawStdEncoding.EncodeToString(salt) + "$" + base64.RawStdEncoding.EncodeToString(key), nil
}

func verifyPassword(pw, enc string) bool {
	parts := strings.SplitN(enc, "$", 2)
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

func newToken() (string, error) {
	b := make([]byte, 32)
	if _, err := rand.Read(b); err != nil {
		return "", err
	}
	return base64.RawURLEncoding.EncodeToString(b), nil
}

// ---------- accounts ----------

func (s *server) register(w http.ResponseWriter, r *http.Request) {
	body, ok := readObject(w, r)
	if !ok {
		return
	}
	username, ok := reqString(body, "username")
	if !ok {
		writeErr(w, http.StatusBadRequest, "invalid username")
		return
	}
	password, ok := reqString(body, "password")
	if !ok {
		writeErr(w, http.StatusBadRequest, "invalid password")
		return
	}
	if !validUsername(username) {
		writeErr(w, http.StatusBadRequest, "invalid username")
		return
	}
	if n := utf8.RuneCountInString(password); n < 8 || n > 200 {
		writeErr(w, http.StatusBadRequest, "invalid password")
		return
	}
	hash, err := hashPassword(password)
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}

	s.mu.Lock()
	defer s.mu.Unlock()

	var one int
	err = s.db.QueryRow("SELECT 1 FROM users WHERE username = ?", username).Scan(&one)
	if err == nil {
		writeErr(w, http.StatusConflict, "username taken")
		return
	}
	if !errors.Is(err, sql.ErrNoRows) {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	_, err = s.db.Exec(
		"INSERT INTO users (username, password_hash, balance, created_at) VALUES (?, ?, 0, ?)",
		username, hash, time.Now().UnixMilli())
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	writeJSON(w, http.StatusCreated, map[string]any{"username": username, "balance": 0})
}

func (s *server) login(w http.ResponseWriter, r *http.Request) {
	body, ok := readObject(w, r)
	if !ok {
		return
	}
	username, ok := reqString(body, "username")
	if !ok {
		writeErr(w, http.StatusBadRequest, "invalid username")
		return
	}
	password, ok := reqString(body, "password")
	if !ok {
		writeErr(w, http.StatusBadRequest, "invalid password")
		return
	}
	var hash string
	err := s.db.QueryRow("SELECT password_hash FROM users WHERE username = ?", username).Scan(&hash)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, http.StatusUnauthorized, "invalid username or password")
		return
	}
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	if !verifyPassword(password, hash) {
		writeErr(w, http.StatusUnauthorized, "invalid username or password")
		return
	}
	token, err := newToken()
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	_, err = s.db.Exec(
		"INSERT INTO sessions (token, username, created_at) VALUES (?, ?, ?)",
		token, username, time.Now().UnixMilli())
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	writeJSON(w, http.StatusOK, map[string]string{"token": token})
}

func (s *server) account(w http.ResponseWriter, r *http.Request) {
	user, ok := s.authenticate(w, r)
	if !ok {
		return
	}
	var bal int64
	err := s.db.QueryRow("SELECT balance FROM users WHERE username = ?", user).Scan(&bal)
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"username": user, "balance": bal})
}

func (s *server) deposit(w http.ResponseWriter, r *http.Request) {
	user, ok := s.authenticate(w, r)
	if !ok {
		return
	}
	body, ok := readObject(w, r)
	if !ok {
		return
	}
	amount, ok := reqAmount(body, "amount")
	if !ok {
		writeErr(w, http.StatusBadRequest, "invalid amount")
		return
	}

	s.mu.Lock()
	defer s.mu.Unlock()

	tx, err := s.db.Begin()
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	defer tx.Rollback()

	var bal int64
	if err := tx.QueryRow("SELECT balance FROM users WHERE username = ?", user).Scan(&bal); err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	nb := bal + amount
	if nb > maxBalance {
		writeErr(w, http.StatusConflict, "balance limit exceeded")
		return
	}
	if _, err := tx.Exec("UPDATE users SET balance = ? WHERE username = ?", nb, user); err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	if err := tx.Commit(); err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	writeJSON(w, http.StatusCreated, map[string]any{"amount": amount, "balance": nb})
}

// ---------- transfers ----------

func (s *server) createTransfer(w http.ResponseWriter, r *http.Request) {
	user, ok := s.authenticate(w, r)
	if !ok {
		return
	}
	body, ok := readObject(w, r)
	if !ok {
		return
	}
	to, ok := reqString(body, "to")
	if !ok {
		writeErr(w, http.StatusBadRequest, "invalid to")
		return
	}
	amount, ok := reqAmount(body, "amount")
	if !ok {
		writeErr(w, http.StatusBadRequest, "invalid amount")
		return
	}
	note, ok := optNote(body)
	if !ok {
		writeErr(w, http.StatusBadRequest, "invalid note")
		return
	}

	var idem *string
	if vals := r.Header.Values("Idempotency-Key"); len(vals) > 0 {
		if len(vals) > 1 {
			writeErr(w, http.StatusBadRequest, "invalid Idempotency-Key")
			return
		}
		k := vals[0]
		if n := utf8.RuneCountInString(k); n < 1 || n > 100 {
			writeErr(w, http.StatusBadRequest, "invalid Idempotency-Key")
			return
		}
		idem = &k
	}

	if to == user {
		writeErr(w, http.StatusBadRequest, "cannot send to yourself")
		return
	}

	s.mu.Lock()
	defer s.mu.Unlock()

	tx, err := s.db.Begin()
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	defer tx.Rollback()

	// Idempotency: a previous successful transfer with this key.
	if idem != nil {
		var t transfer
		err := tx.QueryRow(
			`SELECT id, from_user, to_user, amount, note, created_at
			 FROM transfers WHERE from_user = ? AND idem_key = ?`,
			user, *idem).Scan(&t.ID, &t.From, &t.To, &t.Amount, &t.Note, &t.CreatedAt)
		switch {
		case err == nil:
			if t.To == to && t.Amount == amount && t.Note == note {
				writeJSON(w, http.StatusCreated, t)
			} else {
				writeErr(w, http.StatusUnprocessableEntity, "idempotency key already used with different parameters")
			}
			return
		case errors.Is(err, sql.ErrNoRows):
			// no previous transfer with this key; continue
		default:
			writeErr(w, http.StatusInternalServerError, "internal error")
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
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	var sendBal int64
	if err := tx.QueryRow("SELECT balance FROM users WHERE username = ?", user).Scan(&sendBal); err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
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

	if _, err := tx.Exec("UPDATE users SET balance = balance - ? WHERE username = ?", amount, user); err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	if _, err := tx.Exec("UPDATE users SET balance = balance + ? WHERE username = ?", amount, to); err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}

	now := time.Now().UnixMilli()
	var idemVal any
	if idem != nil {
		idemVal = *idem
	}
	res, err := tx.Exec(
		`INSERT INTO transfers (from_user, to_user, amount, note, created_at, idem_key)
		 VALUES (?, ?, ?, ?, ?, ?)`,
		user, to, amount, note, now, idemVal)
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
	writeJSON(w, http.StatusCreated, transfer{
		ID:        id,
		From:      user,
		To:        to,
		Amount:    amount,
		Note:      note,
		CreatedAt: now,
	})
}

func (s *server) getTransfer(w http.ResponseWriter, r *http.Request) {
	user, ok := s.authenticate(w, r)
	if !ok {
		return
	}
	idStr := strings.TrimPrefix(r.URL.Path, "/transfers/")
	id, err := strconv.ParseInt(idStr, 10, 64)
	if err != nil {
		writeErr(w, http.StatusNotFound, "transfer not found")
		return
	}
	var t transfer
	err = s.db.QueryRow(
		`SELECT id, from_user, to_user, amount, note, created_at
		 FROM transfers WHERE id = ? AND (from_user = ? OR to_user = ?)`,
		id, user, user).Scan(&t.ID, &t.From, &t.To, &t.Amount, &t.Note, &t.CreatedAt)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, http.StatusNotFound, "transfer not found")
		return
	}
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	writeJSON(w, http.StatusOK, t)
}

func (s *server) listTransfers(w http.ResponseWriter, r *http.Request) {
	user, ok := s.authenticate(w, r)
	if !ok {
		return
	}
	q := r.URL.Query()

	direction := "all"
	if q.Has("direction") {
		direction = q.Get("direction")
		if direction != "all" && direction != "in" && direction != "out" {
			writeErr(w, http.StatusBadRequest, "invalid direction")
			return
		}
	}

	sortCol := "created_at"
	if q.Has("sort") {
		sortCol = q.Get("sort")
		if sortCol != "created_at" && sortCol != "amount" {
			writeErr(w, http.StatusBadRequest, "invalid sort")
			return
		}
	}

	ordDir := "DESC"
	if q.Has("order") {
		switch q.Get("order") {
		case "desc":
			ordDir = "DESC"
		case "asc":
			ordDir = "ASC"
		default:
			writeErr(w, http.StatusBadRequest, "invalid order")
			return
		}
	}

	limit := 50
	if q.Has("limit") {
		n, err := strconv.Atoi(q.Get("limit"))
		if err != nil || n < 1 || n > 100 {
			writeErr(w, http.StatusBadRequest, "invalid limit")
			return
		}
		limit = n
	}

	offset := 0
	if q.Has("offset") {
		n, err := strconv.Atoi(q.Get("offset"))
		if err != nil || n < 0 {
			writeErr(w, http.StatusBadRequest, "invalid offset")
			return
		}
		offset = n
	}

	hasWith := q.Has("with")
	with := q.Get("with")

	var conds []string
	var args []any
	switch direction {
	case "all":
		conds = append(conds, "(from_user = ? OR to_user = ?)")
		args = append(args, user, user)
	case "in":
		conds = append(conds, "to_user = ?")
		args = append(args, user)
	case "out":
		conds = append(conds, "from_user = ?")
		args = append(args, user)
	}
	if hasWith {
		conds = append(conds, "((from_user = ? AND to_user = ?) OR (from_user = ? AND to_user = ?))")
		args = append(args, user, with, with, user)
	}
	where := ""
	if len(conds) > 0 {
		where = "WHERE " + strings.Join(conds, " AND ")
	}
	query := fmt.Sprintf(
		`SELECT id, from_user, to_user, amount, note, created_at FROM transfers %s
		 ORDER BY %s %s, id %s LIMIT ? OFFSET ?`,
		where, sortCol, ordDir, ordDir)
	args = append(args, limit, offset)

	rows, err := s.db.Query(query, args...)
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	defer rows.Close()

	list := make([]transfer, 0)
	for rows.Next() {
		var t transfer
		if err := rows.Scan(&t.ID, &t.From, &t.To, &t.Amount, &t.Note, &t.CreatedAt); err != nil {
			writeErr(w, http.StatusInternalServerError, "internal error")
			return
		}
		list = append(list, t)
	}
	if err := rows.Err(); err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"transfers": list})
}
```