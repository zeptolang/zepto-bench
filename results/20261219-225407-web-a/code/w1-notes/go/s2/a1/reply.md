```go
package main

import (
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
	"time"
	"unicode/utf8"

	"golang.org/x/crypto/argon2"
	_ "modernc.org/sqlite"
)

const (
	maxBody      = 1000000
	argonTime    = 1
	argonMem     = 64 * 1024
	argonThreads = 4
	argonKeyLen  = 32
)

var usernameRe = regexp.MustCompile(`^[A-Za-z0-9_]{3,30}$`)

type app struct {
	db *sql.DB
}

type user struct {
	id       int64
	username string
	token    string
}

type noteRow struct {
	id        int64
	ownerID   int64
	owner     string
	title     string
	text      string
	tag       string
	createdAt int64
	updatedAt int64
}

type noteJSON struct {
	ID        int64  `json:"id"`
	Title     string `json:"title"`
	Text      string `json:"text"`
	Tag       string `json:"tag"`
	Owner     string `json:"owner"`
	CreatedAt int64  `json:"created_at"`
	UpdatedAt int64  `json:"updated_at"`
}

func toJSON(n noteRow) noteJSON {
	return noteJSON{
		ID:        n.id,
		Title:     n.title,
		Text:      n.text,
		Tag:       n.tag,
		Owner:     n.owner,
		CreatedAt: n.createdAt,
		UpdatedAt: n.updatedAt,
	}
}

const noteSelect = "SELECT n.id, n.owner_id, u.username, n.title, n.text, n.tag, n.created_at, n.updated_at FROM notes n JOIN users u ON u.id = n.owner_id"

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
	db.SetConnMaxLifetime(0)
	if err := initDB(db); err != nil {
		log.Fatal(err)
	}
	a := &app{db: db}
	ln, err := net.Listen("tcp", net.JoinHostPort("127.0.0.1", port))
	if err != nil {
		log.Fatal(err)
	}
	srv := &http.Server{Handler: a, ReadHeaderTimeout: 10 * time.Second}
	log.Fatal(srv.Serve(ln))
}

func initDB(db *sql.DB) error {
	stmts := []string{
		"PRAGMA busy_timeout = 5000",
		"PRAGMA journal_mode = WAL",
		`CREATE TABLE IF NOT EXISTS users (
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			username TEXT NOT NULL UNIQUE,
			password TEXT NOT NULL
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
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			note_id INTEGER NOT NULL,
			user_id INTEGER NOT NULL,
			UNIQUE(note_id, user_id)
		)`,
	}
	for _, s := range stmts {
		if _, err := db.Exec(s); err != nil {
			return err
		}
	}
	return nil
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

func badRequest(w http.ResponseWriter, msg string) {
	writeErr(w, http.StatusBadRequest, msg)
}

func notFound(w http.ResponseWriter) {
	writeErr(w, http.StatusNotFound, "not found")
}

func serverError(w http.ResponseWriter, err error) {
	log.Printf("internal error: %v", err)
	writeErr(w, http.StatusInternalServerError, "internal error")
}

func methodNotAllowed(w http.ResponseWriter, allowed string) {
	w.Header().Set("Allow", allowed)
	writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
}

func allow(w http.ResponseWriter, r *http.Request, methods ...string) bool {
	for _, m := range methods {
		if r.Method == m {
			return true
		}
	}
	methodNotAllowed(w, strings.Join(methods, ", "))
	return false
}

func readBody(w http.ResponseWriter, r *http.Request) (map[string]any, bool) {
	data, err := io.ReadAll(http.MaxBytesReader(w, r.Body, maxBody))
	if err != nil {
		var mbe *http.MaxBytesError
		if errors.As(err, &mbe) {
			writeErr(w, http.StatusRequestEntityTooLarge, "body too large")
		} else {
			badRequest(w, "unreadable body")
		}
		return nil, false
	}
	var m map[string]any
	if err := json.Unmarshal(data, &m); err != nil || m == nil {
		badRequest(w, "body must be a JSON object")
		return nil, false
	}
	return m, true
}

// getStr returns the value, whether the key is present, and whether the
// value is a string (a present non-string, including null, is invalid).
func getStr(m map[string]any, key string) (string, bool, bool) {
	v, ok := m[key]
	if !ok {
		return "", false, true
	}
	s, isStr := v.(string)
	if !isStr {
		return "", true, false
	}
	return s, true, true
}

func validLen(s string, min, max int) bool {
	n := utf8.RuneCountInString(s)
	return n >= min && n <= max
}

func isDigits(s string) bool {
	if s == "" {
		return false
	}
	for i := 0; i < len(s); i++ {
		if s[i] < '0' || s[i] > '9' {
			return false
		}
	}
	return true
}

func parseUint(s string) (int, bool) {
	if !isDigits(s) {
		return 0, false
	}
	if len(s) > 9 {
		return 1000000000, true
	}
	v, err := strconv.Atoi(s)
	return v, err == nil
}

func nowMs() int64 {
	return time.Now().UnixMilli()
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
	key := argon2.IDKey([]byte(pw), salt, argonTime, argonMem, argonThreads, argonKeyLen)
	return hex.EncodeToString(salt) + ":" + hex.EncodeToString(key), nil
}

func checkPassword(pw, stored string) bool {
	i := strings.IndexByte(stored, ':')
	if i < 0 {
		return false
	}
	salt, err1 := hex.DecodeString(stored[:i])
	want, err2 := hex.DecodeString(stored[i+1:])
	if err1 != nil || err2 != nil || len(want) == 0 {
		return false
	}
	got := argon2.IDKey([]byte(pw), salt, argonTime, argonMem, argonThreads, uint32(len(want)))
	return subtle.ConstantTimeCompare(got, want) == 1
}

// ---------- routing ----------

func (a *app) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	p := strings.TrimPrefix(r.URL.Path, "/")
	if p == "health" {
		if !allow(w, r, http.MethodGet) {
			return
		}
		writeJSON(w, http.StatusOK, map[string]string{"status": "ok"})
		return
	}
	parts := strings.Split(p, "/")
	if len(parts) == 1 && (parts[0] == "register" || parts[0] == "login") {
		if !allow(w, r, http.MethodPost) {
			return
		}
		if parts[0] == "register" {
			a.register(w, r)
		} else {
			a.login(w, r)
		}
		return
	}
	u, ok, err := a.authenticate(r)
	if err != nil {
		serverError(w, err)
		return
	}
	if !ok {
		writeErr(w, http.StatusUnauthorized, "missing or invalid token")
		return
	}
	a.route(w, r, u, parts)
}

func (a *app) authenticate(r *http.Request) (user, bool, error) {
	h := r.Header.Get("Authorization")
	if len(h) < 7 || !strings.EqualFold(h[:7], "Bearer ") {
		return user{}, false, nil
	}
	tok := strings.TrimSpace(h[7:])
	if tok == "" {
		return user{}, false, nil
	}
	var u user
	err := a.db.QueryRow(
		"SELECT u.id, u.username FROM tokens t JOIN users u ON u.id = t.user_id WHERE t.token = ?",
		tok,
	).Scan(&u.id, &u.username)
	if errors.Is(err, sql.ErrNoRows) {
		return user{}, false, nil
	}
	if err != nil {
		return user{}, false, err
	}
	u.token = tok
	return u, true, nil
}

func (a *app) route(w http.ResponseWriter, r *http.Request, u user, parts []string) {
	n := len(parts)
	switch {
	case n == 1 && parts[0] == "logout":
		if !allow(w, r, http.MethodPost) {
			return
		}
		a.logout(w, u)

	case n == 1 && parts[0] == "me":
		if !allow(w, r, http.MethodGet) {
			return
		}
		writeJSON(w, http.StatusOK, map[string]any{"id": u.id, "username": u.username})

	case n == 1 && parts[0] == "shared":
		if !allow(w, r, http.MethodGet) {
			return
		}
		a.listShared(w, u)

	case n == 1 && parts[0] == "notes":
		switch r.Method {
		case http.MethodGet:
			a.listNotes(w, r, u)
		case http.MethodPost:
			a.createNote(w, r, u)
		default:
			methodNotAllowed(w, "GET, POST")
		}

	case n == 2 && parts[0] == "notes":
		switch r.Method {
		case http.MethodGet:
			a.getNote(w, u, parts[1])
		case http.MethodPut:
			a.updateNote(w, r, u, parts[1])
		case http.MethodDelete:
			a.deleteNote(w, u, parts[1])
		default:
			methodNotAllowed(w, "GET, PUT, DELETE")
		}

	case n == 3 && parts[0] == "notes" && parts[2] == "shares":
		switch r.Method {
		case http.MethodGet:
			a.listShares(w, u, parts[1])
		case http.MethodPost:
			a.addShare(w, r, u, parts[1])
		default:
			methodNotAllowed(w, "GET, POST")
		}

	case n == 4 && parts[0] == "notes" && parts[2] == "shares":
		if !allow(w, r, http.MethodDelete) {
			return
		}
		a.removeShare(w, u, parts[1], parts[3])

	default:
		notFound(w)
	}
}

// ---------- accounts ----------

func (a *app) register(w http.ResponseWriter, r *http.Request) {
	m, ok := readBody(w, r)
	if !ok {
		return
	}
	username, has, valid := getStr(m, "username")
	if !has || !valid {
		badRequest(w, "username must be a string")
		return
	}
	password, has2, valid2 := getStr(m, "password")
	if !has2 || !valid2 {
		badRequest(w, "password must be a string")
		return
	}
	if !usernameRe.MatchString(username) {
		badRequest(w, "invalid username")
		return
	}
	if !validLen(password, 8, 200) {
		badRequest(w, "invalid password length")
		return
	}
	var cnt int
	if err := a.db.QueryRow("SELECT COUNT(*) FROM users WHERE username = ?", username).Scan(&cnt); err != nil {
		serverError(w, err)
		return
	}
	if cnt > 0 {
		writeErr(w, http.StatusConflict, "username taken")
		return
	}
	hash, err := hashPassword(password)
	if err != nil {
		serverError(w, err)
		return
	}
	res, err := a.db.Exec("INSERT INTO users (username, password) VALUES (?, ?)", username, hash)
	if err != nil {
		if strings.Contains(err.Error(), "UNIQUE") {
			writeErr(w, http.StatusConflict, "username taken")
			return
		}
		serverError(w, err)
		return
	}
	id, _ := res.LastInsertId()
	writeJSON(w, http.StatusCreated, map[string]any{"id": id, "username": username})
}

func (a *app) login(w http.ResponseWriter, r *http.Request) {
	m, ok := readBody(w, r)
	if !ok {
		return
	}
	username, has, valid := getStr(m, "username")
	if !has || !valid {
		badRequest(w, "username must be a string")
		return
	}
	password, has2, valid2 := getStr(m, "password")
	if !has2 || !valid2 {
		badRequest(w, "password must be a string")
		return
	}
	var id int64
	var stored string
	err := a.db.QueryRow("SELECT id, password FROM users WHERE username = ?", username).Scan(&id, &stored)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, http.StatusUnauthorized, "wrong username or password")
		return
	}
	if err != nil {
		serverError(w, err)
		return
	}
	if !checkPassword(password, stored) {
		writeErr(w, http.StatusUnauthorized, "wrong username or password")
		return
	}
	tok, err := newToken()
	if err != nil {
		serverError(w, err)
		return
	}
	if _, err := a.db.Exec("INSERT INTO tokens (token, user_id) VALUES (?, ?)", tok, id); err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]string{"token": tok})
}

func (a *app) logout(w http.ResponseWriter, u user) {
	if _, err := a.db.Exec("DELETE FROM tokens WHERE token = ?", u.token); err != nil {
		serverError(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

// ---------- notes ----------

type scanner interface {
	Scan(dest ...any) error
}

func scanNote(s scanner) (noteRow, error) {
	var n noteRow
	err := s.Scan(&n.id, &n.ownerID, &n.owner, &n.title, &n.text, &n.tag, &n.createdAt, &n.updatedAt)
	return n, err
}

func (a *app) loadNote(id int64) (noteRow, bool, error) {
	n, err := scanNote(a.db.QueryRow(noteSelect+" WHERE n.id = ?", id))
	if errors.Is(err, sql.ErrNoRows) {
		return noteRow{}, false, nil
	}
	if err != nil {
		return noteRow{}, false, err
	}
	return n, true, nil
}

// access resolves a note for a user. Strangers get 404; readers get 403
// when the operation needs the owner. Writes the error itself on failure.
func (a *app) access(w http.ResponseWriter, u user, idStr string, needOwner bool) (noteRow, bool) {
	if !isDigits(idStr) {
		notFound(w)
		return noteRow{}, false
	}
	id, err := strconv.ParseInt(idStr, 10, 64)
	if err != nil || id <= 0 {
		notFound(w)
		return noteRow{}, false
	}
	n, found, err := a.loadNote(id)
	if err != nil {
		serverError(w, err)
		return noteRow{}, false
	}
	if !found {
		notFound(w)
		return noteRow{}, false
	}
	if n.ownerID == u.id {
		return n, true
	}
	var one int
	err = a.db.QueryRow("SELECT 1 FROM shares WHERE note_id = ? AND user_id = ?", id, u.id).Scan(&one)
	if errors.Is(err, sql.ErrNoRows) {
		notFound(w)
		return noteRow{}, false
	}
	if err != nil {
		serverError(w, err)
		return noteRow{}, false
	}
	if needOwner {
		writeErr(w, http.StatusForbidden, "only the owner can do this")
		return noteRow{}, false
	}
	return n, true
}

func (a *app) createNote(w http.ResponseWriter, r *http.Request, u user) {
	m, ok := readBody(w, r)
	if !ok {
		return
	}
	title, has, valid := getStr(m, "title")
	if !has || !valid || !validLen(title, 1, 200) {
		badRequest(w, "invalid title")
		return
	}
	text, tHas, tValid := getStr(m, "text")
	if tHas && (!tValid || !validLen(text, 0, 10000)) {
		badRequest(w, "invalid text")
		return
	}
	tag, gHas, gValid := getStr(m, "tag")
	if gHas && (!gValid || !validLen(tag, 0, 30)) {
		badRequest(w, "invalid tag")
		return
	}
	now := nowMs()
	res, err := a.db.Exec(
		"INSERT INTO notes (owner_id, title, text, tag, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
		u.id, title, text, tag, now, now,
	)
	if err != nil {
		serverError(w, err)
		return
	}
	id, err := res.LastInsertId()
	if err != nil {
		serverError(w, err)
		return
	}
	n := noteRow{id: id, ownerID: u.id, owner: u.username, title: title, text: text, tag: tag, createdAt: now, updatedAt: now}
	writeJSON(w, http.StatusCreated, toJSON(n))
}

func (a *app) listNotes(w http.ResponseWriter, r *http.Request, u user) {
	q := r.URL.Query()
	search := q.Get("q")

	sortCols := map[string]string{
		"created_at": "n.created_at",
		"updated_at": "n.updated_at",
		"title":      "n.title",
	}
	sortKey := "created_at"
	if q.Has("sort") {
		sortKey = q.Get("sort")
	}
	col, ok := sortCols[sortKey]
	if !ok {
		badRequest(w, "invalid sort")
		return
	}

	dir := "ASC"
	if q.Has("order") {
		switch q.Get("order") {
		case "asc":
			dir = "ASC"
		case "desc":
			dir = "DESC"
		default:
			badRequest(w, "invalid order")
			return
		}
	}

	limit := 50
	if q.Has("limit") {
		v, ok := parseUint(q.Get("limit"))
		if !ok || v < 1 || v > 100 {
			badRequest(w, "invalid limit")
			return
		}
		limit = v
	}

	offset := 0
	if q.Has("offset") {
		v, ok := parseUint(q.Get("offset"))
		if !ok {
			badRequest(w, "invalid offset")
			return
		}
		offset = v
	}

	query := noteSelect + " WHERE n.owner_id = ?"
	args := []any{u.id}
	if q.Has("tag") {
		query += " AND n.tag = ?"
		args = append(args, q.Get("tag"))
	}
	query += " ORDER BY " + col + " " + dir + ", n.id " + dir

	rows, err := a.db.Query(query, args...)
	if err != nil {
		serverError(w, err)
		return
	}
	defer rows.Close()

	lower := strings.ToLower(search)
	notes := []noteJSON{}
	skipped := 0
	for rows.Next() {
		n, err := scanNote(rows)
		if err != nil {
			serverError(w, err)
			return
		}
		if search != "" &&
			!strings.Contains(strings.ToLower(n.title), lower) &&
			!strings.Contains(strings.ToLower(n.text), lower) {
			continue
		}
		if skipped < offset {
			skipped++
			continue
		}
		if len(notes) >= limit {
			break
		}
		notes = append(notes, toJSON(n))
	}
	if err := rows.Err(); err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"notes": notes})
}

func (a *app) getNote(w http.ResponseWriter, u user, idStr string) {
	n, ok := a.access(w, u, idStr, false)
	if !ok {
		return
	}
	writeJSON(w, http.StatusOK, toJSON(n))
}

func (a *app) updateNote(w http.ResponseWriter, r *http.Request, u user, idStr string) {
	n, ok := a.access(w, u, idStr, true)
	if !ok {
		return
	}
	m, ok := readBody(w, r)
	if !ok {
		return
	}
	if title, has, valid := getStr(m, "title"); has {
		if !valid || !validLen(title, 1, 200) {
			badRequest(w, "invalid title")
			return
		}
		n.title = title
	}
	if text, has, valid := getStr(m, "text"); has {
		if !valid || !validLen(text, 0, 10000) {
			badRequest(w, "invalid text")
			return
		}
		n.text = text
	}
	if tag, has, valid := getStr(m, "tag"); has {
		if !valid || !validLen(tag, 0, 30) {
			badRequest(w, "invalid tag")
			return
		}
		n.tag = tag
	}
	n.updatedAt = nowMs()
	if _, err := a.db.Exec(
		"UPDATE notes SET title = ?, text = ?, tag = ?, updated_at = ? WHERE id = ?",
		n.title, n.text, n.tag, n.updatedAt, n.id,
	); err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, toJSON(n))
}

func (a *app) deleteNote(w http.ResponseWriter, u user, idStr string) {
	n, ok := a.access(w, u, idStr, true)
	if !ok {
		return
	}
	tx, err := a.db.Begin()
	if err != nil {
		serverError(w, err)
		return
	}
	defer tx.Rollback()
	if _, err := tx.Exec("DELETE FROM shares WHERE note_id = ?", n.id); err != nil {
		serverError(w, err)
		return
	}
	if _, err := tx.Exec("DELETE FROM notes WHERE id = ?", n.id); err != nil {
		serverError(w, err)
		return
	}
	if err := tx.Commit(); err != nil {
		serverError(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

// ---------- sharing ----------

func (a *app) listShares(w http.ResponseWriter, u user, idStr string) {
	n, ok := a.access(w, u, idStr, true)
	if !ok {
		return
	}
	rows, err := a.db.Query(
		"SELECT u.username FROM shares s JOIN users u ON u.id = s.user_id WHERE s.note_id = ? ORDER BY s.id",
		n.id,
	)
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

func (a *app) addShare(w http.ResponseWriter, r *http.Request, u user, idStr string) {
	n, ok := a.access(w, u, idStr, true)
	if !ok {
		return
	}
	m, ok := readBody(w, r)
	if !ok {
		return
	}
	name, has, valid := getStr(m, "username")
	if !has || !valid {
		badRequest(w, "username must be a string")
		return
	}
	if !usernameRe.MatchString(name) {
		badRequest(w, "invalid username")
		return
	}
	if name == u.username {
		badRequest(w, "cannot share a note with its owner")
		return
	}
	var targetID int64
	err := a.db.QueryRow("SELECT id FROM users WHERE username = ?", name).Scan(&targetID)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, http.StatusNotFound, "user not found")
		return
	}
	if err != nil {
		serverError(w, err)
		return
	}
	if _, err := a.db.Exec("INSERT OR IGNORE INTO shares (note_id, user_id) VALUES (?, ?)", n.id, targetID); err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, map[string]string{"username": name})
}

func (a *app) removeShare(w http.ResponseWriter, u user, idStr, name string) {
	n, ok := a.access(w, u, idStr, true)
	if !ok {
		return
	}
	var targetID int64
	err := a.db.QueryRow("SELECT id FROM users WHERE username = ?", name).Scan(&targetID)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, http.StatusNotFound, "note is not shared with this user")
		return
	}
	if err != nil {
		serverError(w, err)
		return
	}
	res, err := a.db.Exec("DELETE FROM shares WHERE note_id = ? AND user_id = ?", n.id, targetID)
	if err != nil {
		serverError(w, err)
		return
	}
	affected, err := res.RowsAffected()
	if err != nil {
		serverError(w, err)
		return
	}
	if affected == 0 {
		writeErr(w, http.StatusNotFound, "note is not shared with this user")
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

func (a *app) listShared(w http.ResponseWriter, u user) {
	rows, err := a.db.Query(noteSelect+" JOIN shares s ON s.note_id = n.id WHERE s.user_id = ? ORDER BY n.id", u.id)
	if err != nil {
		serverError(w, err)
		return
	}
	defer rows.Close()
	notes := []noteJSON{}
	for rows.Next() {
		n, err := scanNote(rows)
		if err != nil {
			serverError(w, err)
			return
		}
		notes = append(notes, toJSON(n))
	}
	if err := rows.Err(); err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"notes": notes})
}
```