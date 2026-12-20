```go
package main

import (
	"crypto/rand"
	"crypto/subtle"
	"database/sql"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log"
	"math"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"time"
	"unicode/utf8"

	"golang.org/x/crypto/argon2"
	_ "modernc.org/sqlite"
)

const maxBodyBytes = 1000000

var (
	usernameRe = regexp.MustCompile(`^[A-Za-z0-9_]{3,30}$`)
	digitsRe   = regexp.MustCompile(`^[0-9]+$`)
)

type app struct {
	db *sql.DB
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
	OwnerID   int64  `json:"-"`
}

const (
	levelNone = iota
	levelRead
	levelOwner
)

const noteSelect = `SELECT n.id, n.owner_id, u.username, n.title, n.text, n.tag, n.created_at, n.updated_at
FROM notes n JOIN users u ON u.id = n.owner_id`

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

func methodNotAllowed(w http.ResponseWriter, allow string) {
	w.Header().Set("Allow", allow)
	writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
}

func runeLen(s string) int {
	return utf8.RuneCountInString(s)
}

func cmpInt(a, b int64) int {
	switch {
	case a < b:
		return -1
	case a > b:
		return 1
	}
	return 0
}

// parseDigits accepts only ASCII digits. Values beyond int64 are clamped to MaxInt64.
func parseDigits(s string) (int64, bool) {
	if !digitsRe.MatchString(s) {
		return 0, false
	}
	v, err := strconv.ParseInt(s, 10, 64)
	if err != nil {
		if errors.Is(err, strconv.ErrRange) {
			return math.MaxInt64, true
		}
		return 0, false
	}
	return v, true
}

// readObject reads the body and requires it to be a JSON object.
// It writes the error response itself when it returns false.
func readObject(w http.ResponseWriter, r *http.Request) (map[string]json.RawMessage, bool) {
	r.Body = http.MaxBytesReader(w, r.Body, maxBodyBytes)
	data, err := io.ReadAll(r.Body)
	if err != nil {
		var mbe *http.MaxBytesError
		if errors.As(err, &mbe) {
			writeErr(w, http.StatusRequestEntityTooLarge, "request body too large")
		} else {
			writeErr(w, http.StatusBadRequest, "cannot read body")
		}
		return nil, false
	}
	var m map[string]json.RawMessage
	if err := json.Unmarshal(data, &m); err != nil || m == nil {
		writeErr(w, http.StatusBadRequest, "body must be a JSON object")
		return nil, false
	}
	return m, true
}

// fieldString returns the string value of key. has is false when the key is absent.
// A null or non-string value is an error.
func fieldString(m map[string]json.RawMessage, key string) (string, bool, error) {
	raw, exists := m[key]
	if !exists {
		return "", false, nil
	}
	var v any
	if err := json.Unmarshal(raw, &v); err != nil {
		return "", false, err
	}
	s, isStr := v.(string)
	if !isStr {
		return "", false, fmt.Errorf("%s must be a string", key)
	}
	return s, true, nil
}

func requiredString(m map[string]json.RawMessage, key string) (string, error) {
	s, has, err := fieldString(m, key)
	if err != nil {
		return "", err
	}
	if !has {
		return "", fmt.Errorf("%s is required", key)
	}
	return s, nil
}

// ---------- passwords and tokens ----------

func hashPassword(pw string) (string, error) {
	salt := make([]byte, 16)
	if _, err := rand.Read(salt); err != nil {
		return "", err
	}
	key := argon2.IDKey([]byte(pw), salt, 2, 19*1024, 1, 32)
	return "argon2id$" + base64.RawStdEncoding.EncodeToString(salt) + "$" +
		base64.RawStdEncoding.EncodeToString(key), nil
}

func checkPassword(pw, enc string) bool {
	parts := strings.Split(enc, "$")
	if len(parts) != 3 {
		return false
	}
	salt, err1 := base64.RawStdEncoding.DecodeString(parts[1])
	want, err2 := base64.RawStdEncoding.DecodeString(parts[2])
	if err1 != nil || err2 != nil || len(want) == 0 {
		return false
	}
	got := argon2.IDKey([]byte(pw), salt, 2, 19*1024, 1, uint32(len(want)))
	return subtle.ConstantTimeCompare(got, want) == 1
}

func newToken() (string, error) {
	b := make([]byte, 32)
	if _, err := rand.Read(b); err != nil {
		return "", err
	}
	return base64.RawURLEncoding.EncodeToString(b), nil
}

// ---------- database ----------

func initDB(db *sql.DB) error {
	stmts := []string{
		`PRAGMA busy_timeout = 5000`,
		`PRAGMA journal_mode = WAL`,
		`CREATE TABLE IF NOT EXISTS users (
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			username TEXT NOT NULL UNIQUE,
			password_hash TEXT NOT NULL
		)`,
		`CREATE TABLE IF NOT EXISTS tokens (
			token TEXT PRIMARY KEY,
			user_id INTEGER NOT NULL
		)`,
		`CREATE TABLE IF NOT EXISTS notes (
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			owner_id INTEGER NOT NULL,
			title TEXT NOT NULL,
			text TEXT NOT NULL,
			tag TEXT NOT NULL,
			created_at INTEGER NOT NULL,
			updated_at INTEGER NOT NULL
		)`,
		`CREATE TABLE IF NOT EXISTS shares (
			note_id INTEGER NOT NULL,
			user_id INTEGER NOT NULL,
			PRIMARY KEY (note_id, user_id)
		)`,
		`CREATE INDEX IF NOT EXISTS idx_notes_owner ON notes(owner_id)`,
		`CREATE INDEX IF NOT EXISTS idx_shares_user ON shares(user_id)`,
	}
	for _, s := range stmts {
		if _, err := db.Exec(s); err != nil {
			return err
		}
	}
	return nil
}

func (a *app) queryNotes(query string, args ...any) ([]note, error) {
	rows, err := a.db.Query(query, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []note{}
	for rows.Next() {
		var n note
		if err := rows.Scan(&n.ID, &n.OwnerID, &n.Owner, &n.Title, &n.Text, &n.Tag,
			&n.CreatedAt, &n.UpdatedAt); err != nil {
			return nil, err
		}
		out = append(out, n)
	}
	return out, rows.Err()
}

func (a *app) fetchNote(id int64) (*note, error) {
	rows, err := a.queryNotes(noteSelect+" WHERE n.id = ?", id)
	if err != nil {
		return nil, err
	}
	if len(rows) == 0 {
		return nil, nil
	}
	return &rows[0], nil
}

// authenticate checks the Bearer token. It returns the user and the token string.
func (a *app) authenticate(r *http.Request) (user, string, bool) {
	h := r.Header.Get("Authorization")
	const pfx = "Bearer "
	if len(h) < len(pfx) || !strings.EqualFold(h[:len(pfx)], pfx) {
		return user{}, "", false
	}
	tok := strings.TrimSpace(h[len(pfx):])
	if tok == "" {
		return user{}, "", false
	}
	var u user
	err := a.db.QueryRow(`SELECT u.id, u.username FROM tokens t JOIN users u ON u.id = t.user_id
		WHERE t.token = ?`, tok).Scan(&u.id, &u.username)
	if err != nil {
		return user{}, "", false
	}
	return u, tok, true
}

// loadNote fetches a note the user may read. Users without access get 404.
// If needOwner is set, readers get 403.
func (a *app) loadNote(w http.ResponseWriter, id int64, u user, needOwner bool) (*note, bool) {
	n, err := a.fetchNote(id)
	if err != nil {
		serverError(w, err)
		return nil, false
	}
	if n == nil {
		writeErr(w, http.StatusNotFound, "not found")
		return nil, false
	}
	level := levelNone
	if n.OwnerID == u.id {
		level = levelOwner
	} else {
		var one int
		err := a.db.QueryRow(`SELECT 1 FROM shares WHERE note_id = ? AND user_id = ?`, id, u.id).Scan(&one)
		if err == nil {
			level = levelRead
		} else if !errors.Is(err, sql.ErrNoRows) {
			serverError(w, err)
			return nil, false
		}
	}
	if level == levelNone {
		writeErr(w, http.StatusNotFound, "not found")
		return nil, false
	}
	if needOwner && level != levelOwner {
		writeErr(w, http.StatusForbidden, "only the owner may do this")
		return nil, false
	}
	return n, true
}

// ---------- routing ----------

func (a *app) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	p := r.URL.Path
	switch p {
	case "/health":
		if r.Method != http.MethodGet {
			methodNotAllowed(w, http.MethodGet)
			return
		}
		writeJSON(w, http.StatusOK, map[string]string{"status": "ok"})
		return
	case "/register":
		if r.Method != http.MethodPost {
			methodNotAllowed(w, http.MethodPost)
			return
		}
		a.handleRegister(w, r)
		return
	case "/login":
		if r.Method != http.MethodPost {
			methodNotAllowed(w, http.MethodPost)
			return
		}
		a.handleLogin(w, r)
		return
	}

	u, token, ok := a.authenticate(r)
	if !ok {
		writeErr(w, http.StatusUnauthorized, "missing or invalid token")
		return
	}

	segs := strings.Split(strings.TrimPrefix(p, "/"), "/")
	switch segs[0] {
	case "logout":
		if len(segs) != 1 {
			writeErr(w, http.StatusNotFound, "not found")
			return
		}
		if r.Method != http.MethodPost {
			methodNotAllowed(w, http.MethodPost)
			return
		}
		a.handleLogout(w, token)
	case "me":
		if len(segs) != 1 {
			writeErr(w, http.StatusNotFound, "not found")
			return
		}
		if r.Method != http.MethodGet {
			methodNotAllowed(w, http.MethodGet)
			return
		}
		writeJSON(w, http.StatusOK, map[string]any{"id": u.id, "username": u.username})
	case "shared":
		if len(segs) != 1 {
			writeErr(w, http.StatusNotFound, "not found")
			return
		}
		if r.Method != http.MethodGet {
			methodNotAllowed(w, http.MethodGet)
			return
		}
		a.handleShared(w, u)
	case "notes":
		a.handleNotes(w, r, u, segs)
	default:
		writeErr(w, http.StatusNotFound, "not found")
	}
}

// ---------- accounts ----------

func (a *app) handleRegister(w http.ResponseWriter, r *http.Request) {
	m, ok := readObject(w, r)
	if !ok {
		return
	}
	username, err := requiredString(m, "username")
	if err != nil {
		writeErr(w, http.StatusBadRequest, err.Error())
		return
	}
	password, err := requiredString(m, "password")
	if err != nil {
		writeErr(w, http.StatusBadRequest, err.Error())
		return
	}
	if !usernameRe.MatchString(username) {
		writeErr(w, http.StatusBadRequest, "username must have 3 to 30 characters: A-Z a-z 0-9 _")
		return
	}
	if n := runeLen(password); n < 8 || n > 200 {
		writeErr(w, http.StatusBadRequest, "password must have 8 to 200 characters")
		return
	}
	var exists int
	err = a.db.QueryRow(`SELECT 1 FROM users WHERE username = ?`, username).Scan(&exists)
	if err == nil {
		writeErr(w, http.StatusConflict, "username already taken")
		return
	} else if !errors.Is(err, sql.ErrNoRows) {
		serverError(w, err)
		return
	}
	hash, err := hashPassword(password)
	if err != nil {
		serverError(w, err)
		return
	}
	res, err := a.db.Exec(`INSERT INTO users (username, password_hash) VALUES (?, ?)`, username, hash)
	if err != nil {
		if strings.Contains(err.Error(), "UNIQUE") {
			writeErr(w, http.StatusConflict, "username already taken")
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

func (a *app) handleLogin(w http.ResponseWriter, r *http.Request) {
	m, ok := readObject(w, r)
	if !ok {
		return
	}
	username, err := requiredString(m, "username")
	if err != nil {
		writeErr(w, http.StatusBadRequest, err.Error())
		return
	}
	password, err := requiredString(m, "password")
	if err != nil {
		writeErr(w, http.StatusBadRequest, err.Error())
		return
	}
	var id int64
	var hash string
	err = a.db.QueryRow(`SELECT id, password_hash FROM users WHERE username = ?`, username).Scan(&id, &hash)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, http.StatusUnauthorized, "wrong username or password")
		return
	}
	if err != nil {
		serverError(w, err)
		return
	}
	if !checkPassword(password, hash) {
		writeErr(w, http.StatusUnauthorized, "wrong username or password")
		return
	}
	tok, err := newToken()
	if err != nil {
		serverError(w, err)
		return
	}
	if _, err := a.db.Exec(`INSERT INTO tokens (token, user_id) VALUES (?, ?)`, tok, id); err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]string{"token": tok})
}

func (a *app) handleLogout(w http.ResponseWriter, token string) {
	if _, err := a.db.Exec(`DELETE FROM tokens WHERE token = ?`, token); err != nil {
		serverError(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

// ---------- notes ----------

func (a *app) handleNotes(w http.ResponseWriter, r *http.Request, u user, segs []string) {
	if len(segs) == 1 {
		switch r.Method {
		case http.MethodGet:
			a.listNotes(w, r, u)
		case http.MethodPost:
			a.createNote(w, r, u)
		default:
			methodNotAllowed(w, "GET, POST")
		}
		return
	}
	id, err := strconv.ParseInt(segs[1], 10, 64)
	if !digitsRe.MatchString(segs[1]) || err != nil {
		writeErr(w, http.StatusNotFound, "not found")
		return
	}
	switch {
	case len(segs) == 2:
		switch r.Method {
		case http.MethodGet:
			n, ok := a.loadNote(w, id, u, false)
			if !ok {
				return
			}
			writeJSON(w, http.StatusOK, n)
		case http.MethodPut:
			a.updateNote(w, r, u, id)
		case http.MethodDelete:
			a.deleteNote(w, u, id)
		default:
			methodNotAllowed(w, "GET, PUT, DELETE")
		}
	case len(segs) == 3 && segs[2] == "shares":
		switch r.Method {
		case http.MethodGet:
			a.listShares(w, u, id)
		case http.MethodPost:
			a.addShare(w, r, u, id)
		default:
			methodNotAllowed(w, "GET, POST")
		}
	case len(segs) == 4 && segs[2] == "shares":
		if r.Method != http.MethodDelete {
			methodNotAllowed(w, http.MethodDelete)
			return
		}
		a.removeShare(w, u, id, segs[3])
	default:
		writeErr(w, http.StatusNotFound, "not found")
	}
}

type noteInput struct {
	title, text, tag          string
	hasTitle, hasText, hasTag bool
}

func parseNoteInput(m map[string]json.RawMessage) (noteInput, error) {
	var in noteInput
	var err error
	if in.title, in.hasTitle, err = fieldString(m, "title"); err != nil {
		return in, err
	}
	if in.hasTitle {
		if n := runeLen(in.title); n < 1 || n > 200 {
			return in, errors.New("title must have 1 to 200 characters")
		}
	}
	if in.text, in.hasText, err = fieldString(m, "text"); err != nil {
		return in, err
	}
	if in.hasText && runeLen(in.text) > 10000 {
		return in, errors.New("text must have at most 10000 characters")
	}
	if in.tag, in.hasTag, err = fieldString(m, "tag"); err != nil {
		return in, err
	}
	if in.hasTag && runeLen(in.tag) > 30 {
		return in, errors.New("tag must have at most 30 characters")
	}
	return in, nil
}

func (a *app) createNote(w http.ResponseWriter, r *http.Request, u user) {
	m, ok := readObject(w, r)
	if !ok {
		return
	}
	in, err := parseNoteInput(m)
	if err != nil {
		writeErr(w, http.StatusBadRequest, err.Error())
		return
	}
	if !in.hasTitle {
		writeErr(w, http.StatusBadRequest, "title is required")
		return
	}
	now := time.Now().UnixMilli()
	res, err := a.db.Exec(`INSERT INTO notes (owner_id, title, text, tag, created_at, updated_at)
		VALUES (?, ?, ?, ?, ?, ?)`, u.id, in.title, in.text, in.tag, now, now)
	if err != nil {
		serverError(w, err)
		return
	}
	id, err := res.LastInsertId()
	if err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, note{
		ID:        id,
		Title:     in.title,
		Text:      in.text,
		Tag:       in.tag,
		Owner:     u.username,
		CreatedAt: now,
		UpdatedAt: now,
	})
}

func (a *app) listNotes(w http.ResponseWriter, r *http.Request, u user) {
	qs := r.URL.Query()

	sortBy := "created_at"
	if qs.Has("sort") {
		sortBy = qs.Get("sort")
		if sortBy != "created_at" && sortBy != "updated_at" && sortBy != "title" {
			writeErr(w, http.StatusBadRequest, "invalid sort")
			return
		}
	}
	desc := false
	if qs.Has("order") {
		switch qs.Get("order") {
		case "asc":
		case "desc":
			desc = true
		default:
			writeErr(w, http.StatusBadRequest, "invalid order")
			return
		}
	}
	limit := int64(50)
	if qs.Has("limit") {
		v, ok := parseDigits(qs.Get("limit"))
		if !ok || v < 1 || v > 100 {
			writeErr(w, http.StatusBadRequest, "invalid limit")
			return
		}
		limit = v
	}
	var offset int64
	if qs.Has("offset") {
		v, ok := parseDigits(qs.Get("offset"))
		if !ok {
			writeErr(w, http.StatusBadRequest, "invalid offset")
			return
		}
		offset = v
	}

	all, err := a.queryNotes(noteSelect+" WHERE n.owner_id = ? ORDER BY n.id", u.id)
	if err != nil {
		serverError(w, err)
		return
	}

	hasQ := qs.Has("q")
	search := strings.ToLower(qs.Get("q"))
	hasTag := qs.Has("tag")
	tag := qs.Get("tag")

	matched := make([]note, 0, len(all))
	for _, n := range all {
		if hasQ && !strings.Contains(strings.ToLower(n.Title), search) &&
			!strings.Contains(strings.ToLower(n.Text), search) {
			continue
		}
		if hasTag && n.Tag != tag {
			continue
		}
		matched = append(matched, n)
	}

	sort.Slice(matched, func(i, j int) bool {
		a, b := matched[i], matched[j]
		var c int
		switch sortBy {
		case "title":
			c = strings.Compare(a.Title, b.Title)
		case "updated_at":
			c = cmpInt(a.UpdatedAt, b.UpdatedAt)
		default:
			c = cmpInt(a.CreatedAt, b.CreatedAt)
		}
		if c == 0 {
			c = cmpInt(a.ID, b.ID)
		}
		if desc {
			return c > 0
		}
		return c < 0
	})

	total := int64(len(matched))
	start := offset
	if start > total {
		start = total
	}
	end := start + limit
	if end > total {
		end = total
	}
	writeJSON(w, http.StatusOK, map[string]any{"notes": matched[start:end]})
}

func (a *app) updateNote(w http.ResponseWriter, r *http.Request, u user, id int64) {
	m, ok := readObject(w, r)
	if !ok {
		return
	}
	in, err := parseNoteInput(m)
	if err != nil {
		writeErr(w, http.StatusBadRequest, err.Error())
		return
	}
	n, ok := a.loadNote(w, id, u, true)
	if !ok {
		return
	}
	if in.hasTitle {
		n.Title = in.title
	}
	if in.hasText {
		n.Text = in.text
	}
	if in.hasTag {
		n.Tag = in.tag
	}
	n.UpdatedAt = time.Now().UnixMilli()
	_, err = a.db.Exec(`UPDATE notes SET title = ?, text = ?, tag = ?, updated_at = ? WHERE id = ?`,
		n.Title, n.Text, n.Tag, n.UpdatedAt, n.ID)
	if err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, n)
}

func (a *app) deleteNote(w http.ResponseWriter, u user, id int64) {
	// Ownership is checked by loadNote; the writer is passed through a closure-free path.
	// loadNote needs the ResponseWriter, so the caller path is handled here directly.
	n, err := a.fetchNote(id)
	if err != nil {
		serverError(w, err)
		return
	}
	if n == nil {
		writeErr(w, http.StatusNotFound, "not found")
		return
	}
	if n.OwnerID != u.id {
		var one int
		err := a.db.QueryRow(`SELECT 1 FROM shares WHERE note_id = ? AND user_id = ?`, id, u.id).Scan(&one)
		if err == nil {
			writeErr(w, http.StatusForbidden, "only the owner may do this")
		} else if errors.Is(err, sql.ErrNoRows) {
			writeErr(w, http.StatusNotFound, "not found")
		} else {
			serverError(w, err)
		}
		return
	}
	if _, err := a.db.Exec(`DELETE FROM shares WHERE note_id = ?`, id); err != nil {
		serverError(w, err)
		return
	}
	if _, err := a.db.Exec(`DELETE FROM notes WHERE id = ?`, id); err != nil {
		serverError(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

// ---------- sharing ----------

func (a *app) listShares(w http.ResponseWriter, u user, id int64) {
	if _, ok := a.loadNote(w, id, u, true); !ok {
		return
	}
	rows, err := a.db.Query(`SELECT u.username FROM shares s JOIN users u ON u.id = s.user_id
		WHERE s.note_id = ? ORDER BY u.username`, id)
	if err != nil {
		serverError(w, err)
		return
	}
	defer rows.Close()
	names := []string{}
	for rows.Next() {
		var name string
		if err := rows.Scan(&name); err != nil {
			serverError(w, err)
			return
		}
		names = append(names, name)
	}
	if err := rows.Err(); err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"usernames": names})
}

func (a *app) addShare(w http.ResponseWriter, r *http.Request, u user, id int64) {
	m, ok := readObject(w, r)
	if !ok {
		return
	}
	username, err := requiredString(m, "username")
	if err != nil {
		writeErr(w, http.StatusBadRequest, err.Error())
		return
	}
	if !usernameRe.MatchString(username) {
		writeErr(w, http.StatusBadRequest, "invalid username")
		return
	}
	n, ok := a.loadNote(w, id, u, true)
	if !ok {
		return
	}
	if username == n.Owner {
		writeErr(w, http.StatusBadRequest, "cannot share a note with its owner")
		return
	}
	var targetID int64
	err = a.db.QueryRow(`SELECT id FROM users WHERE username = ?`, username).Scan(&targetID)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, http.StatusNotFound, "no such user")
		return
	}
	if err != nil {
		serverError(w, err)
		return
	}
	if _, err := a.db.Exec(`INSERT OR IGNORE INTO shares (note_id, user_id) VALUES (?, ?)`, id, targetID); err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, map[string]string{"username": username})
}

func (a *app) removeShare(w http.ResponseWriter, u user, id int64, username string) {
	if _, ok := a.loadNote(w, id, u, true); !ok {
		return
	}
	var targetID int64
	err := a.db.QueryRow(`SELECT id FROM users WHERE username = ?`, username).Scan(&targetID)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, http.StatusNotFound, "not shared with this user")
		return
	}
	if err != nil {
		serverError(w, err)
		return
	}
	res, err := a.db.Exec(`DELETE FROM shares WHERE note_id = ? AND user_id = ?`, id, targetID)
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
		writeErr(w, http.StatusNotFound, "not shared with this user")
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

func (a *app) handleShared(w http.ResponseWriter, u user) {
	notes, err := a.queryNotes(noteSelect+` JOIN shares s ON s.note_id = n.id
		WHERE s.user_id = ? ORDER BY n.id`, u.id)
	if err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"notes": notes})
}

// ---------- main ----------

func main() {
	if len(os.Args) != 3 {
		fmt.Fprintln(os.Stderr, "usage: service PORT DATADIR")
		os.Exit(2)
	}
	port, dir := os.Args[1], os.Args[2]

	if err := os.MkdirAll(dir, 0o755); err != nil {
		log.Fatal(err)
	}
	db, err := sql.Open("sqlite", filepath.Join(dir, "notes.db"))
	if err != nil {
		log.Fatal(err)
	}
	db.SetMaxOpenConns(1)
	db.SetMaxIdleConns(1)
	if err := initDB(db); err != nil {
		log.Fatal(err)
	}

	ln, err := net.Listen("tcp", net.JoinHostPort("127.0.0.1", port))
	if err != nil {
		log.Fatal(err)
	}
	srv := &http.Server{
		Handler:           &app{db: db},
		ReadHeaderTimeout: 10 * time.Second,
	}
	log.Fatal(srv.Serve(ln))
}
```