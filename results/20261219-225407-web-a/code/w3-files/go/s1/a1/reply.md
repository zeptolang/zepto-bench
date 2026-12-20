```go
package main

import (
	"bytes"
	"crypto/rand"
	"crypto/sha256"
	"database/sql"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log"
	"net"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"time"
	"unicode"
	"unicode/utf8"

	_ "modernc.org/sqlite"

	"golang.org/x/crypto/bcrypt"
)

const (
	maxTotalBytes = 1000000
	maxNameBytes  = 255
	maxNameChars  = 100
	defaultCT     = "application/octet-stream"
	maxJSONBody   = 1 << 20
)

type server struct {
	db       *sql.DB
	filesDir string
	tmpDir   string
	mu       sync.Mutex // serializes file and quota operations
}

type fileInfo struct {
	Name       string `json:"name"`
	Size       int64  `json:"size"`
	ModifiedAt int64  `json:"modified_at"`
}

func main() {
	if len(os.Args) != 3 {
		fmt.Fprintln(os.Stderr, "usage: service PORT DATADIR")
		os.Exit(2)
	}
	port := os.Args[1]
	dataDir, err := filepath.Abs(os.Args[2])
	if err != nil {
		log.Fatal(err)
	}
	if err := os.MkdirAll(dataDir, 0755); err != nil {
		log.Fatal(err)
	}
	s := &server{
		filesDir: filepath.Join(dataDir, "files"),
		tmpDir:   filepath.Join(dataDir, "tmp"),
	}
	if err := os.MkdirAll(s.filesDir, 0755); err != nil {
		log.Fatal(err)
	}
	os.RemoveAll(s.tmpDir)
	if err := os.MkdirAll(s.tmpDir, 0755); err != nil {
		log.Fatal(err)
	}

	dsn := "file:" + (&url.URL{Path: filepath.Join(dataDir, "meta.db")}).EscapedPath() +
		"?_pragma=busy_timeout(5000)&_pragma=journal_mode(WAL)&_pragma=foreign_keys(1)"
	db, err := sql.Open("sqlite", dsn)
	if err != nil {
		log.Fatal(err)
	}
	db.SetMaxOpenConns(1)
	s.db = db
	if err := s.initSchema(); err != nil {
		log.Fatal(err)
	}

	ln, err := net.Listen("tcp", net.JoinHostPort("127.0.0.1", port))
	if err != nil {
		log.Fatal(err)
	}
	srv := &http.Server{Handler: s, ReadHeaderTimeout: 15 * time.Second}
	log.Fatal(srv.Serve(ln))
}

func (s *server) initSchema() error {
	stmts := []string{
		`CREATE TABLE IF NOT EXISTS users (
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			username TEXT NOT NULL UNIQUE,
			pass_hash TEXT NOT NULL)`,
		`CREATE TABLE IF NOT EXISTS tokens (
			token TEXT PRIMARY KEY,
			user_id INTEGER NOT NULL REFERENCES users(id))`,
		`CREATE TABLE IF NOT EXISTS files (
			user_id INTEGER NOT NULL REFERENCES users(id),
			name TEXT NOT NULL,
			size INTEGER NOT NULL,
			content_type TEXT NOT NULL,
			modified_at INTEGER NOT NULL,
			PRIMARY KEY (user_id, name))`,
	}
	for _, st := range stmts {
		if _, err := s.db.Exec(st); err != nil {
			return err
		}
	}
	return nil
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

func (s *server) internal(w http.ResponseWriter, err error) {
	log.Printf("internal error: %v", err)
	writeErr(w, http.StatusInternalServerError, "internal error")
}

func methodNotAllowed(w http.ResponseWriter) {
	writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
}

func notFound(w http.ResponseWriter) {
	writeErr(w, http.StatusNotFound, "not found")
}

// readObject reads the body and requires it to be a JSON object.
func readObject(w http.ResponseWriter, r *http.Request) (map[string]json.RawMessage, bool) {
	data, err := io.ReadAll(io.LimitReader(r.Body, maxJSONBody+1))
	if err != nil || len(data) > maxJSONBody {
		writeErr(w, http.StatusBadRequest, "invalid body")
		return nil, false
	}
	var m map[string]json.RawMessage
	if err := json.Unmarshal(data, &m); err != nil || m == nil {
		writeErr(w, http.StatusBadRequest, "body must be a JSON object")
		return nil, false
	}
	return m, true
}

// getString returns a required string field.
func getString(m map[string]json.RawMessage, key string) (string, bool) {
	raw, ok := m[key]
	if !ok {
		return "", false
	}
	t := bytes.TrimSpace(raw)
	if len(t) == 0 || t[0] != '"' {
		return "", false
	}
	var s string
	if err := json.Unmarshal(t, &s); err != nil {
		return "", false
	}
	return s, true
}

func validUsername(u string) bool {
	if len(u) < 3 || len(u) > 30 {
		return false
	}
	for i := 0; i < len(u); i++ {
		c := u[i]
		if !((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '_') {
			return false
		}
	}
	return true
}

func validName(s string) bool {
	if !utf8.ValidString(s) {
		return false
	}
	if len(s) > maxNameBytes {
		return false
	}
	n := utf8.RuneCountInString(s)
	if n < 1 || n > maxNameChars {
		return false
	}
	if s == "." || s == ".." {
		return false
	}
	for _, r := range s {
		if r == '/' || r == '\\' || r == '"' || unicode.IsControl(r) {
			return false
		}
	}
	return true
}

// decodeName percent-decodes a raw path segment and validates it.
func decodeName(raw string) (string, bool) {
	n, err := url.PathUnescape(raw)
	if err != nil || !validName(n) {
		return "", false
	}
	return n, true
}

func hashPassword(pw string) (string, error) {
	sum := sha256.Sum256([]byte(pw))
	h, err := bcrypt.GenerateFromPassword([]byte(hex.EncodeToString(sum[:])), bcrypt.DefaultCost)
	if err != nil {
		return "", err
	}
	return string(h), nil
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

func pctEncodeAttr(s string) string {
	var b strings.Builder
	for i := 0; i < len(s); i++ {
		c := s[i]
		if (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') ||
			strings.IndexByte("!#$&+-.^_`|~", c) >= 0 {
			b.WriteByte(c)
		} else {
			fmt.Fprintf(&b, "%%%02X", c)
		}
	}
	return b.String()
}

func contentDisposition(name string) string {
	ascii := true
	for i := 0; i < len(name); i++ {
		c := name[i]
		if c < 0x20 || c >= 0x7f {
			ascii = false
			break
		}
	}
	if ascii {
		return `attachment; filename="` + name + `"`
	}
	fallback := make([]byte, 0, len(name))
	for i := 0; i < len(name); i++ {
		c := name[i]
		if c >= 0x20 && c < 0x7f && c != '"' && c != '\\' {
			fallback = append(fallback, c)
		} else {
			fallback = append(fallback, '_')
		}
	}
	return `attachment; filename="` + string(fallback) + `"; filename*=UTF-8''` + pctEncodeAttr(name)
}

// authenticate checks the bearer token and writes 401 on failure.
func (s *server) authenticate(w http.ResponseWriter, r *http.Request) (int64, string, string, bool) {
	h := r.Header.Get("Authorization")
	const prefix = "Bearer "
	if len(h) <= len(prefix) || !strings.EqualFold(h[:len(prefix)], prefix) {
		writeErr(w, http.StatusUnauthorized, "unauthorized")
		return 0, "", "", false
	}
	tok := strings.TrimSpace(h[len(prefix):])
	if tok == "" {
		writeErr(w, http.StatusUnauthorized, "unauthorized")
		return 0, "", "", false
	}
	var uid int64
	var uname string
	err := s.db.QueryRow(
		`SELECT u.id, u.username FROM tokens t JOIN users u ON u.id = t.user_id WHERE t.token = ?`,
		tok).Scan(&uid, &uname)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, http.StatusUnauthorized, "unauthorized")
		return 0, "", "", false
	}
	if err != nil {
		s.internal(w, err)
		return 0, "", "", false
	}
	return uid, uname, tok, true
}

// ---------- routing ----------

func (s *server) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	p := r.URL.EscapedPath()
	switch {
	case p == "/health":
		if r.Method != http.MethodGet {
			methodNotAllowed(w)
			return
		}
		writeJSON(w, http.StatusOK, map[string]string{"status": "ok"})

	case p == "/register":
		if r.Method != http.MethodPost {
			methodNotAllowed(w)
			return
		}
		s.register(w, r)

	case p == "/login":
		if r.Method != http.MethodPost {
			methodNotAllowed(w)
			return
		}
		s.login(w, r)

	case p == "/logout":
		if r.Method != http.MethodPost {
			methodNotAllowed(w)
			return
		}
		s.logout(w, r)

	case p == "/files":
		if r.Method != http.MethodGet {
			methodNotAllowed(w)
			return
		}
		s.list(w, r)

	case strings.HasPrefix(p, "/files/"):
		parts := strings.Split(p[len("/files/"):], "/")
		switch {
		case len(parts) == 1:
			s.fileOp(w, r, parts[0])
		case len(parts) == 2 && parts[1] == "rename":
			if r.Method != http.MethodPost {
				methodNotAllowed(w)
				return
			}
			s.rename(w, r, parts[0])
		default:
			notFound(w)
		}

	default:
		notFound(w)
	}
}

// ---------- accounts ----------

func (s *server) register(w http.ResponseWriter, r *http.Request) {
	m, ok := readObject(w, r)
	if !ok {
		return
	}
	username, ok1 := getString(m, "username")
	password, ok2 := getString(m, "password")
	if !ok1 || !ok2 {
		writeErr(w, http.StatusBadRequest, "username and password are required strings")
		return
	}
	if !validUsername(username) {
		writeErr(w, http.StatusBadRequest, "invalid username")
		return
	}
	pn := utf8.RuneCountInString(password)
	if pn < 8 || pn > 200 {
		writeErr(w, http.StatusBadRequest, "password must have 8 to 200 characters")
		return
	}
	var cnt int
	if err := s.db.QueryRow(`SELECT COUNT(*) FROM users WHERE username = ?`, username).Scan(&cnt); err != nil {
		s.internal(w, err)
		return
	}
	if cnt > 0 {
		writeErr(w, http.StatusConflict, "username taken")
		return
	}
	hash, err := hashPassword(password)
	if err != nil {
		s.internal(w, err)
		return
	}
	if _, err := s.db.Exec(`INSERT INTO users (username, pass_hash) VALUES (?, ?)`, username, hash); err != nil {
		if strings.Contains(err.Error(), "UNIQUE") {
			writeErr(w, http.StatusConflict, "username taken")
			return
		}
		s.internal(w, err)
		return
	}
	if err := os.MkdirAll(filepath.Join(s.filesDir, username), 0755); err != nil {
		s.internal(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, map[string]string{"username": username})
}

func (s *server) login(w http.ResponseWriter, r *http.Request) {
	m, ok := readObject(w, r)
	if !ok {
		return
	}
	username, ok1 := getString(m, "username")
	password, ok2 := getString(m, "password")
	if !ok1 || !ok2 {
		writeErr(w, http.StatusBadRequest, "username and password are required strings")
		return
	}
	var uid int64
	var hash string
	err := s.db.QueryRow(`SELECT id, pass_hash FROM users WHERE username = ?`, username).Scan(&uid, &hash)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, http.StatusUnauthorized, "invalid username or password")
		return
	}
	if err != nil {
		s.internal(w, err)
		return
	}
	if !checkPassword(hash, password) {
		writeErr(w, http.StatusUnauthorized, "invalid username or password")
		return
	}
	tok, err := newToken()
	if err != nil {
		s.internal(w, err)
		return
	}
	if _, err := s.db.Exec(`INSERT INTO tokens (token, user_id) VALUES (?, ?)`, tok, uid); err != nil {
		s.internal(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]string{"token": tok})
}

func (s *server) logout(w http.ResponseWriter, r *http.Request) {
	_, _, tok, ok := s.authenticate(w, r)
	if !ok {
		return
	}
	if _, err := s.db.Exec(`DELETE FROM tokens WHERE token = ?`, tok); err != nil {
		s.internal(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

// ---------- files ----------

func (s *server) fileOp(w http.ResponseWriter, r *http.Request, raw string) {
	switch r.Method {
	case http.MethodGet, http.MethodPut, http.MethodDelete:
	default:
		methodNotAllowed(w)
		return
	}
	uid, uname, _, ok := s.authenticate(w, r)
	if !ok {
		return
	}
	name, ok := decodeName(raw)
	if !ok {
		writeErr(w, http.StatusBadRequest, "invalid file name")
		return
	}
	switch r.Method {
	case http.MethodPut:
		s.putFile(w, r, uid, uname, name)
	case http.MethodGet:
		s.getFile(w, uid, uname, name)
	case http.MethodDelete:
		s.deleteFile(w, uid, uname, name)
	}
}

const upsertSQL = `INSERT INTO files (user_id, name, size, content_type, modified_at) VALUES (?, ?, ?, ?, ?)
	ON CONFLICT(user_id, name) DO UPDATE SET
		size = excluded.size,
		content_type = excluded.content_type,
		modified_at = excluded.modified_at`

func (s *server) putFile(w http.ResponseWriter, r *http.Request, uid int64, uname, name string) {
	ct := r.Header.Get("Content-Type")
	if ct == "" {
		ct = defaultCT
	}

	tmp, err := os.CreateTemp(s.tmpDir, "upload-*")
	if err != nil {
		s.internal(w, err)
		return
	}
	tmpPath := tmp.Name()
	defer func() {
		if tmpPath != "" {
			os.Remove(tmpPath)
		}
	}()

	n, err := io.Copy(tmp, io.LimitReader(r.Body, maxTotalBytes+1))
	if cerr := tmp.Close(); err == nil {
		err = cerr
	}
	if err != nil {
		writeErr(w, http.StatusBadRequest, "could not read body")
		return
	}
	if n > maxTotalBytes {
		writeErr(w, http.StatusRequestEntityTooLarge, "storage limit exceeded")
		return
	}
	if err := os.Chmod(tmpPath, 0644); err != nil {
		s.internal(w, err)
		return
	}

	s.mu.Lock()
	defer s.mu.Unlock()

	var oldSize int64
	exists := true
	err = s.db.QueryRow(`SELECT size FROM files WHERE user_id = ? AND name = ?`, uid, name).Scan(&oldSize)
	if errors.Is(err, sql.ErrNoRows) {
		exists = false
		err = nil
	}
	if err != nil {
		s.internal(w, err)
		return
	}

	var used int64
	if err := s.db.QueryRow(`SELECT COALESCE(SUM(size), 0) FROM files WHERE user_id = ?`, uid).Scan(&used); err != nil {
		s.internal(w, err)
		return
	}
	if used-oldSize+n > maxTotalBytes {
		writeErr(w, http.StatusRequestEntityTooLarge, "storage limit exceeded")
		return
	}

	dir := filepath.Join(s.filesDir, uname)
	if err := os.MkdirAll(dir, 0755); err != nil {
		s.internal(w, err)
		return
	}
	final := filepath.Join(dir, name)
	if err := os.Rename(tmpPath, final); err != nil {
		s.internal(w, err)
		return
	}
	tmpPath = ""

	now := time.Now().UnixMilli()
	if _, err := s.db.Exec(upsertSQL, uid, name, n, ct, now); err != nil {
		s.internal(w, err)
		return
	}

	status := http.StatusCreated
	if exists {
		status = http.StatusOK
	}
	writeJSON(w, status, fileInfo{Name: name, Size: n, ModifiedAt: now})
}

func (s *server) getFile(w http.ResponseWriter, uid int64, uname, name string) {
	s.mu.Lock()
	var size int64
	var ct string
	err := s.db.QueryRow(`SELECT size, content_type FROM files WHERE user_id = ? AND name = ?`,
		uid, name).Scan(&size, &ct)
	if errors.Is(err, sql.ErrNoRows) {
		s.mu.Unlock()
		writeErr(w, http.StatusNotFound, "file not found")
		return
	}
	if err != nil {
		s.mu.Unlock()
		s.internal(w, err)
		return
	}
	f, err := os.Open(filepath.Join(s.filesDir, uname, name))
	s.mu.Unlock()
	if err != nil {
		s.internal(w, err)
		return
	}
	defer f.Close()

	w.Header().Set("Content-Type", ct)
	w.Header().Set("Content-Length", fmt.Sprint(size))
	w.Header().Set("Content-Disposition", contentDisposition(name))
	w.WriteHeader(http.StatusOK)
	_, _ = io.Copy(w, f)
}

func (s *server) deleteFile(w http.ResponseWriter, uid int64, uname, name string) {
	s.mu.Lock()
	defer s.mu.Unlock()

	var cnt int
	if err := s.db.QueryRow(`SELECT COUNT(*) FROM files WHERE user_id = ? AND name = ?`, uid, name).Scan(&cnt); err != nil {
		s.internal(w, err)
		return
	}
	if cnt == 0 {
		writeErr(w, http.StatusNotFound, "file not found")
		return
	}
	path := filepath.Join(s.filesDir, uname, name)
	if err := os.Remove(path); err != nil && !os.IsNotExist(err) {
		s.internal(w, err)
		return
	}
	if _, err := s.db.Exec(`DELETE FROM files WHERE user_id = ? AND name = ?`, uid, name); err != nil {
		s.internal(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

func (s *server) rename(w http.ResponseWriter, r *http.Request, raw string) {
	uid, uname, _, ok := s.authenticate(w, r)
	if !ok {
		return
	}
	oldName, ok := decodeName(raw)
	if !ok {
		writeErr(w, http.StatusBadRequest, "invalid file name")
		return
	}
	m, ok := readObject(w, r)
	if !ok {
		return
	}
	newName, ok := getString(m, "new_name")
	if !ok {
		writeErr(w, http.StatusBadRequest, "new_name is required")
		return
	}
	if !validName(newName) {
		writeErr(w, http.StatusBadRequest, "invalid new name")
		return
	}

	s.mu.Lock()
	defer s.mu.Unlock()

	var size, modified int64
	err := s.db.QueryRow(`SELECT size, modified_at FROM files WHERE user_id = ? AND name = ?`,
		uid, oldName).Scan(&size, &modified)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, http.StatusNotFound, "file not found")
		return
	}
	if err != nil {
		s.internal(w, err)
		return
	}

	var cnt int
	if err := s.db.QueryRow(`SELECT COUNT(*) FROM files WHERE user_id = ? AND name = ?`, uid, newName).Scan(&cnt); err != nil {
		s.internal(w, err)
		return
	}
	if cnt > 0 {
		writeErr(w, http.StatusConflict, "a file with the new name already exists")
		return
	}

	dir := filepath.Join(s.filesDir, uname)
	oldPath := filepath.Join(dir, oldName)
	newPath := filepath.Join(dir, newName)
	if err := os.Rename(oldPath, newPath); err != nil {
		s.internal(w, err)
		return
	}
	if _, err := s.db.Exec(`UPDATE files SET name = ? WHERE user_id = ? AND name = ?`,
		newName, uid, oldName); err != nil {
		_ = os.Rename(newPath, oldPath)
		s.internal(w, err)
		return
	}
	writeJSON(w, http.StatusOK, fileInfo{Name: newName, Size: size, ModifiedAt: modified})
}

func (s *server) list(w http.ResponseWriter, r *http.Request) {
	uid, _, _, ok := s.authenticate(w, r)
	if !ok {
		return
	}
	q := r.URL.Query()
	sortCol := "name"
	if q.Has("sort") {
		switch v := q.Get("sort"); v {
		case "name", "size", "modified_at":
			sortCol = v
		default:
			writeErr(w, http.StatusBadRequest, "invalid sort")
			return
		}
	}
	dir := "ASC"
	if q.Has("order") {
		switch v := q.Get("order"); v {
		case "asc":
			dir = "ASC"
		case "desc":
			dir = "DESC"
		default:
			writeErr(w, http.StatusBadRequest, "invalid order")
			return
		}
	}

	query := fmt.Sprintf(`SELECT name, size, modified_at FROM files WHERE user_id = ? ORDER BY %s %s, name ASC`,
		sortCol, dir)
	rows, err := s.db.Query(query, uid)
	if err != nil {
		s.internal(w, err)
		return
	}
	files := []fileInfo{}
	var used int64
	for rows.Next() {
		var f fileInfo
		if err := rows.Scan(&f.Name, &f.Size, &f.ModifiedAt); err != nil {
			rows.Close()
			s.internal(w, err)
			return
		}
		used += f.Size
		files = append(files, f)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		s.internal(w, err)
		return
	}
	rows.Close()

	writeJSON(w, http.StatusOK, map[string]any{
		"files": files,
		"used":  used,
		"limit": maxTotalBytes,
	})
}
```