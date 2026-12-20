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
	"net"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"sync"
	"syscall"
	"time"
	"unicode"
	"unicode/utf8"

	"golang.org/x/crypto/argon2"
	_ "modernc.org/sqlite"
)

const (
	quotaLimit  = 1000000
	maxJSONBody = 1 << 16
)

type server struct {
	db       *sql.DB
	filesDir string
	tmpDir   string
	// mu serializes file mutations against reads so that the quota check,
	// the file system change and the metadata change form one step.
	mu sync.RWMutex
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
	port, dataDir := os.Args[1], os.Args[2]

	s, err := newServer(dataDir)
	if err != nil {
		log.Fatal(err)
	}
	ln, err := net.Listen("tcp", "127.0.0.1:"+port)
	if err != nil {
		log.Fatal(err)
	}
	srv := &http.Server{Handler: s, ReadHeaderTimeout: 10 * time.Second}
	log.Fatal(srv.Serve(ln))
}

func newServer(dataDir string) (*server, error) {
	filesDir := filepath.Join(dataDir, "files")
	tmpDir := filepath.Join(dataDir, "tmp")
	if err := os.MkdirAll(dataDir, 0755); err != nil {
		return nil, err
	}
	if err := os.RemoveAll(tmpDir); err != nil {
		return nil, err
	}
	if err := os.MkdirAll(filesDir, 0755); err != nil {
		return nil, err
	}
	if err := os.MkdirAll(tmpDir, 0755); err != nil {
		return nil, err
	}

	db, err := sql.Open("sqlite", filepath.Join(dataDir, "meta.db"))
	if err != nil {
		return nil, err
	}
	db.SetMaxOpenConns(1)

	stmts := []string{
		"PRAGMA journal_mode = WAL",
		`CREATE TABLE IF NOT EXISTS users (
			username TEXT PRIMARY KEY,
			salt BLOB NOT NULL,
			hash BLOB NOT NULL,
			created_at INTEGER NOT NULL)`,
		`CREATE TABLE IF NOT EXISTS tokens (
			token TEXT PRIMARY KEY,
			username TEXT NOT NULL)`,
		`CREATE TABLE IF NOT EXISTS files (
			username TEXT NOT NULL,
			name TEXT NOT NULL,
			size INTEGER NOT NULL,
			content_type TEXT NOT NULL,
			modified_at INTEGER NOT NULL,
			PRIMARY KEY (username, name))`,
	}
	for _, q := range stmts {
		if _, err := db.Exec(q); err != nil {
			return nil, err
		}
	}
	return &server{db: db, filesDir: filesDir, tmpDir: tmpDir}, nil
}

// ---------- helpers ----------

func writeJSON(w http.ResponseWriter, status int, v any) {
	b, _ := json.Marshal(v)
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	w.Write(b)
}

func writeErr(w http.ResponseWriter, status int, msg string) {
	writeJSON(w, status, map[string]string{"error": msg})
}

func allow(w http.ResponseWriter, r *http.Request, method string) bool {
	if r.Method == method {
		return true
	}
	w.Header().Set("Allow", method)
	writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
	return false
}

// readObject reads the body and requires it to be a JSON object.
func readObject(r *http.Request) (map[string]any, bool) {
	body, err := io.ReadAll(io.LimitReader(r.Body, maxJSONBody))
	if err != nil {
		return nil, false
	}
	var m map[string]any
	if err := json.Unmarshal(body, &m); err != nil || m == nil {
		return nil, false
	}
	return m, true
}

func stringField(m map[string]any, key string) (string, bool) {
	v, ok := m[key]
	if !ok {
		return "", false
	}
	s, ok := v.(string)
	return s, ok
}

func validUsername(s string) bool {
	if len(s) < 3 || len(s) > 30 {
		return false
	}
	for i := 0; i < len(s); i++ {
		c := s[i]
		ok := (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '_'
		if !ok {
			return false
		}
	}
	return true
}

func validPassword(s string) bool {
	n := utf8.RuneCountInString(s)
	return n >= 8 && n <= 200
}

func validFileName(s string) bool {
	if s == "" || s == "." || s == ".." || !utf8.ValidString(s) {
		return false
	}
	n := 0
	for _, c := range s {
		n++
		if c == '/' || c == '\\' || c == '"' || unicode.IsControl(c) {
			return false
		}
	}
	return n <= 100
}

// decodeName percent-decodes a raw path segment and validates it as a file name.
func decodeName(raw string) (string, bool) {
	name, err := url.PathUnescape(raw)
	if err != nil || !validFileName(name) {
		return "", false
	}
	return name, true
}

func randBytes(n int) []byte {
	b := make([]byte, n)
	if _, err := rand.Read(b); err != nil {
		panic(err)
	}
	return b
}

func newToken() string {
	return base64.RawURLEncoding.EncodeToString(randBytes(32))
}

func hashPassword(pw string, salt []byte) []byte {
	return argon2.IDKey([]byte(pw), salt, 2, 19*1024, 1, 32)
}

func isAlnum(c byte) bool {
	return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9')
}

// contentDisposition builds an attachment header. Pure ASCII names are quoted
// as they are; names with non-ASCII characters also get an RFC 5987 filename*.
func contentDisposition(name string) string {
	var fb strings.Builder
	needStar := false
	for _, r := range name {
		if r >= 0x80 {
			needStar = true
		}
		if r >= 0x20 && r < 0x7f && r != '"' && r != '\\' {
			fb.WriteRune(r)
		} else {
			fb.WriteByte('_')
		}
	}
	h := `attachment; filename="` + fb.String() + `"`
	if needStar {
		var enc strings.Builder
		for i := 0; i < len(name); i++ {
			c := name[i]
			if isAlnum(c) || strings.IndexByte("!#$&+-.^_`|~", c) >= 0 {
				enc.WriteByte(c)
			} else {
				fmt.Fprintf(&enc, "%%%02X", c)
			}
		}
		h += "; filename*=UTF-8''" + enc.String()
	}
	return h
}

func fsErrStatus(err error) int {
	if errors.Is(err, syscall.ENAMETOOLONG) {
		return http.StatusBadRequest
	}
	return http.StatusInternalServerError
}

func (s *server) path(user, name string) string {
	return filepath.Join(s.filesDir, user, name)
}

// writeFile stores data as a complete new file at user/name, atomically.
func (s *server) writeFile(user, name string, data []byte) error {
	dir := filepath.Join(s.filesDir, user)
	if err := os.MkdirAll(dir, 0755); err != nil {
		return err
	}
	tmp, err := os.CreateTemp(s.tmpDir, "up-*")
	if err != nil {
		return err
	}
	tmpPath := tmp.Name()
	_, err = tmp.Write(data)
	if err == nil {
		err = tmp.Chmod(0644)
	}
	if cerr := tmp.Close(); err == nil {
		err = cerr
	}
	if err != nil {
		os.Remove(tmpPath)
		return err
	}
	if err := os.Rename(tmpPath, filepath.Join(dir, name)); err != nil {
		os.Remove(tmpPath)
		return err
	}
	return nil
}

// ---------- dispatch ----------

func (s *server) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	p := r.URL.EscapedPath()
	switch {
	case p == "/health":
		if !allow(w, r, http.MethodGet) {
			return
		}
		writeJSON(w, http.StatusOK, map[string]string{"status": "ok"})

	case p == "/register":
		if !allow(w, r, http.MethodPost) {
			return
		}
		s.register(w, r)

	case p == "/login":
		if !allow(w, r, http.MethodPost) {
			return
		}
		s.login(w, r)

	case p == "/logout":
		_, token, ok := s.authenticate(r)
		if !ok {
			writeErr(w, http.StatusUnauthorized, "unauthorized")
			return
		}
		if !allow(w, r, http.MethodPost) {
			return
		}
		if _, err := s.db.Exec("DELETE FROM tokens WHERE token = ?", token); err != nil {
			writeErr(w, http.StatusInternalServerError, "internal error")
			return
		}
		w.WriteHeader(http.StatusNoContent)

	case p == "/files":
		user, _, ok := s.authenticate(r)
		if !ok {
			writeErr(w, http.StatusUnauthorized, "unauthorized")
			return
		}
		if !allow(w, r, http.MethodGet) {
			return
		}
		s.list(w, r, user)

	case strings.HasPrefix(p, "/files/"):
		raw := p[len("/files/"):]
		user, _, ok := s.authenticate(r)
		if !ok {
			writeErr(w, http.StatusUnauthorized, "unauthorized")
			return
		}
		if strings.HasSuffix(raw, "/rename") {
			if !allow(w, r, http.MethodPost) {
				return
			}
			s.rename(w, r, user, strings.TrimSuffix(raw, "/rename"))
			return
		}
		switch r.Method {
		case http.MethodPut:
			s.put(w, r, user, raw)
		case http.MethodGet:
			s.get(w, r, user, raw)
		case http.MethodDelete:
			s.del(w, r, user, raw)
		default:
			w.Header().Set("Allow", "PUT, GET, DELETE")
			writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
		}

	default:
		writeErr(w, http.StatusNotFound, "not found")
	}
}

// authenticate returns the user and token of a valid Bearer header.
func (s *server) authenticate(r *http.Request) (string, string, bool) {
	h := r.Header.Get("Authorization")
	const prefix = "Bearer "
	if len(h) <= len(prefix) || !strings.EqualFold(h[:len(prefix)], prefix) {
		return "", "", false
	}
	tok := strings.TrimSpace(h[len(prefix):])
	if tok == "" {
		return "", "", false
	}
	var user string
	if err := s.db.QueryRow("SELECT username FROM tokens WHERE token = ?", tok).Scan(&user); err != nil {
		return "", "", false
	}
	return user, tok, true
}

// ---------- accounts ----------

func (s *server) register(w http.ResponseWriter, r *http.Request) {
	body, ok := readObject(r)
	if !ok {
		writeErr(w, http.StatusBadRequest, "body must be a JSON object")
		return
	}
	u, ok1 := stringField(body, "username")
	p, ok2 := stringField(body, "password")
	if !ok1 || !ok2 {
		writeErr(w, http.StatusBadRequest, "username and password are required strings")
		return
	}
	if !validUsername(u) {
		writeErr(w, http.StatusBadRequest, "invalid username")
		return
	}
	if !validPassword(p) {
		writeErr(w, http.StatusBadRequest, "invalid password")
		return
	}
	salt := randBytes(16)
	hash := hashPassword(p, salt)

	if err := os.MkdirAll(filepath.Join(s.filesDir, u), 0755); err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	_, err := s.db.Exec(
		"INSERT INTO users (username, salt, hash, created_at) VALUES (?, ?, ?, ?)",
		u, salt, hash, time.Now().UnixMilli())
	if err != nil {
		if strings.Contains(err.Error(), "UNIQUE") {
			writeErr(w, http.StatusConflict, "username already taken")
			return
		}
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	writeJSON(w, http.StatusCreated, map[string]string{"username": u})
}

func (s *server) login(w http.ResponseWriter, r *http.Request) {
	body, ok := readObject(r)
	if !ok {
		writeErr(w, http.StatusBadRequest, "body must be a JSON object")
		return
	}
	u, ok1 := stringField(body, "username")
	p, ok2 := stringField(body, "password")
	if !ok1 || !ok2 {
		writeErr(w, http.StatusBadRequest, "username and password are required strings")
		return
	}
	var salt, hash []byte
	err := s.db.QueryRow("SELECT salt, hash FROM users WHERE username = ?", u).Scan(&salt, &hash)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, http.StatusUnauthorized, "wrong username or password")
		return
	}
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	if subtle.ConstantTimeCompare(hashPassword(p, salt), hash) != 1 {
		writeErr(w, http.StatusUnauthorized, "wrong username or password")
		return
	}
	tok := newToken()
	if _, err := s.db.Exec("INSERT INTO tokens (token, username) VALUES (?, ?)", tok, u); err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	writeJSON(w, http.StatusOK, map[string]string{"token": tok})
}

// ---------- files ----------

func (s *server) put(w http.ResponseWriter, r *http.Request, user, raw string) {
	name, ok := decodeName(raw)
	if !ok {
		writeErr(w, http.StatusBadRequest, "invalid file name")
		return
	}
	ct := r.Header.Get("Content-Type")
	if ct == "" {
		ct = "application/octet-stream"
	}
	data, err := io.ReadAll(io.LimitReader(r.Body, quotaLimit+1))
	if err != nil {
		writeErr(w, http.StatusBadRequest, "could not read body")
		return
	}
	if len(data) > quotaLimit {
		writeErr(w, http.StatusRequestEntityTooLarge, "storage limit exceeded")
		return
	}
	size := int64(len(data))

	s.mu.Lock()
	defer s.mu.Unlock()

	var oldSize int64
	exists := true
	err = s.db.QueryRow("SELECT size FROM files WHERE username = ? AND name = ?", user, name).Scan(&oldSize)
	if errors.Is(err, sql.ErrNoRows) {
		exists = false
	} else if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	var used int64
	if err := s.db.QueryRow("SELECT COALESCE(SUM(size), 0) FROM files WHERE username = ?", user).Scan(&used); err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	if used-oldSize+size > quotaLimit {
		writeErr(w, http.StatusRequestEntityTooLarge, "storage limit exceeded")
		return
	}

	if err := s.writeFile(user, name, data); err != nil {
		writeErr(w, fsErrStatus(err), "could not store file")
		return
	}
	now := time.Now().UnixMilli()
	_, err = s.db.Exec(`INSERT INTO files (username, name, size, content_type, modified_at)
		VALUES (?, ?, ?, ?, ?)
		ON CONFLICT (username, name) DO UPDATE SET
			size = excluded.size,
			content_type = excluded.content_type,
			modified_at = excluded.modified_at`,
		user, name, size, ct, now)
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	status := http.StatusCreated
	if exists {
		status = http.StatusOK
	}
	writeJSON(w, status, fileInfo{Name: name, Size: size, ModifiedAt: now})
}

func (s *server) get(w http.ResponseWriter, r *http.Request, user, raw string) {
	name, ok := decodeName(raw)
	if !ok {
		writeErr(w, http.StatusBadRequest, "invalid file name")
		return
	}
	s.mu.RLock()
	defer s.mu.RUnlock()

	var ct string
	var size, mod int64
	err := s.db.QueryRow("SELECT content_type, size, modified_at FROM files WHERE username = ? AND name = ?",
		user, name).Scan(&ct, &size, &mod)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, http.StatusNotFound, "file not found")
		return
	}
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	data, err := os.ReadFile(s.path(user, name))
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "could not read file")
		return
	}
	w.Header().Set("Content-Type", ct)
	w.Header().Set("Content-Disposition", contentDisposition(name))
	w.Header().Set("Content-Length", strconv.Itoa(len(data)))
	w.Header().Set("X-Content-Type-Options", "nosniff")
	w.WriteHeader(http.StatusOK)
	w.Write(data)
}

func (s *server) del(w http.ResponseWriter, r *http.Request, user, raw string) {
	name, ok := decodeName(raw)
	if !ok {
		writeErr(w, http.StatusBadRequest, "invalid file name")
		return
	}
	s.mu.Lock()
	defer s.mu.Unlock()

	var size int64
	err := s.db.QueryRow("SELECT size FROM files WHERE username = ? AND name = ?", user, name).Scan(&size)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, http.StatusNotFound, "file not found")
		return
	}
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	if err := os.Remove(s.path(user, name)); err != nil && !errors.Is(err, os.ErrNotExist) {
		writeErr(w, http.StatusInternalServerError, "could not delete file")
		return
	}
	if _, err := s.db.Exec("DELETE FROM files WHERE username = ? AND name = ?", user, name); err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

func (s *server) rename(w http.ResponseWriter, r *http.Request, user, raw string) {
	name, ok := decodeName(raw)
	if !ok {
		writeErr(w, http.StatusBadRequest, "invalid file name")
		return
	}
	body, ok := readObject(r)
	if !ok {
		writeErr(w, http.StatusBadRequest, "body must be a JSON object")
		return
	}
	newName, ok := stringField(body, "new_name")
	if !ok {
		writeErr(w, http.StatusBadRequest, "new_name is required")
		return
	}
	if !validFileName(newName) {
		writeErr(w, http.StatusBadRequest, "invalid new name")
		return
	}

	s.mu.Lock()
	defer s.mu.Unlock()

	var size, mod int64
	err := s.db.QueryRow("SELECT size, modified_at FROM files WHERE username = ? AND name = ?",
		user, name).Scan(&size, &mod)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, http.StatusNotFound, "file not found")
		return
	}
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	var one int
	err = s.db.QueryRow("SELECT 1 FROM files WHERE username = ? AND name = ?", user, newName).Scan(&one)
	if err == nil {
		writeErr(w, http.StatusConflict, "a file with the new name already exists")
		return
	}
	if !errors.Is(err, sql.ErrNoRows) {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	if err := os.Rename(s.path(user, name), s.path(user, newName)); err != nil {
		writeErr(w, fsErrStatus(err), "could not rename file")
		return
	}
	if _, err := s.db.Exec("UPDATE files SET name = ? WHERE username = ? AND name = ?",
		newName, user, name); err != nil {
		// Try to restore the file on disk so that metadata and content stay in step.
		os.Rename(s.path(user, newName), s.path(user, name))
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	writeJSON(w, http.StatusOK, fileInfo{Name: newName, Size: size, ModifiedAt: mod})
}

func (s *server) list(w http.ResponseWriter, r *http.Request, user string) {
	q := r.URL.Query()

	sortBy := "name"
	if q.Has("sort") {
		switch v := q.Get("sort"); v {
		case "name", "size", "modified_at":
			sortBy = v
		default:
			writeErr(w, http.StatusBadRequest, "invalid sort")
			return
		}
	}
	dir := "asc"
	if q.Has("order") {
		switch v := q.Get("order"); v {
		case "asc", "desc":
			dir = v
		default:
			writeErr(w, http.StatusBadRequest, "invalid order")
			return
		}
	}
	var orderBy string
	if sortBy == "name" {
		orderBy = "name " + dir
	} else {
		orderBy = sortBy + " " + dir + ", name ASC"
	}

	s.mu.RLock()
	defer s.mu.RUnlock()

	rows, err := s.db.Query("SELECT name, size, modified_at FROM files WHERE username = ? ORDER BY "+orderBy, user)
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	defer rows.Close()

	files := []fileInfo{}
	var used int64
	for rows.Next() {
		var f fileInfo
		if err := rows.Scan(&f.Name, &f.Size, &f.ModifiedAt); err != nil {
			writeErr(w, http.StatusInternalServerError, "internal error")
			return
		}
		used += f.Size
		files = append(files, f)
	}
	if err := rows.Err(); err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{
		"files": files,
		"used":  used,
		"limit": quotaLimit,
	})
}
```