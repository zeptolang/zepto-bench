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
	"html/template"
	"io"
	"log"
	"net"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"sync"
	"time"
	"unicode/utf8"

	"golang.org/x/crypto/argon2"
	_ "modernc.org/sqlite"
)

const (
	maxBodyBytes   = 1 << 20
	maxURLLen      = 2000
	maxTitleLen    = 100
	maxClicksLimit = 1000000
	maxExpiresIn   = 31536000
	maxRefLen      = 500
	slugAlphabet   = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
	argonTime      = 2
	argonMemory    = 19 * 1024
	argonThreads   = 1
	argonKeyLen    = 32
)

const linkCols = "id, slug, owner_id, url, title, clicks, max_clicks, created_at, expires_at"

var schemaStmts = []string{
	`CREATE TABLE IF NOT EXISTS users (
		id INTEGER PRIMARY KEY AUTOINCREMENT,
		username TEXT NOT NULL UNIQUE,
		password_hash TEXT NOT NULL,
		created_at INTEGER NOT NULL
	)`,
	`CREATE TABLE IF NOT EXISTS links (
		id INTEGER PRIMARY KEY AUTOINCREMENT,
		slug TEXT NOT NULL UNIQUE,
		owner_id INTEGER NOT NULL,
		url TEXT NOT NULL,
		title TEXT NOT NULL DEFAULT '',
		clicks INTEGER NOT NULL DEFAULT 0,
		max_clicks INTEGER,
		created_at INTEGER NOT NULL,
		expires_at INTEGER
	)`,
	`CREATE INDEX IF NOT EXISTS links_owner_idx ON links(owner_id)`,
	`CREATE TABLE IF NOT EXISTS referrers (
		slug TEXT NOT NULL,
		referrer TEXT NOT NULL,
		clicks INTEGER NOT NULL,
		PRIMARY KEY (slug, referrer)
	)`,
}

var (
	usernameRe = regexp.MustCompile(`^[A-Za-z0-9_-]{3,30}$`)
	slugRe     = regexp.MustCompile(`^[A-Za-z0-9_-]{3,30}$`)
	pageTmpl   = template.Must(template.New("page").Parse(pageHTML))
)

const pageHTML = `<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Statistics: {{.Slug}}</title>
</head>
<body>
<h1>{{.Title}}</h1>
<p>Target: <a href="{{.URL}}">{{.URL}}</a></p>
<p>Clicks: <span id="clicks">{{.Clicks}}</span></p>
<table>
<thead><tr><th>Referrer</th><th>Clicks</th></tr></thead>
<tbody>
{{range .Refs}}<tr><td>{{if .IsLink}}<a href="{{.Text}}">{{.Text}}</a>{{else}}{{.Text}}{{end}}</td><td>{{.Clicks}}</td></tr>
{{end}}</tbody>
</table>
</body>
</html>
`

type server struct {
	db        *sql.DB
	mu        sync.RWMutex
	sessions  map[string]int64
	dummyHash string
}

type linkRec struct {
	ID        int64
	Slug      string
	OwnerID   int64
	URL       string
	Title     string
	Clicks    int64
	MaxClicks sql.NullInt64
	CreatedAt int64
	ExpiresAt sql.NullInt64
}

type linkOut struct {
	Slug      string  `json:"slug"`
	URL       string  `json:"url"`
	Title     string  `json:"title"`
	Clicks    int64   `json:"clicks"`
	MaxClicks *int64  `json:"max_clicks"`
	CreatedAt string  `json:"created_at"`
	ExpiresAt *string `json:"expires_at"`
}

type refOut struct {
	Referrer string `json:"referrer"`
	Clicks   int64  `json:"clicks"`
}

type statsOut struct {
	Clicks    int64    `json:"clicks"`
	Referrers []refOut `json:"referrers"`
}

type pageRef struct {
	Text   string
	IsLink bool
	Clicks int64
}

type pageData struct {
	Slug   string
	Title  string
	URL    string
	Clicks int64
	Refs   []pageRef
}

type rowScanner interface {
	Scan(dest ...any) error
}

type querier interface {
	QueryRow(query string, args ...any) *sql.Row
}

func (l linkRec) out() linkOut {
	o := linkOut{
		Slug:      l.Slug,
		URL:       l.URL,
		Title:     l.Title,
		Clicks:    l.Clicks,
		CreatedAt: fmtTime(l.CreatedAt),
	}
	if l.MaxClicks.Valid {
		v := l.MaxClicks.Int64
		o.MaxClicks = &v
	}
	if l.ExpiresAt.Valid {
		s := fmtTime(l.ExpiresAt.Int64)
		o.ExpiresAt = &s
	}
	return o
}

func fmtTime(unix int64) string {
	return time.Unix(unix, 0).UTC().Format(time.RFC3339)
}

func scanLink(s rowScanner) (linkRec, error) {
	var l linkRec
	err := s.Scan(&l.ID, &l.Slug, &l.OwnerID, &l.URL, &l.Title, &l.Clicks,
		&l.MaxClicks, &l.CreatedAt, &l.ExpiresAt)
	return l, err
}

func ownedLink(q querier, slug string, uid int64) (linkRec, error) {
	return scanLink(q.QueryRow("SELECT "+linkCols+" FROM links WHERE slug = ? AND owner_id = ?", slug, uid))
}

func main() {
	if len(os.Args) != 3 {
		fmt.Fprintln(os.Stderr, "usage: service PORT DATADIR")
		os.Exit(2)
	}
	port, datadir := os.Args[1], os.Args[2]

	db, err := openDB(datadir)
	if err != nil {
		log.Fatalf("database: %v", err)
	}

	s := &server{db: db, sessions: make(map[string]int64)}
	s.dummyHash, err = hashPassword("dummy-password-for-timing")
	if err != nil {
		log.Fatalf("hash: %v", err)
	}

	ln, err := net.Listen("tcp", net.JoinHostPort("127.0.0.1", port))
	if err != nil {
		log.Fatalf("listen: %v", err)
	}
	srv := &http.Server{Handler: s, ReadHeaderTimeout: 10 * time.Second}
	log.Fatal(srv.Serve(ln))
}

func openDB(dir string) (*sql.DB, error) {
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return nil, err
	}
	dsn := "file:" + filepath.Join(dir, "shortlinks.db") +
		"?_pragma=busy_timeout(5000)&_pragma=journal_mode(WAL)&_pragma=synchronous(NORMAL)"
	db, err := sql.Open("sqlite", dsn)
	if err != nil {
		return nil, err
	}
	// A single connection serializes all access, which keeps click counting
	// and max_clicks checks consistent without lock errors.
	db.SetMaxOpenConns(1)
	db.SetMaxIdleConns(1)
	db.SetConnMaxLifetime(0)
	for _, st := range schemaStmts {
		if _, err := db.Exec(st); err != nil {
			return nil, err
		}
	}
	return db, nil
}

// ---------- routing ----------

func (s *server) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	p := r.URL.Path
	switch {
	case p == "/health":
		if !methodIs(w, r, http.MethodGet) {
			return
		}
		writeJSON(w, http.StatusOK, map[string]string{"status": "ok"})
	case p == "/register":
		if !methodIs(w, r, http.MethodPost) {
			return
		}
		s.register(w, r)
	case p == "/login":
		if !methodIs(w, r, http.MethodPost) {
			return
		}
		s.login(w, r)
	case p == "/links":
		s.linksCollection(w, r)
	case strings.HasPrefix(p, "/links/"):
		rest := p[len("/links/"):]
		slug, sub := rest, ""
		if i := strings.IndexByte(rest, '/'); i >= 0 {
			slug, sub = rest[:i], rest[i+1:]
		}
		if slug == "" {
			writeErr(w, http.StatusNotFound, "not found")
			return
		}
		switch sub {
		case "":
			s.linkItem(w, r, slug)
		case "stats":
			s.linkStats(w, r, slug)
		case "page":
			s.linkPage(w, r, slug)
		default:
			writeErr(w, http.StatusNotFound, "not found")
		}
	case strings.HasPrefix(p, "/s/"):
		slug := p[len("/s/"):]
		if slug == "" || strings.Contains(slug, "/") {
			writeErr(w, http.StatusNotFound, "not found")
			return
		}
		if !methodIs(w, r, http.MethodGet) {
			return
		}
		s.follow(w, r, slug)
	default:
		writeErr(w, http.StatusNotFound, "not found")
	}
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

func methodIs(w http.ResponseWriter, r *http.Request, method string) bool {
	if r.Method != method {
		w.Header().Set("Allow", method)
		writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
		return false
	}
	return true
}

func dbFail(w http.ResponseWriter, err error) {
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, http.StatusNotFound, "not found")
		return
	}
	log.Printf("db error: %v", err)
	writeErr(w, http.StatusInternalServerError, "internal error")
}

func isUnique(err error) bool {
	return err != nil && strings.Contains(err.Error(), "UNIQUE constraint failed")
}

func readObject(r *http.Request) (map[string]json.RawMessage, error) {
	body, err := io.ReadAll(io.LimitReader(r.Body, maxBodyBytes+1))
	if err != nil {
		return nil, errors.New("cannot read body")
	}
	if len(body) > maxBodyBytes {
		return nil, errors.New("body too large")
	}
	var m map[string]json.RawMessage
	if err := json.Unmarshal(body, &m); err != nil || m == nil {
		return nil, errors.New("body must be a JSON object")
	}
	return m, nil
}

func isNull(raw json.RawMessage) bool {
	return string(bytes.TrimSpace(raw)) == "null"
}

func hasKey(m map[string]json.RawMessage, key string) bool {
	_, ok := m[key]
	return ok
}

func isNullValue(m map[string]json.RawMessage, key string) bool {
	raw, ok := m[key]
	return ok && isNull(raw)
}

// getString returns present=false for absent or null values.
func getString(m map[string]json.RawMessage, key string) (string, bool, error) {
	raw, ok := m[key]
	if !ok || isNull(raw) {
		return "", false, nil
	}
	var s string
	if err := json.Unmarshal(raw, &s); err != nil {
		return "", false, fmt.Errorf("%s must be a string", key)
	}
	return s, true, nil
}

// getInt returns present=false for absent or null values.
func getInt(m map[string]json.RawMessage, key string) (int64, bool, error) {
	raw, ok := m[key]
	if !ok || isNull(raw) {
		return 0, false, nil
	}
	var v int64
	if err := json.Unmarshal(raw, &v); err != nil {
		return 0, false, fmt.Errorf("%s must be an integer", key)
	}
	return v, true, nil
}

func validURL(s string) bool {
	if s == "" || utf8.RuneCountInString(s) > maxURLLen {
		return false
	}
	for _, c := range s {
		if c < 0x20 || c == 0x7f || c == ' ' {
			return false
		}
	}
	u, err := url.Parse(s)
	if err != nil {
		return false
	}
	if u.Scheme != "http" && u.Scheme != "https" {
		return false
	}
	return u.Hostname() != ""
}

func isWebAddress(s string) bool {
	u, err := url.Parse(s)
	if err != nil {
		return false
	}
	return (u.Scheme == "http" || u.Scheme == "https") && u.Host != ""
}

func truncateRunes(s string, n int) string {
	if utf8.RuneCountInString(s) <= n {
		return s
	}
	return string([]rune(s)[:n])
}

func randomBytes(n int) []byte {
	b := make([]byte, n)
	_, _ = rand.Read(b)
	return b
}

func randomSlug() string {
	b := randomBytes(8)
	for i := range b {
		b[i] = slugAlphabet[int(b[i])%len(slugAlphabet)]
	}
	return string(b)
}

func newToken() string {
	return base64.RawURLEncoding.EncodeToString(randomBytes(32))
}

// ---------- passwords ----------

func hashPassword(pw string) (string, error) {
	salt := randomBytes(16)
	key := argon2.IDKey([]byte(pw), salt, argonTime, argonMemory, argonThreads, argonKeyLen)
	return base64.RawStdEncoding.EncodeToString(salt) + "$" +
		base64.RawStdEncoding.EncodeToString(key), nil
}

func checkPassword(pw, stored string) bool {
	parts := strings.Split(stored, "$")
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

// ---------- auth ----------

func (s *server) auth(r *http.Request) (int64, bool) {
	h := r.Header.Get("Authorization")
	if len(h) < 7 || !strings.EqualFold(h[:7], "Bearer ") {
		return 0, false
	}
	tok := strings.TrimSpace(h[7:])
	if tok == "" {
		return 0, false
	}
	s.mu.RLock()
	uid, ok := s.sessions[tok]
	s.mu.RUnlock()
	return uid, ok
}

// ---------- users ----------

func (s *server) register(w http.ResponseWriter, r *http.Request) {
	m, err := readObject(r)
	if err != nil {
		writeErr(w, http.StatusBadRequest, err.Error())
		return
	}
	username, ok, err := getString(m, "username")
	if err != nil {
		writeErr(w, http.StatusBadRequest, err.Error())
		return
	}
	if !ok {
		writeErr(w, http.StatusBadRequest, "username is required")
		return
	}
	password, ok, err := getString(m, "password")
	if err != nil {
		writeErr(w, http.StatusBadRequest, err.Error())
		return
	}
	if !ok {
		writeErr(w, http.StatusBadRequest, "password is required")
		return
	}
	if !usernameRe.MatchString(username) {
		writeErr(w, http.StatusBadRequest, "invalid username")
		return
	}
	if n := utf8.RuneCountInString(password); n < 8 || n > 100 {
		writeErr(w, http.StatusBadRequest, "password must be 8-100 characters")
		return
	}
	hash, err := hashPassword(password)
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	res, err := s.db.Exec("INSERT INTO users (username, password_hash, created_at) VALUES (?, ?, ?)",
		username, hash, time.Now().Unix())
	if err != nil {
		if isUnique(err) {
			writeErr(w, http.StatusConflict, "username already taken")
			return
		}
		dbFail(w, err)
		return
	}
	id, _ := res.LastInsertId()
	writeJSON(w, http.StatusCreated, map[string]any{"id": id, "username": username})
}

func (s *server) login(w http.ResponseWriter, r *http.Request) {
	m, err := readObject(r)
	if err != nil {
		writeErr(w, http.StatusBadRequest, err.Error())
		return
	}
	username, ok, err := getString(m, "username")
	if err != nil {
		writeErr(w, http.StatusBadRequest, err.Error())
		return
	}
	if !ok {
		writeErr(w, http.StatusBadRequest, "username is required")
		return
	}
	password, ok, err := getString(m, "password")
	if err != nil {
		writeErr(w, http.StatusBadRequest, err.Error())
		return
	}
	if !ok {
		writeErr(w, http.StatusBadRequest, "password is required")
		return
	}

	var id int64
	var hash string
	err = s.db.QueryRow("SELECT id, password_hash FROM users WHERE username = ?", username).Scan(&id, &hash)
	if errors.Is(err, sql.ErrNoRows) {
		checkPassword(password, s.dummyHash)
		writeErr(w, http.StatusUnauthorized, "invalid username or password")
		return
	}
	if err != nil {
		dbFail(w, err)
		return
	}
	if !checkPassword(password, hash) {
		writeErr(w, http.StatusUnauthorized, "invalid username or password")
		return
	}
	token := newToken()
	s.mu.Lock()
	s.sessions[token] = id
	s.mu.Unlock()
	writeJSON(w, http.StatusOK, map[string]string{"token": token})
}

// ---------- links ----------

func (s *server) linksCollection(w http.ResponseWriter, r *http.Request) {
	uid, ok := s.auth(r)
	if !ok {
		writeErr(w, http.StatusUnauthorized, "unauthorized")
		return
	}
	switch r.Method {
	case http.MethodGet:
		s.listLinks(w, r, uid)
	case http.MethodPost:
		s.createLink(w, r, uid)
	default:
		w.Header().Set("Allow", "GET, POST")
		writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
	}
}

func (s *server) insertLink(rec *linkRec) error {
	res, err := s.db.Exec(
		`INSERT INTO links (slug, owner_id, url, title, clicks, max_clicks, created_at, expires_at)
		 VALUES (?, ?, ?, ?, 0, ?, ?, ?)`,
		rec.Slug, rec.OwnerID, rec.URL, rec.Title, rec.MaxClicks, rec.CreatedAt, rec.ExpiresAt)
	if err != nil {
		return err
	}
	rec.ID, _ = res.LastInsertId()
	return nil
}

func (s *server) createLink(w http.ResponseWriter, r *http.Request, uid int64) {
	m, err := readObject(r)
	if err != nil {
		writeErr(w, http.StatusBadRequest, err.Error())
		return
	}

	target, ok, err := getString(m, "url")
	if err != nil {
		writeErr(w, http.StatusBadRequest, err.Error())
		return
	}
	if !ok {
		writeErr(w, http.StatusBadRequest, "url is required")
		return
	}
	if !validURL(target) {
		writeErr(w, http.StatusBadRequest, "invalid url")
		return
	}

	slug, slugSet, err := getString(m, "slug")
	if err != nil {
		writeErr(w, http.StatusBadRequest, err.Error())
		return
	}
	if slugSet && !slugRe.MatchString(slug) {
		writeErr(w, http.StatusBadRequest, "invalid slug")
		return
	}

	title, _, err := getString(m, "title")
	if err != nil {
		writeErr(w, http.StatusBadRequest, err.Error())
		return
	}
	if utf8.RuneCountInString(title) > maxTitleLen {
		writeErr(w, http.StatusBadRequest, "title too long")
		return
	}

	var maxVal sql.NullInt64
	mc, set, err := getInt(m, "max_clicks")
	if err != nil {
		writeErr(w, http.StatusBadRequest, err.Error())
		return
	}
	if set {
		if mc < 1 || mc > maxClicksLimit {
			writeErr(w, http.StatusBadRequest, "max_clicks out of range")
			return
		}
		maxVal = sql.NullInt64{Int64: mc, Valid: true}
	}

	now := time.Now().Unix()
	var expVal sql.NullInt64
	ei, set, err := getInt(m, "expires_in")
	if err != nil {
		writeErr(w, http.StatusBadRequest, err.Error())
		return
	}
	if set {
		if ei < 1 || ei > maxExpiresIn {
			writeErr(w, http.StatusBadRequest, "expires_in out of range")
			return
		}
		expVal = sql.NullInt64{Int64: now + ei, Valid: true}
	}

	rec := linkRec{
		OwnerID:   uid,
		URL:       target,
		Title:     title,
		CreatedAt: now,
		MaxClicks: maxVal,
		ExpiresAt: expVal,
	}

	if slugSet {
		rec.Slug = slug
		if err := s.insertLink(&rec); err != nil {
			if isUnique(err) {
				writeErr(w, http.StatusConflict, "slug already taken")
				return
			}
			dbFail(w, err)
			return
		}
	} else {
		err := errors.New("no slug attempt")
		for i := 0; i < 20; i++ {
			rec.Slug = randomSlug()
			err = s.insertLink(&rec)
			if err == nil {
				break
			}
			if !isUnique(err) {
				break
			}
		}
		if err != nil {
			dbFail(w, err)
			return
		}
	}
	writeJSON(w, http.StatusCreated, rec.out())
}

func (s *server) listLinks(w http.ResponseWriter, r *http.Request, uid int64) {
	var order string
	switch r.URL.Query().Get("sort") {
	case "", "created":
		order = "created_at DESC, id DESC"
	case "clicks":
		order = "clicks DESC, created_at DESC, id DESC"
	case "slug":
		order = "slug ASC"
	default:
		writeErr(w, http.StatusBadRequest, "invalid sort")
		return
	}
	q := strings.ToLower(r.URL.Query().Get("q"))

	rows, err := s.db.Query("SELECT "+linkCols+" FROM links WHERE owner_id = ? ORDER BY "+order, uid)
	if err != nil {
		dbFail(w, err)
		return
	}
	defer rows.Close()

	out := []linkOut{}
	for rows.Next() {
		rec, err := scanLink(rows)
		if err != nil {
			dbFail(w, err)
			return
		}
		if q != "" && !strings.Contains(strings.ToLower(rec.Title), q) {
			continue
		}
		out = append(out, rec.out())
	}
	if err := rows.Err(); err != nil {
		dbFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, out)
}

func (s *server) linkItem(w http.ResponseWriter, r *http.Request, slug string) {
	uid, ok := s.auth(r)
	if !ok {
		writeErr(w, http.StatusUnauthorized, "unauthorized")
		return
	}
	switch r.Method {
	case http.MethodGet:
		rec, err := ownedLink(s.db, slug, uid)
		if err != nil {
			dbFail(w, err)
			return
		}
		writeJSON(w, http.StatusOK, rec.out())
	case http.MethodPatch:
		s.patchLink(w, r, uid, slug)
	case http.MethodDelete:
		s.deleteLink(w, uid, slug)
	default:
		w.Header().Set("Allow", "GET, PATCH, DELETE")
		writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
	}
}

func (s *server) patchLink(w http.ResponseWriter, r *http.Request, uid int64, slug string) {
	rec, err := ownedLink(s.db, slug, uid)
	if err != nil {
		dbFail(w, err)
		return
	}
	m, err := readObject(r)
	if err != nil {
		writeErr(w, http.StatusBadRequest, err.Error())
		return
	}

	if hasKey(m, "url") {
		v, ok, err := getString(m, "url")
		if err != nil || !ok || !validURL(v) {
			writeErr(w, http.StatusBadRequest, "invalid url")
			return
		}
		rec.URL = v
	}
	if hasKey(m, "title") {
		v, _, err := getString(m, "title")
		if err != nil {
			writeErr(w, http.StatusBadRequest, err.Error())
			return
		}
		if utf8.RuneCountInString(v) > maxTitleLen {
			writeErr(w, http.StatusBadRequest, "title too long")
			return
		}
		rec.Title = v
	}
	if hasKey(m, "max_clicks") {
		if isNullValue(m, "max_clicks") {
			rec.MaxClicks = sql.NullInt64{}
		} else {
			v, _, err := getInt(m, "max_clicks")
			if err != nil || v < 1 || v > maxClicksLimit {
				writeErr(w, http.StatusBadRequest, "max_clicks out of range")
				return
			}
			rec.MaxClicks = sql.NullInt64{Int64: v, Valid: true}
		}
	}
	if hasKey(m, "expires_in") {
		if isNullValue(m, "expires_in") {
			rec.ExpiresAt = sql.NullInt64{}
		} else {
			v, _, err := getInt(m, "expires_in")
			if err != nil || v < 1 || v > maxExpiresIn {
				writeErr(w, http.StatusBadRequest, "expires_in out of range")
				return
			}
			rec.ExpiresAt = sql.NullInt64{Int64: time.Now().Unix() + v, Valid: true}
		}
	}

	res, err := s.db.Exec("UPDATE links SET url = ?, title = ?, max_clicks = ?, expires_at = ? WHERE id = ?",
		rec.URL, rec.Title, rec.MaxClicks, rec.ExpiresAt, rec.ID)
	if err != nil {
		dbFail(w, err)
		return
	}
	if n, _ := res.RowsAffected(); n == 0 {
		writeErr(w, http.StatusNotFound, "not found")
		return
	}
	fresh, err := ownedLink(s.db, slug, uid)
	if err != nil {
		dbFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, fresh.out())
}

func (s *server) deleteLink(w http.ResponseWriter, uid int64, slug string) {
	rec, err := ownedLink(s.db, slug, uid)
	if err != nil {
		dbFail(w, err)
		return
	}
	tx, err := s.db.Begin()
	if err != nil {
		dbFail(w, err)
		return
	}
	defer tx.Rollback()
	if _, err := tx.Exec("DELETE FROM referrers WHERE slug = ?", rec.Slug); err != nil {
		dbFail(w, err)
		return
	}
	if _, err := tx.Exec("DELETE FROM links WHERE id = ?", rec.ID); err != nil {
		dbFail(w, err)
		return
	}
	if err := tx.Commit(); err != nil {
		dbFail(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

func (s *server) referrers(slug string) ([]refOut, error) {
	rows, err := s.db.Query(
		"SELECT referrer, clicks FROM referrers WHERE slug = ? ORDER BY clicks DESC, referrer ASC", slug)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []refOut{}
	for rows.Next() {
		var x refOut
		if err := rows.Scan(&x.Referrer, &x.Clicks); err != nil {
			return nil, err
		}
		out = append(out, x)
	}
	return out, rows.Err()
}

func (s *server) linkStats(w http.ResponseWriter, r *http.Request, slug string) {
	uid, ok := s.auth(r)
	if !ok {
		writeErr(w, http.StatusUnauthorized, "unauthorized")
		return
	}
	if !methodIs(w, r, http.MethodGet) {
		return
	}
	rec, err := ownedLink(s.db, slug, uid)
	if err != nil {
		dbFail(w, err)
		return
	}
	refs, err := s.referrers(slug)
	if err != nil {
		dbFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, statsOut{Clicks: rec.Clicks, Referrers: refs})
}

func (s *server) linkPage(w http.ResponseWriter, r *http.Request, slug string) {
	uid, ok := s.auth(r)
	if !ok {
		writeErr(w, http.StatusUnauthorized, "unauthorized")
		return
	}
	if !methodIs(w, r, http.MethodGet) {
		return
	}
	rec, err := ownedLink(s.db, slug, uid)
	if err != nil {
		dbFail(w, err)
		return
	}
	refs, err := s.referrers(slug)
	if err != nil {
		dbFail(w, err)
		return
	}
	data := pageData{Slug: rec.Slug, Title: rec.Title, URL: rec.URL, Clicks: rec.Clicks}
	for _, x := range refs {
		pr := pageRef{Text: x.Referrer, Clicks: x.Clicks}
		if x.Referrer == "" {
			pr.Text = "(none)"
		} else if isWebAddress(x.Referrer) {
			pr.IsLink = true
		}
		data.Refs = append(data.Refs, pr)
	}
	var buf bytes.Buffer
	if err := pageTmpl.Execute(&buf, data); err != nil {
		log.Printf("template error: %v", err)
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	w.WriteHeader(http.StatusOK)
	_, _ = w.Write(buf.Bytes())
}

// ---------- following links ----------

func (s *server) follow(w http.ResponseWriter, r *http.Request, slug string) {
	referer := truncateRunes(r.Header.Get("Referer"), maxRefLen)
	now := time.Now().Unix()

	tx, err := s.db.Begin()
	if err != nil {
		dbFail(w, err)
		return
	}
	defer tx.Rollback()

	var target string
	err = tx.QueryRow(
		`UPDATE links SET clicks = clicks + 1
		 WHERE slug = ?
		   AND (max_clicks IS NULL OR clicks < max_clicks)
		   AND (expires_at IS NULL OR expires_at > ?)
		 RETURNING url`, slug, now).Scan(&target)
	if errors.Is(err, sql.ErrNoRows) {
		var one int
		err2 := tx.QueryRow("SELECT 1 FROM links WHERE slug = ?", slug).Scan(&one)
		if errors.Is(err2, sql.ErrNoRows) {
			writeErr(w, http.StatusNotFound, "not found")
			return
		}
		if err2 != nil {
			dbFail(w, err2)
			return
		}
		writeErr(w, http.StatusGone, "link is no longer available")
		return
	}
	if err != nil {
		dbFail(w, err)
		return
	}

	if _, err := tx.Exec(
		`INSERT INTO referrers (slug, referrer, clicks) VALUES (?, ?, 1)
		 ON CONFLICT(slug, referrer) DO UPDATE SET clicks = clicks + 1`,
		slug, referer); err != nil {
		dbFail(w, err)
		return
	}
	if err := tx.Commit(); err != nil {
		dbFail(w, err)
		return
	}
	w.Header().Set("Location", target)
	w.WriteHeader(http.StatusFound)
}
```