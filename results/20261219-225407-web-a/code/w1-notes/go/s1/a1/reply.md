```go
package main

import (
	"bytes"
	"crypto/rand"
	"crypto/sha256"
	"crypto/subtle"
	"database/sql"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"log"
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
	maxBodyBytes = 1000000
	hugeLen      = 1 << 30
	selectNote   = "SELECT n.id, n.title, n.text, n.tag, u.username, n.created_at, n.updated_at FROM notes n JOIN users u ON u.id = n.owner_id"

	argonTime    uint32 = 2
	argonMemory  uint32 = 19 * 1024
	argonThreads uint8  = 1
	argonKeyLen  uint32 = 32
)

var (
	usernameRe = regexp.MustCompile(`^[A-Za-z0-9_]{3,30}$`)
	digitsRe   = regexp.MustCompile(`^[0-9]+$`)
)

var schema = []string{
	`CREATE TABLE IF NOT EXISTS users (
		id INTEGER PRIMARY KEY AUTOINCREMENT,
		username TEXT NOT NULL UNIQUE,
		pass_hash TEXT NOT NULL
	)`,
	`CREATE TABLE IF NOT EXISTS tokens (
		token_hash TEXT PRIMARY KEY,
		user_id INTEGER NOT NULL REFERENCES users(id)
	)`,
	`CREATE TABLE IF NOT EXISTS notes (
		id INTEGER PRIMARY KEY AUTOINCREMENT,
		owner_id INTEGER NOT NULL REFERENCES users(id),
		title TEXT NOT NULL,
		text TEXT NOT NULL,
		tag TEXT NOT NULL,
		created_at INTEGER NOT NULL,
		updated_at INTEGER NOT NULL
	)`,
	`CREATE TABLE IF NOT EXISTS shares (
		note_id INTEGER NOT NULL REFERENCES notes(id),
		user_id INTEGER NOT NULL REFERENCES users(id),
		created_at INTEGER NOT NULL,
		PRIMARY KEY (note_id, user_id)
	)`,
}

type server struct {
	db *sql.DB
	mu sync.Mutex
}

type user struct {
	id       int64
	username string
}

type note struct {
	ID        int64  `json:"id"`
	Title     string `json:"title"`
	Text      string `json:"text"`
	Tag       string `json:"tag"`
	Owner     string `json:"owner"`
	CreatedAt int64  `json:"created_at"`
	UpdatedAt int64  `json:"updated_at"`
}

func main() {
	if len(os.Args) != 3 {
		fmt.Fprintln(os.Stderr, "usage: service PORT DATADIR")
		os.Exit(2)
	}
	port, dir := os.Args[1], os.Args[2]
	if err := os.MkdirAll(dir, 0o755); err != nil {
		log.Fatal(err)
	}
	dsn := "file:" + filepath.Join(dir, "notes.db") +
		"?_pragma=busy_timeout(5000)&_pragma=foreign_keys(1)&_pragma=journal_mode(WAL)"
	db, err := sql.Open("sqlite", dsn)
	if err != nil {
		log.Fatal(err)
	}
	db.SetMaxOpenConns(1)
	for _, stmt := range schema {
		if _, err := db.Exec(stmt); err != nil {
			log.Fatal(err)
		}
	}
	s := &server{db: db}
	log.Fatal(http.ListenAndServe("127.0.0.1:"+port, s))
}

// ---------- helpers ----------

func writeJSON(w http.ResponseWriter, code int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(code)
	_ = json.NewEncoder(w).Encode(v)
}

func writeErr(w http.ResponseWriter, code int, msg string) {
	writeJSON(w, code, map[string]string{"error": msg})
}

func internalErr(w http.ResponseWriter) {
	writeErr(w, http.StatusInternalServerError, "internal error")
}

func methodNotAllowed(w http.ResponseWriter) {
	writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
}

func splitPath(p string) []string {
	p = strings.Trim(p, "/")
	if p == "" {
		return nil
	}
	return strings.Split(p, "/")
}

// readObject reads the body (max 1,000,000 bytes) and parses it as a JSON object.
func readObject(w http.ResponseWriter, r *http.Request) (map[string]json.RawMessage, bool) {
	data, err := io.ReadAll(io.LimitReader(r.Body, maxBodyBytes+1))
	if err != nil {
		writeErr(w, http.StatusBadRequest, "cannot read body")
		return nil, false
	}
	if len(data) > maxBodyBytes {
		writeErr(w, http.StatusRequestEntityTooLarge, "body too large")
		return nil, false
	}
	var m map[string]json.RawMessage
	if err := json.Unmarshal(data, &m); err != nil || m == nil {
		writeErr(w, http.StatusBadRequest, "body must be a JSON object")
		return nil, false
	}
	return m, true
}

// strField reads an optional string field. It returns the value, whether the
// field is present, and whether it is valid (string with allowed length).
func strField(m map[string]json.RawMessage, key string, minLen, maxLen int) (string, bool, bool) {
	raw, ok := m[key]
	if !ok {
		return "", false, true
	}
	t := bytes.TrimSpace(raw)
	if len(t) == 0 || t[0] != '"' {
		return "", true, false
	}
	var s string
	if err := json.Unmarshal(t, &s); err != nil {
		return "", true, false
	}
	n := utf8.RuneCountInString(s)
	if n < minLen || n > maxLen {
		return "", true, false
	}
	return s, true, true
}

func parseID(s string) (int64, bool) {
	if !digitsRe.MatchString(s) {
		return 0, false
	}
	v, err := strconv.ParseInt(s, 10, 64)
	if err != nil || v <= 0 {
		return 0, false
	}
	return v, true
}

func parseNumber(s string) (int, bool) {
	if !digitsRe.MatchString(s) {
		return 0, false
	}
	v, err := strconv.Atoi(s)
	if err != nil {
		return 0, false
	}
	return v, true
}

func cmpInt64(a, b int64) int {
	switch {
	case a < b:
		return -1
	case a > b:
		return 1
	}
	return 0
}

func newToken() (string, error) {
	b := make([]byte, 32)
	if _, err := rand.Read(b); err != nil {
		return "", err
	}
	return base64.RawURLEncoding.EncodeToString(b), nil
}

func hashPassword(pw string) (string, error) {
	salt := make([]byte, 16)
	if _, err := rand.Read(salt); err != nil {
		return "", err
	}
	key := argon2.IDKey([]byte(pw), salt, argonTime, argonMemory, argonThreads, argonKeyLen)
	return base64.RawStdEncoding.EncodeToString(salt) + "$" + base64.RawStdEncoding.EncodeToString(key), nil
}

func verifyPassword(pw, enc string) bool {
	parts := strings.SplitN(enc, "$", 2)
	if len(parts) != 2 {
		return false
	}
	salt, err1 := base64.RawStdEncoding.DecodeString(parts[0])
	want, err2 := base64.RawStdEncoding.DecodeString(parts[1])
	if err1 != nil || err2 != nil || len(want) == 0 {
		return false
	}
	got := argon2.IDKey([]byte(pw), salt, argonTime, argonMemory, argonThreads, uint32(len(want)))
	return subtle.ConstantTimeCompare(got, want) == 1
}

func (s *server) queryNotes(query string, args ...any) ([]note, error) {
	rows, err := s.db.Query(query, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []note{}
	for rows.Next() {
		var n note
		if err := rows.Scan(&n.ID, &n.Title, &n.Text, &n.Tag, &n.Owner, &n.CreatedAt, &n.UpdatedAt); err != nil {
			return nil, err
		}
		out = append(out, n)
	}
	return out, rows.Err()
}

func (s *server) queryStrings(query string, args ...any) ([]string, error) {
	rows, err := s.db.Query(query, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []string{}
	for rows.Next() {
		var v string
		if err := rows.Scan(&v); err != nil {
			return nil, err
		}
		out = append(out, v)
	}
	return out, rows.Err()
}

// ---------- dispatch ----------

func (s *server) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	s.mu.Lock()
	defer s.mu.Unlock()

	parts := splitPath(r.URL.Path)

	if len(parts) == 1 {
		switch parts[0] {
		case "health":
			if r.Method != http.MethodGet {
				methodNotAllowed(w)
				return
			}
			writeJSON(w, http.StatusOK, map[string]string{"status": "ok"})
			return
		case "register":
			if r.Method != http.MethodPost {
				methodNotAllowed(w)
				return
			}
			s.register(w, r)
			return
		case "login":
			if r.Method != http.MethodPost {
				methodNotAllowed(w)
				return
			}
			s.login(w, r)
			return
		}
	}

	u, tokHash, ok := s.authenticate(r)
	if !ok {
		writeErr(w, http.StatusUnauthorized, "authentication required")
		return
	}

	if len(parts) == 0 {
		writeErr(w, http.StatusNotFound, "not found")
		return
	}

	switch parts[0] {
	case "logout":
		if len(parts) != 1 {
			writeErr(w, http.StatusNotFound, "not found")
			return
		}
		if r.Method != http.MethodPost {
			methodNotAllowed(w)
			return
		}
		if _, err := s.db.Exec("DELETE FROM tokens WHERE token_hash = ?", tokHash); err != nil {
			internalErr(w)
			return
		}
		w.WriteHeader(http.StatusNoContent)

	case "me":
		if len(parts) != 1 {
			writeErr(w, http.StatusNotFound, "not found")
			return
		}
		if r.Method != http.MethodGet {
			methodNotAllowed(w)
			return
		}
		writeJSON(w, http.StatusOK, map[string]any{"id": u.id, "username": u.username})

	case "shared":
		if len(parts) != 1 {
			writeErr(w, http.StatusNotFound, "not found")
			return
		}
		if r.Method != http.MethodGet {
			methodNotAllowed(w)
			return
		}
		s.sharedNotes(w, u)

	case "notes":
		s.notesRoute(w, r, u, parts)

	default:
		writeErr(w, http.StatusNotFound, "not found")
	}
}

func (s *server) authenticate(r *http.Request) (user, string, bool) {
	h := r.Header.Get("Authorization")
	const prefix = "bearer "
	if len(h) < len(prefix) || !strings.EqualFold(h[:len(prefix)], prefix) {
		return user{}, "", false
	}
	tok := strings.TrimSpace(h[len(prefix):])
	if tok == "" {
		return user{}, "", false
	}
	sum := sha256.Sum256([]byte(tok))
	hash := hex.EncodeToString(sum[:])
	var u user
	err := s.db.QueryRow(
		"SELECT u.id, u.username FROM tokens t JOIN users u ON u.id = t.user_id WHERE t.token_hash = ?",
		hash).Scan(&u.id, &u.username)
	if err != nil {
		return user{}, "", false
	}
	return u, hash, true
}

// ---------- accounts ----------

func (s *server) register(w http.ResponseWriter, r *http.Request) {
	m, ok := readObject(w, r)
	if !ok {
		return
	}
	username, p1, v1 := strField(m, "username", 3, 30)
	password, p2, v2 := strField(m, "password", 8, 200)
	if !p1 || !v1 || !p2 || !v2 || !usernameRe.MatchString(username) {
		writeErr(w, http.StatusBadRequest, "invalid username or password")
		return
	}
	hash, err := hashPassword(password)
	if err != nil {
		internalErr(w)
		return
	}
	res, err := s.db.Exec("INSERT INTO users (username, pass_hash) VALUES (?, ?)", username, hash)
	if err != nil {
		if strings.Contains(err.Error(), "UNIQUE") {
			writeErr(w, http.StatusConflict, "username already taken")
			return
		}
		internalErr(w)
		return
	}
	id, err := res.LastInsertId()
	if err != nil {
		internalErr(w)
		return
	}
	writeJSON(w, http.StatusCreated, map[string]any{"id": id, "username": username})
}

func (s *server) login(w http.ResponseWriter, r *http.Request) {
	m, ok := readObject(w, r)
	if !ok {
		return
	}
	username, p1, v1 := strField(m, "username", 0, hugeLen)
	password, p2, v2 := strField(m, "password", 0, hugeLen)
	if !p1 || !v1 || !p2 || !v2 {
		writeErr(w, http.StatusBadRequest, "username and password are required")
		return
	}
	var id int64
	var hash string
	err := s.db.QueryRow("SELECT id, pass_hash FROM users WHERE username = ?", username).Scan(&id, &hash)
	if err == sql.ErrNoRows {
		writeErr(w, http.StatusUnauthorized, "wrong username or password")
		return
	}
	if err != nil {
		internalErr(w)
		return
	}
	if !verifyPassword(password, hash) {
		writeErr(w, http.StatusUnauthorized, "wrong username or password")
		return
	}
	token, err := newToken()
	if err != nil {
		internalErr(w)
		return
	}
	sum := sha256.Sum256([]byte(token))
	if _, err := s.db.Exec("INSERT INTO tokens (token_hash, user_id) VALUES (?, ?)",
		hex.EncodeToString(sum[:]), id); err != nil {
		internalErr(w)
		return
	}
	writeJSON(w, http.StatusOK, map[string]string{"token": token})
}

// ---------- notes ----------

func (s *server) notesRoute(w http.ResponseWriter, r *http.Request, u user, parts []string) {
	switch len(parts) {
	case 1:
		switch r.Method {
		case http.MethodGet:
			s.listNotes(w, r, u)
		case http.MethodPost:
			s.createNote(w, r, u)
		default:
			methodNotAllowed(w)
		}

	case 2:
		idStr := parts[1]
		switch r.Method {
		case http.MethodGet:
			n, _, ok := s.noteFor(w, u, idStr)
			if !ok {
				return
			}
			writeJSON(w, http.StatusOK, n)
		case http.MethodPut:
			s.updateNote(w, r, u, idStr)
		case http.MethodDelete:
			s.deleteNote(w, u, idStr)
		default:
			methodNotAllowed(w)
		}

	case 3:
		if parts[2] != "shares" {
			writeErr(w, http.StatusNotFound, "not found")
			return
		}
		switch r.Method {
		case http.MethodGet:
			s.listShares(w, u, parts[1])
		case http.MethodPost:
			s.addShare(w, r, u, parts[1])
		default:
			methodNotAllowed(w)
		}

	case 4:
		if parts[2] != "shares" {
			writeErr(w, http.StatusNotFound, "not found")
			return
		}
		if r.Method != http.MethodDelete {
			methodNotAllowed(w)
			return
		}
		s.removeShare(w, u, parts[1], parts[3])

	default:
		writeErr(w, http.StatusNotFound, "not found")
	}
}

// noteFor loads a note the user may read. It returns the note, whether the
// user is the owner, and whether access is granted (otherwise a response has
// already been written: 404 for invisible notes).
func (s *server) noteFor(w http.ResponseWriter, u user, idStr string) (note, bool, bool) {
	id, valid := parseID(idStr)
	if !valid {
		writeErr(w, http.StatusNotFound, "note not found")
		return note{}, false, false
	}
	list, err := s.queryNotes(selectNote+" WHERE n.id = ?", id)
	if err != nil {
		internalErr(w)
		return note{}, false, false
	}
	if len(list) == 0 {
		writeErr(w, http.StatusNotFound, "note not found")
		return note{}, false, false
	}
	n := list[0]
	if n.Owner == u.username {
		return n, true, true
	}
	var one int
	err = s.db.QueryRow("SELECT 1 FROM shares WHERE note_id = ? AND user_id = ?", id, u.id).Scan(&one)
	if err == sql.ErrNoRows {
		writeErr(w, http.StatusNotFound, "note not found")
		return note{}, false, false
	}
	if err != nil {
		internalErr(w)
		return note{}, false, false
	}
	return n, false, true
}

func (s *server) createNote(w http.ResponseWriter, r *http.Request, u user) {
	m, ok := readObject(w, r)
	if !ok {
		return
	}
	title, pt, vt := strField(m, "title", 1, 200)
	if !pt || !vt {
		writeErr(w, http.StatusBadRequest, "title must be 1 to 200 characters")
		return
	}
	text, _, vx := strField(m, "text", 0, 10000)
	tag, _, vg := strField(m, "tag", 0, 30)
	if !vx || !vg {
		writeErr(w, http.StatusBadRequest, "invalid text or tag")
		return
	}
	now := time.Now().UnixMilli()
	res, err := s.db.Exec(
		"INSERT INTO notes (owner_id, title, text, tag, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
		u.id, title, text, tag, now, now)
	if err != nil {
		internalErr(w)
		return
	}
	id, err := res.LastInsertId()
	if err != nil {
		internalErr(w)
		return
	}
	writeJSON(w, http.StatusCreated, note{
		ID:        id,
		Title:     title,
		Text:      text,
		Tag:       tag,
		Owner:     u.username,
		CreatedAt: now,
		UpdatedAt: now,
	})
}

func (s *server) listNotes(w http.ResponseWriter, r *http.Request, u user) {
	q := r.URL.Query()

	sortBy := "created_at"
	if q.Has("sort") {
		switch v := q.Get("sort"); v {
		case "created_at", "updated_at", "title":
			sortBy = v
		default:
			writeErr(w, http.StatusBadRequest, "invalid sort")
			return
		}
	}

	desc := false
	if q.Has("order") {
		switch q.Get("order") {
		case "asc":
			desc = false
		case "desc":
			desc = true
		default:
			writeErr(w, http.StatusBadRequest, "invalid order")
			return
		}
	}

	limit := 50
	if q.Has("limit") {
		v, ok := parseNumber(q.Get("limit"))
		if !ok || v < 1 || v > 100 {
			writeErr(w, http.StatusBadRequest, "invalid limit")
			return
		}
		limit = v
	}

	offset := 0
	if q.Has("offset") {
		v, ok := parseNumber(q.Get("offset"))
		if !ok {
			writeErr(w, http.StatusBadRequest, "invalid offset")
			return
		}
		offset = v
	}

	hasTag := q.Has("tag")
	tag := q.Get("tag")
	hasQ := q.Has("q")
	needle := strings.ToLower(q.Get("q"))

	list, err := s.queryNotes(selectNote+" WHERE n.owner_id = ?", u.id)
	if err != nil {
		internalErr(w)
		return
	}

	filtered := []note{}
	for _, n := range list {
		if hasTag && n.Tag != tag {
			continue
		}
		if hasQ && !strings.Contains(strings.ToLower(n.Title), needle) &&
			!strings.Contains(strings.ToLower(n.Text), needle) {
			continue
		}
		filtered = append(filtered, n)
	}

	sort.Slice(filtered, func(i, j int) bool {
		a, b := filtered[i], filtered[j]
		var c int
		switch sortBy {
		case "title":
			c = strings.Compare(a.Title, b.Title)
		case "updated_at":
			c = cmpInt64(a.UpdatedAt, b.UpdatedAt)
		default:
			c = cmpInt64(a.CreatedAt, b.CreatedAt)
		}
		if c == 0 {
			c = cmpInt64(a.ID, b.ID)
		}
		if desc {
			return c > 0
		}
		return c < 0
	})

	start := offset
	if start > len(filtered) {
		start = len(filtered)
	}
	end := start + limit
	if end > len(filtered) {
		end = len(filtered)
	}
	page := filtered[start:end]
	writeJSON(w, http.StatusOK, map[string]any{"notes": page})
}

func (s *server) updateNote(w http.ResponseWriter, r *http.Request, u user, idStr string) {
	n, owner, ok := s.noteFor(w, u, idStr)
	if !ok {
		return
	}
	if !owner {
		writeErr(w, http.StatusForbidden, "only the owner can change this note")
		return
	}
	m, ok := readObject(w, r)
	if !ok {
		return
	}
	title, pt, vt := strField(m, "title", 1, 200)
	text, px, vx := strField(m, "text", 0, 10000)
	tag, pg, vg := strField(m, "tag", 0, 30)
	if !vt || !vx || !vg {
		writeErr(w, http.StatusBadRequest, "invalid title, text or tag")
		return
	}
	if pt {
		n.Title = title
	}
	if px {
		n.Text = text
	}
	if pg {
		n.Tag = tag
	}
	n.UpdatedAt = time.Now().UnixMilli()
	if _, err := s.db.Exec(
		"UPDATE notes SET title = ?, text = ?, tag = ?, updated_at = ? WHERE id = ?",
		n.Title, n.Text, n.Tag, n.UpdatedAt, n.ID); err != nil {
		internalErr(w)
		return
	}
	writeJSON(w, http.StatusOK, n)
}

func (s *server) deleteNote(w http.ResponseWriter, u user, idStr string) {
	n, owner, ok := s.noteFor(w, u, idStr)
	if !ok {
		return
	}
	if !owner {
		writeErr(w, http.StatusForbidden, "only the owner can delete this note")
		return
	}
	if _, err := s.db.Exec("DELETE FROM shares WHERE note_id = ?", n.ID); err != nil {
		internalErr(w)
		return
	}
	if _, err := s.db.Exec("DELETE FROM notes WHERE id = ?", n.ID); err != nil {
		internalErr(w)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

// ---------- sharing ----------

func (s *server) listShares(w http.ResponseWriter, u user, idStr string) {
	n, owner, ok := s.noteFor(w, u, idStr)
	if !ok {
		return
	}
	if !owner {
		writeErr(w, http.StatusForbidden, "only the owner can see the shares")
		return
	}
	names, err := s.queryStrings(
		"SELECT u.username FROM shares s JOIN users u ON u.id = s.user_id WHERE s.note_id = ? ORDER BY u.username",
		n.ID)
	if err != nil {
		internalErr(w)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"usernames": names})
}

func (s *server) addShare(w http.ResponseWriter, r *http.Request, u user, idStr string) {
	n, owner, ok := s.noteFor(w, u, idStr)
	if !ok {
		return
	}
	if !owner {
		writeErr(w, http.StatusForbidden, "only the owner can share this note")
		return
	}
	m, ok := readObject(w, r)
	if !ok {
		return
	}
	name, p, v := strField(m, "username", 3, 30)
	if !p || !v || !usernameRe.MatchString(name) {
		writeErr(w, http.StatusBadRequest, "invalid username")
		return
	}
	if name == u.username {
		writeErr(w, http.StatusBadRequest, "cannot share a note with its owner")
		return
	}
	var target int64
	err := s.db.QueryRow("SELECT id FROM users WHERE username = ?", name).Scan(&target)
	if err == sql.ErrNoRows {
		writeErr(w, http.StatusNotFound, "no such user")
		return
	}
	if err != nil {
		internalErr(w)
		return
	}
	if _, err := s.db.Exec(
		"INSERT OR IGNORE INTO shares (note_id, user_id, created_at) VALUES (?, ?, ?)",
		n.ID, target, time.Now().UnixMilli()); err != nil {
		internalErr(w)
		return
	}
	writeJSON(w, http.StatusCreated, map[string]string{"username": name})
}

func (s *server) removeShare(w http.ResponseWriter, u user, idStr, name string) {
	n, owner, ok := s.noteFor(w, u, idStr)
	if !ok {
		return
	}
	if !owner {
		writeErr(w, http.StatusForbidden, "only the owner can change the shares")
		return
	}
	var target int64
	err := s.db.QueryRow("SELECT id FROM users WHERE username = ?", name).Scan(&target)
	if err == sql.ErrNoRows {
		writeErr(w, http.StatusNotFound, "note is not shared with that user")
		return
	}
	if err != nil {
		internalErr(w)
		return
	}
	res, err := s.db.Exec("DELETE FROM shares WHERE note_id = ? AND user_id = ?", n.ID, target)
	if err != nil {
		internalErr(w)
		return
	}
	cnt, err := res.RowsAffected()
	if err != nil {
		internalErr(w)
		return
	}
	if cnt == 0 {
		writeErr(w, http.StatusNotFound, "note is not shared with that user")
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

func (s *server) sharedNotes(w http.ResponseWriter, u user) {
	list, err := s.queryNotes(selectNote+" JOIN shares s ON s.note_id = n.id WHERE s.user_id = ? ORDER BY n.id ASC", u.id)
	if err != nil {
		internalErr(w)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"notes": list})
}
```