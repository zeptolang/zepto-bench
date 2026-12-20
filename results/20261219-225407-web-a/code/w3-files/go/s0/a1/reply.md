```go
package main

import (
	"crypto/rand"
	"crypto/sha256"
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
	"net/url"
	"os"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"sync"
	"syscall"
	"time"
	"unicode"
	"unicode/utf8"

	"golang.org/x/crypto/bcrypt"
	_ "modernc.org/sqlite"
)

const (
	maxFileSize  = 1000000
	maxUsedTotal = 1000000
	maxBodyJSON  = 1 << 20
)

type server struct {
	db      *sql.DB
	dataDir string
	mu      sync.Mutex
}

type fileInfo struct {
	Name       string `json:"name"`
	Size       int64  `json:"size"`
	ModifiedAt int64  `json:"modified_at"`
}

type storedFile struct {
	fileInfo
	ContentType string
}

func main() {
	if len(os.Args) != 3 {
		fmt.Fprintln(os.Stderr, "usage: service PORT DATADIR")
		os.Exit(2)
	}
	port, dataDir := os.Args[1], os.Args[2]

	for _, d := range []string{dataDir, filepath.Join(dataDir, "files"), filepath.Join(dataDir, "tmp")} {
		if err := os.MkdirAll(d, 0o755); err != nil {
			log.Fatalf("cannot create %s: %v", d, err)
		}
	}

	db, err := sql.Open("sqlite", filepath.Join(dataDir, "service.db"))
	if err != nil {
		log.Fatalf("open db: %v", err)
	}
	db.SetMaxOpenConns(1)

	stmts := []string{
		"PRAGMA journal_mode=WAL",
		"PRAGMA busy_timeout=5000",
		`CREATE TABLE IF NOT EXISTS users (
			username TEXT PRIMARY KEY,
			pwhash TEXT NOT NULL,
			created INTEGER NOT NULL)`,
		`CREATE TABLE IF NOT EXISTS tokens (
			token TEXT PRIMARY KEY,
			username TEXT NOT NULL,
			created INTEGER NOT NULL)`,
		`CREATE TABLE IF NOT EXISTS files (
			username TEXT NOT NULL,
			name TEXT NOT NULL,
			size INTEGER NOT NULL,
			modified_at INTEGER NOT NULL,
			content_type TEXT NOT NULL,
			PRIMARY KEY (username, name))`,
	}
	for _, st := range stmts {
		if _, err := db.Exec(st); err != nil {
			log.Fatalf("init db: %v", err)
		}
	}

	srv := &server{db: db, dataDir: dataDir}
	ln, err := net.Listen("tcp", net.JoinHostPort("127.0.0.1", port))
	if err != nil {
		log.Fatalf("listen: %v", err)
	}
	httpSrv := &http.Server{Handler: srv, ReadHeaderTimeout: 30 * time.Second}
	log.Fatal(httpSrv.Serve(ln))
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

func methodNotAllowed(w http.ResponseWriter) {
	writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
}

func readObject(r *http.Request) (map[string]any, bool) {
	data, err := io.ReadAll(io.LimitReader(r.Body, maxBodyJSON))
	if err != nil {
		return nil, false
	}
	var m map[string]any
	if err := json.Unmarshal(data, &m); err != nil || m == nil {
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

func validUsername(s string) bool {
	if len(s) < 3 || len(s) > 30 {
		return false
	}
	for i := 0; i < len(s); i++ {
		c := s[i]
		switch {
		case c >= 'A' && c <= 'Z', c >= 'a' && c <= 'z', c >= '0' && c <= '9', c == '_':
		default:
			return false
		}
	}
	return true
}

func validPassword(s string) bool {
	n := utf8.RuneCountInString(s)
	return n >= 8 && n <= 200
}

func validName(s string) bool {
	if s == "" || s == "." || s == ".." {
		return false
	}
	if !utf8.ValidString(s) {
		return false
	}
	if utf8.RuneCountInString(s) > 100 {
		return false
	}
	for _, r := range s {
		if r == '/' || r == '\\' || r == '"' || unicode.IsControl(r) {
			return false
		}
	}
	return true
}

// decodeName percent-decodes a raw path segment and validates it as a file name.
func decodeName(raw string) (string, bool) {
	name, err := url.PathUnescape(raw)
	if err != nil {
		return "", false
	}
	if !validName(name) {
		return "", false
	}
	return name, true
}

func prehash(password string) []byte {
	sum := sha256.Sum256([]byte(password))
	return []byte(hex.EncodeToString(sum[:]))
}

func newToken() (string, error) {
	b := make([]byte, 32)
	if _, err := rand.Read(b); err != nil {
		return "", err
	}
	return base64.RawURLEncoding.EncodeToString(b), nil
}

func rfc5987(s string) string {
	var b strings.Builder
	for i := 0; i < len(s); i++ {
		c := s[i]
		if (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || strings.IndexByte("-._~", c) >= 0 {
			b.WriteByte(c)
		} else {
			fmt.Fprintf(&b, "%%%02X", c)
		}
	}
	return b.String()
}

func contentDisposition(name string) string {
	ascii := true
	var fb strings.Builder
	for _, r := range name {
		if r < 0x20 || r > 0x7e {
			ascii = false
			fb.WriteByte('_')
		} else {
			fb.WriteRune(r)
		}
	}
	if ascii {
		return `attachment; filename="` + name + `"`
	}
	return `attachment; filename="` + fb.String() + `"; filename*=UTF-8''` + rfc5987(name)
}

func cmp64(a, b int64) int {
	if a < b {
		return -1
	}
	if a > b {
		return 1
	}
	return 0
}

func (s *server) userDir(user string) string {
	return filepath.Join(s.dataDir, "files", user)
}

func (s *server) filePath(user, name string) string {
	return filepath.Join(s.userDir(user), name)
}

func (s *server) tmpDir() string {
	return filepath.Join(s.dataDir, "tmp")
}

// ---------- routing ----------

func (s *server) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	p := r.URL.EscapedPath()
	m := r.Method

	switch {
	case p == "/health":
		if m != http.MethodGet {
			methodNotAllowed(w)
			return
		}
		writeJSON(w, http.StatusOK, map[string]string{"status": "ok"})

	case p == "/register":
		if m != http.MethodPost {
			methodNotAllowed(w)
			return
		}
		s.register(w, r)

	case p == "/login":
		if m != http.MethodPost {
			methodNotAllowed(w)
			return
		}
		s.login(w, r)

	case p == "/logout":
		if m != http.MethodPost {
			methodNotAllowed(w)
			return
		}
		_, token, ok := s.authenticate(w, r)
		if !ok {
			return
		}
		s.logout(w, token)

	case p == "/files":
		if m != http.MethodGet {
			methodNotAllowed(w)
			return
		}
		user, _, ok := s.authenticate(w, r)
		if !ok {
			return
		}
		s.list(w, r, user)

	case strings.HasPrefix(p, "/files/"):
		rest := p[len("/files/"):]
		if raw, found := strings.CutSuffix(rest, "/rename"); found {
			if m != http.MethodPost {
				methodNotAllowed(w)
				return
			}
			user, _, ok := s.authenticate(w, r)
			if !ok {
				return
			}
			s.rename(w, r, user, raw)
			return
		}
		if m != http.MethodPut && m != http.MethodGet && m != http.MethodDelete {
			methodNotAllowed(w)
			return
		}
		user, _, ok := s.authenticate(w, r)
		if !ok {
			return
		}
		switch m {
		case http.MethodPut:
			s.put(w, r, user, rest)
		case http.MethodGet:
			s.get(w, user, rest)
		case http.MethodDelete:
			s.del(w, user, rest)
		}

	default:
		writeErr(w, http.StatusNotFound, "not found")
	}
}

// authenticate checks the bearer token. It writes the error response itself.
func (s *server) authenticate(w http.ResponseWriter, r *http.Request) (string, string, bool) {
	h := r.Header.Get("Authorization")
	const prefix = "Bearer "
	if len(h) <= len(prefix) || !strings.EqualFold(h[:len(prefix)], prefix) {
		writeErr(w, http.StatusUnauthorized, "unauthorized")
		return "", "", false
	}
	token := strings.TrimSpace(h[len(prefix):])
	var user string
	err := s.db.QueryRow("SELECT username FROM tokens WHERE token = ?", token).Scan(&user)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, http.StatusUnauthorized, "unauthorized")
		return "", "", false
	}
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return "", "", false
	}
	return user, token, true
}

// ---------- accounts ----------

func (s *server) register(w http.ResponseWriter, r *http.Request) {
	body, ok := readObject(r)
	if !ok {
		writeErr(w, http.StatusBadRequest, "body must be a JSON object")
		return
	}
	username, ok1 := getString(body, "username")
	password, ok2 := getString(body, "password")
	if !ok1 || !ok2 {
		writeErr(w, http.StatusBadRequest, "username and password are required strings")
		return
	}
	if !validUsername(username) {
		writeErr(w, http.StatusBadRequest, "invalid username")
		return
	}
	if !validPassword(password) {
		writeErr(w, http.StatusBadRequest, "invalid password")
		return
	}
	hash, err := bcrypt.GenerateFromPassword(prehash(password), bcrypt.DefaultCost)
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}

	s.mu.Lock()
	defer s.mu.Unlock()

	var n int
	if err := s.db.QueryRow("SELECT COUNT(*) FROM users WHERE username = ?", username).Scan(&n); err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	if n > 0 {
		writeErr(w, http.StatusConflict, "username already taken")
		return
	}
	if _, err := s.db.Exec("INSERT INTO users (username, pwhash, created) VALUES (?, ?, ?)",
		username, string(hash), time.Now().UnixMilli()); err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	if err := os.MkdirAll(s.userDir(username), 0o755); err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	writeJSON(w, http.StatusCreated, map[string]string{"username": username})
}

func (s *server) login(w http.ResponseWriter, r *http.Request) {
	body, ok := readObject(r)
	if !ok {
		writeErr(w, http.StatusBadRequest, "body must be a JSON object")
		return
	}
	username, ok1 := getString(body, "username")
	password, ok2 := getString(body, "password")
	if !ok1 || !ok2 {
		writeErr(w, http.StatusBadRequest, "username and password are required strings")
		return
	}
	if !validUsername(username) || !validPassword(password) {
		writeErr(w, http.StatusBadRequest, "invalid username or password format")
		return
	}
	var hash string
	err := s.db.QueryRow("SELECT pwhash FROM users WHERE username = ?", username).Scan(&hash)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, http.StatusUnauthorized, "wrong username or password")
		return
	}
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	if bcrypt.CompareHashAndPassword([]byte(hash), prehash(password)) != nil {
		writeErr(w, http.StatusUnauthorized, "wrong username or password")
		return
	}
	token, err := newToken()
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	if _, err := s.db.Exec("INSERT INTO tokens (token, username, created) VALUES (?, ?, ?)",
		token, username, time.Now().UnixMilli()); err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	writeJSON(w, http.StatusOK, map[string]string{"token": token})
}

func (s *server) logout(w http.ResponseWriter, token string) {
	if _, err := s.db.Exec("DELETE FROM tokens WHERE token = ?", token); err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

// ---------- file helpers ----------

func (s *server) getRow(user, name string) (storedFile, bool, error) {
	var f storedFile
	err := s.db.QueryRow(
		"SELECT name, size, modified_at, content_type FROM files WHERE username = ? AND name = ?",
		user, name).Scan(&f.Name, &f.Size, &f.ModifiedAt, &f.ContentType)
	if errors.Is(err, sql.ErrNoRows) {
		return f, false, nil
	}
	if err != nil {
		return f, false, err
	}
	return f, true, nil
}

func (s *server) usedBytes(user string) (int64, error) {
	var u int64
	err := s.db.QueryRow("SELECT COALESCE(SUM(size), 0) FROM files WHERE username = ?", user).Scan(&u)
	return u, err
}

// writeContent writes data to a temp file and renames it into place.
func (s *server) writeContent(user, name string, data []byte) error {
	dir := s.userDir(user)
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return err
	}
	tmp, err := os.CreateTemp(s.tmpDir(), "upload-*")
	if err != nil {
		return err
	}
	tmpName := tmp.Name()
	_, err = tmp.Write(data)
	cerr := tmp.Close()
	if err == nil {
		err = cerr
	}
	if err != nil {
		os.Remove(tmpName)
		return err
	}
	_ = os.Chmod(tmpName, 0o644)
	if err := os.Rename(tmpName, filepath.Join(dir, name)); err != nil {
		os.Remove(tmpName)
		return err
	}
	return nil
}

// ---------- files ----------

func (s *server) put(w http.ResponseWriter, r *http.Request, user, rawName string) {
	name, ok := decodeName(rawName)
	if !ok {
		io.Copy(io.Discard, r.Body)
		writeErr(w, http.StatusBadRequest, "invalid file name")
		return
	}
	ct := r.Header.Get("Content-Type")
	if ct == "" {
		ct = "application/octet-stream"
	}
	data, err := io.ReadAll(io.LimitReader(r.Body, maxFileSize+1))
	if err != nil {
		writeErr(w, http.StatusBadRequest, "could not read body")
		return
	}
	if len(data) > maxFileSize {
		io.Copy(io.Discard, r.Body)
		writeErr(w, http.StatusRequestEntityTooLarge, "storage limit exceeded")
		return
	}

	s.mu.Lock()
	defer s.mu.Unlock()

	old, exists, err := s.getRow(user, name)
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	used, err := s.usedBytes(user)
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	var oldSize int64
	if exists {
		oldSize = old.Size
	}
	if used-oldSize+int64(len(data)) > maxUsedTotal {
		writeErr(w, http.StatusRequestEntityTooLarge, "storage limit exceeded")
		return
	}

	now := time.Now().UnixMilli()
	if exists && now <= old.ModifiedAt {
		now = old.ModifiedAt + 1
	}

	if err := s.writeContent(user, name, data); err != nil {
		if errors.Is(err, syscall.ENAMETOOLONG) {
			writeErr(w, http.StatusBadRequest, "file name too long")
			return
		}
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}

	_, err = s.db.Exec(`INSERT INTO files (username, name, size, modified_at, content_type)
		VALUES (?, ?, ?, ?, ?)
		ON CONFLICT (username, name) DO UPDATE SET
			size = excluded.size,
			modified_at = excluded.modified_at,
			content_type = excluded.content_type`,
		user, name, int64(len(data)), now, ct)
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}

	status := http.StatusCreated
	if exists {
		status = http.StatusOK
	}
	writeJSON(w, status, fileInfo{Name: name, Size: int64(len(data)), ModifiedAt: now})
}

func (s *server) get(w http.ResponseWriter, user, rawName string) {
	name, ok := decodeName(rawName)
	if !ok {
		writeErr(w, http.StatusBadRequest, "invalid file name")
		return
	}

	s.mu.Lock()
	defer s.mu.Unlock()

	f, exists, err := s.getRow(user, name)
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	if !exists {
		writeErr(w, http.StatusNotFound, "file not found")
		return
	}
	data, err := os.ReadFile(s.filePath(user, name))
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	w.Header().Set("Content-Type", f.ContentType)
	w.Header().Set("Content-Disposition", contentDisposition(name))
	w.Header().Set("Content-Length", strconv.Itoa(len(data)))
	w.WriteHeader(http.StatusOK)
	w.Write(data)
}

func (s *server) del(w http.ResponseWriter, user, rawName string) {
	name, ok := decodeName(rawName)
	if !ok {
		writeErr(w, http.StatusBadRequest, "invalid file name")
		return
	}

	s.mu.Lock()
	defer s.mu.Unlock()

	_, exists, err := s.getRow(user, name)
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	if !exists {
		writeErr(w, http.StatusNotFound, "file not found")
		return
	}
	if err := os.Remove(s.filePath(user, name)); err != nil && !errors.Is(err, os.ErrNotExist) {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	if _, err := s.db.Exec("DELETE FROM files WHERE username = ? AND name = ?", user, name); err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

func (s *server) rename(w http.ResponseWriter, r *http.Request, user, rawName string) {
	name, ok := decodeName(rawName)
	if !ok {
		writeErr(w, http.StatusBadRequest, "invalid file name")
		return
	}
	body, ok := readObject(r)
	if !ok {
		writeErr(w, http.StatusBadRequest, "body must be a JSON object")
		return
	}
	newName, ok := getString(body, "new_name")
	if !ok || !validName(newName) {
		writeErr(w, http.StatusBadRequest, "invalid new_name")
		return
	}

	s.mu.Lock()
	defer s.mu.Unlock()

	f, exists, err := s.getRow(user, name)
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	if !exists {
		writeErr(w, http.StatusNotFound, "file not found")
		return
	}
	_, taken, err := s.getRow(user, newName)
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	if taken {
		writeErr(w, http.StatusConflict, "a file with the new name already exists")
		return
	}

	oldPath := s.filePath(user, name)
	newPath := s.filePath(user, newName)
	if err := os.Rename(oldPath, newPath); err != nil {
		if errors.Is(err, syscall.ENAMETOOLONG) {
			writeErr(w, http.StatusBadRequest, "file name too long")
			return
		}
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	if _, err := s.db.Exec("UPDATE files SET name = ? WHERE username = ? AND name = ?", newName, user, name); err != nil {
		_ = os.Rename(newPath, oldPath)
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	writeJSON(w, http.StatusOK, fileInfo{Name: newName, Size: f.Size, ModifiedAt: f.ModifiedAt})
}

func (s *server) listFiles(user string) ([]fileInfo, int64, error) {
	rows, err := s.db.Query("SELECT name, size, modified_at FROM files WHERE username = ?", user)
	if err != nil {
		return nil, 0, err
	}
	defer rows.Close()
	files := []fileInfo{}
	var used int64
	for rows.Next() {
		var f fileInfo
		if err := rows.Scan(&f.Name, &f.Size, &f.ModifiedAt); err != nil {
			return nil, 0, err
		}
		used += f.Size
		files = append(files, f)
	}
	if err := rows.Err(); err != nil {
		return nil, 0, err
	}
	return files, used, nil
}

func (s *server) list(w http.ResponseWriter, r *http.Request, user string) {
	q := r.URL.Query()
	key := "name"
	if _, has := q["sort"]; has {
		key = q.Get("sort")
		if key != "name" && key != "size" && key != "modified_at" {
			writeErr(w, http.StatusBadRequest, "invalid sort")
			return
		}
	}
	order := "asc"
	if _, has := q["order"]; has {
		order = q.Get("order")
		if order != "asc" && order != "desc" {
			writeErr(w, http.StatusBadRequest, "invalid order")
			return
		}
	}
	desc := order == "desc"

	s.mu.Lock()
	defer s.mu.Unlock()

	files, used, err := s.listFiles(user)
	if err != nil {
		writeErr(w, http.StatusInternalServerError, "internal error")
		return
	}
	sort.Slice(files, func(i, j int) bool {
		a, b := files[i], files[j]
		var c int
		switch key {
		case "size":
			c = cmp64(a.Size, b.Size)
		case "modified_at":
			c = cmp64(a.ModifiedAt, b.ModifiedAt)
		default:
			c = strings.Compare(a.Name, b.Name)
		}
		if c == 0 {
			return a.Name < b.Name
		}
		if desc {
			return c > 0
		}
		return c < 0
	})
	writeJSON(w, http.StatusOK, map[string]any{
		"files": files,
		"used":  used,
		"limit": maxUsedTotal,
	})
}
```