```go
package main

import (
	"crypto/rand"
	"crypto/subtle"
	"database/sql"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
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
	"slices"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"
	"unicode/utf8"

	_ "modernc.org/sqlite"

	"golang.org/x/crypto/argon2"
)

const maxBody = 1 << 20

var usernameRE = regexp.MustCompile(`^[A-Za-z0-9_-]{3,30}$`)

var schema = []string{
	`CREATE TABLE IF NOT EXISTS users (
		id INTEGER PRIMARY KEY AUTOINCREMENT,
		username TEXT NOT NULL UNIQUE,
		password_hash TEXT NOT NULL
	)`,
	`CREATE TABLE IF NOT EXISTS teams (
		id INTEGER PRIMARY KEY AUTOINCREMENT,
		name TEXT NOT NULL
	)`,
	`CREATE TABLE IF NOT EXISTS members (
		team_id INTEGER NOT NULL,
		user_id INTEGER NOT NULL,
		role TEXT NOT NULL,
		PRIMARY KEY (team_id, user_id)
	)`,
	`CREATE INDEX IF NOT EXISTS members_user ON members(user_id)`,
	`CREATE TABLE IF NOT EXISTS invitations (
		code TEXT PRIMARY KEY,
		team_id INTEGER NOT NULL,
		role TEXT NOT NULL
	)`,
	`CREATE INDEX IF NOT EXISTS invitations_team ON invitations(team_id)`,
	`CREATE TABLE IF NOT EXISTS tasks (
		id INTEGER PRIMARY KEY AUTOINCREMENT,
		team_id INTEGER NOT NULL,
		title TEXT NOT NULL,
		description TEXT NOT NULL DEFAULT '',
		link TEXT,
		assignee_id INTEGER,
		done INTEGER NOT NULL DEFAULT 0,
		created_by INTEGER NOT NULL
	)`,
	`CREATE INDEX IF NOT EXISTS tasks_team ON tasks(team_id)`,
}

// dbtx is satisfied by both *sql.DB and *sql.Tx.
type dbtx interface {
	Exec(query string, args ...any) (sql.Result, error)
	Query(query string, args ...any) (*sql.Rows, error)
	QueryRow(query string, args ...any) *sql.Row
}

type server struct {
	db     *sql.DB
	mu     sync.Mutex // serializes all database access
	tokMu  sync.RWMutex
	tokens map[string]int64
	routes []route
}

type handlerFn func(w http.ResponseWriter, r *http.Request, uid int64, p []string)

type route struct {
	method  string
	pattern []string
	auth    bool
	h       handlerFn
}

func mkRoute(method, pattern string, auth bool, h handlerFn) route {
	return route{method: method, pattern: splitPath(pattern), auth: auth, h: h}
}

func splitPath(p string) []string {
	p = strings.Trim(p, "/")
	if p == "" {
		return nil
	}
	return strings.Split(p, "/")
}

func matchRoute(pattern, parts []string) ([]string, bool) {
	if len(pattern) != len(parts) {
		return nil, false
	}
	var params []string
	for i, seg := range pattern {
		if strings.HasPrefix(seg, ":") {
			params = append(params, parts[i])
		} else if seg != parts[i] {
			return nil, false
		}
	}
	return params, true
}

func (s *server) buildRoutes() []route {
	return []route{
		mkRoute("GET", "/health", false, s.handleHealth),
		mkRoute("POST", "/register", false, s.handleRegister),
		mkRoute("POST", "/login", false, s.handleLogin),
		mkRoute("GET", "/teams", true, s.handleTeamsList),
		mkRoute("POST", "/teams", true, s.handleTeamCreate),
		mkRoute("GET", "/teams/:id", true, s.handleTeamGet),
		mkRoute("PATCH", "/teams/:id", true, s.handleTeamUpdate),
		mkRoute("DELETE", "/teams/:id", true, s.handleTeamDelete),
		mkRoute("PATCH", "/teams/:id/members/:uid", true, s.handleMemberUpdate),
		mkRoute("DELETE", "/teams/:id/members/:uid", true, s.handleMemberDelete),
		mkRoute("POST", "/teams/:id/invitations", true, s.handleInviteCreate),
		mkRoute("GET", "/teams/:id/invitations", true, s.handleInviteList),
		mkRoute("DELETE", "/teams/:id/invitations/:code", true, s.handleInviteDelete),
		mkRoute("POST", "/invitations/accept", true, s.handleInviteAccept),
		mkRoute("POST", "/teams/:id/tasks", true, s.handleTaskCreate),
		mkRoute("GET", "/teams/:id/tasks", true, s.handleTaskList),
		mkRoute("GET", "/teams/:id/tasks/:tid", true, s.handleTaskGet),
		mkRoute("PATCH", "/teams/:id/tasks/:tid", true, s.handleTaskUpdate),
		mkRoute("DELETE", "/teams/:id/tasks/:tid", true, s.handleTaskDelete),
		mkRoute("GET", "/teams/:id/board", true, s.handleBoard),
	}
}

func (s *server) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	defer func() {
		if rec := recover(); rec != nil {
			log.Printf("panic: %v", rec)
			writeErr(w, http.StatusInternalServerError, "internal error")
		}
	}()

	parts := splitPath(r.URL.Path)
	var (
		chosen  *route
		params  []string
		allowed []string
		pathOK  bool
	)
	for i := range s.routes {
		rt := &s.routes[i]
		p, ok := matchRoute(rt.pattern, parts)
		if !ok {
			continue
		}
		pathOK = true
		if rt.method == r.Method {
			chosen = rt
			params = p
			break
		}
		allowed = append(allowed, rt.method)
	}
	if !pathOK {
		writeErr(w, http.StatusNotFound, "not found")
		return
	}
	if chosen == nil {
		w.Header().Set("Allow", strings.Join(allowed, ", "))
		writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
		return
	}
	var uid int64
	if chosen.auth {
		id, ok := s.authenticate(r)
		if !ok {
			writeErr(w, http.StatusUnauthorized, "unauthorized")
			return
		}
		uid = id
	}
	chosen.h(w, r, uid, params)
}

func (s *server) authenticate(r *http.Request) (int64, bool) {
	h := r.Header.Get("Authorization")
	if len(h) < 7 || !strings.EqualFold(h[:7], "Bearer ") {
		return 0, false
	}
	tok := strings.TrimSpace(h[7:])
	if tok == "" {
		return 0, false
	}
	s.tokMu.RLock()
	uid, ok := s.tokens[tok]
	s.tokMu.RUnlock()
	return uid, ok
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

func serverError(w http.ResponseWriter, err error) {
	log.Printf("internal error: %v", err)
	writeErr(w, http.StatusInternalServerError, "internal error")
}

func idParam(w http.ResponseWriter, s string) (int64, bool) {
	n, err := strconv.ParseInt(s, 10, 64)
	if err != nil || n <= 0 {
		writeErr(w, http.StatusNotFound, "not found")
		return 0, false
	}
	return n, true
}

func readObject(w http.ResponseWriter, r *http.Request) (map[string]json.RawMessage, bool) {
	body, err := io.ReadAll(http.MaxBytesReader(w, r.Body, maxBody))
	if err != nil {
		writeErr(w, http.StatusBadRequest, "invalid request body")
		return nil, false
	}
	var m map[string]json.RawMessage
	if err := json.Unmarshal(body, &m); err != nil || m == nil {
		writeErr(w, http.StatusBadRequest, "body must be a JSON object")
		return nil, false
	}
	return m, true
}

func isNull(raw json.RawMessage) bool {
	return strings.TrimSpace(string(raw)) == "null"
}

// strField returns nil (no error) when the key is absent or null.
func strField(m map[string]json.RawMessage, key string) (*string, error) {
	raw, ok := m[key]
	if !ok || isNull(raw) {
		return nil, nil
	}
	var v string
	if err := json.Unmarshal(raw, &v); err != nil {
		return nil, err
	}
	return &v, nil
}

func boolField(m map[string]json.RawMessage, key string) (*bool, error) {
	raw, ok := m[key]
	if !ok || isNull(raw) {
		return nil, nil
	}
	var v bool
	if err := json.Unmarshal(raw, &v); err != nil {
		return nil, err
	}
	return &v, nil
}

func int64Field(m map[string]json.RawMessage, key string) (*int64, error) {
	raw, ok := m[key]
	if !ok || isNull(raw) {
		return nil, nil
	}
	var v int64
	if err := json.Unmarshal(raw, &v); err != nil {
		return nil, err
	}
	return &v, nil
}

func randHex(n int) string {
	b := make([]byte, n)
	_, _ = rand.Read(b)
	return hex.EncodeToString(b)
}

func boolToInt(b bool) int {
	if b {
		return 1
	}
	return 0
}

func validTeamName(s string) bool {
	n := utf8.RuneCountInString(s)
	return n >= 1 && n <= 80
}

func validRole(r string) bool {
	return r == "owner" || r == "editor" || r == "viewer"
}

func validLink(s string) bool {
	if utf8.RuneCountInString(s) > 500 {
		return false
	}
	low := strings.ToLower(s)
	if !strings.HasPrefix(low, "http://") && !strings.HasPrefix(low, "https://") {
		return false
	}
	u, err := url.Parse(s)
	if err != nil || u.Host == "" {
		return false
	}
	return true
}

func withTx(db *sql.DB, fn func(tx *sql.Tx) error) error {
	tx, err := db.Begin()
	if err != nil {
		return err
	}
	defer tx.Rollback()
	if err := fn(tx); err != nil {
		return err
	}
	return tx.Commit()
}

func memberRole(db dbtx, teamID, uid int64) (string, bool, error) {
	var role string
	err := db.QueryRow("SELECT role FROM members WHERE team_id = ? AND user_id = ?", teamID, uid).Scan(&role)
	if err == sql.ErrNoRows {
		return "", false, nil
	}
	if err != nil {
		return "", false, err
	}
	return role, true, nil
}

// requireRole writes 404 for non-members, 403 if the role is not allowed,
// and 500 on database errors. With no roles given, any member is accepted.
func requireRole(w http.ResponseWriter, db dbtx, teamID, uid int64, roles ...string) (string, bool) {
	role, found, err := memberRole(db, teamID, uid)
	if err != nil {
		serverError(w, err)
		return "", false
	}
	if !found {
		writeErr(w, http.StatusNotFound, "team not found")
		return "", false
	}
	if len(roles) > 0 && !slices.Contains(roles, role) {
		writeErr(w, http.StatusForbidden, "forbidden")
		return "", false
	}
	return role, true
}

func countOwners(db dbtx, teamID int64) (int, error) {
	var n int
	err := db.QueryRow("SELECT COUNT(*) FROM members WHERE team_id = ? AND role = 'owner'", teamID).Scan(&n)
	return n, err
}

type member struct {
	UserID   int64  `json:"user_id"`
	Username string `json:"username"`
	Role     string `json:"role"`
}

func listMembers(db dbtx, teamID int64) ([]member, error) {
	rows, err := db.Query(`SELECT m.user_id, u.username, m.role FROM members m
		JOIN users u ON u.id = m.user_id WHERE m.team_id = ? ORDER BY m.user_id`, teamID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []member{}
	for rows.Next() {
		var mb member
		if err := rows.Scan(&mb.UserID, &mb.Username, &mb.Role); err != nil {
			return nil, err
		}
		out = append(out, mb)
	}
	return out, rows.Err()
}

type invite struct {
	Code string `json:"code"`
	Role string `json:"role"`
}

func listInvites(db dbtx, teamID int64) ([]invite, error) {
	rows, err := db.Query("SELECT code, role FROM invitations WHERE team_id = ? ORDER BY rowid", teamID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []invite{}
	for rows.Next() {
		var iv invite
		if err := rows.Scan(&iv.Code, &iv.Role); err != nil {
			return nil, err
		}
		out = append(out, iv)
	}
	return out, rows.Err()
}

// ---------- password hashing ----------

const (
	argonTime    = 2
	argonMemory  = 19 * 1024
	argonThreads = 1
	argonKeyLen  = 32
)

func hashPassword(pw string) (string, error) {
	salt := make([]byte, 16)
	if _, err := rand.Read(salt); err != nil {
		return "", err
	}
	key := argon2.IDKey([]byte(pw), salt, argonTime, argonMemory, argonThreads, argonKeyLen)
	return fmt.Sprintf("argon2id$%s$%s",
		base64.RawStdEncoding.EncodeToString(salt),
		base64.RawStdEncoding.EncodeToString(key)), nil
}

func verifyPassword(pw, enc string) bool {
	parts := strings.Split(enc, "$")
	if len(parts) != 3 || parts[0] != "argon2id" {
		return false
	}
	salt, err := base64.RawStdEncoding.DecodeString(parts[1])
	if err != nil {
		return false
	}
	want, err := base64.RawStdEncoding.DecodeString(parts[2])
	if err != nil || len(want) == 0 {
		return false
	}
	got := argon2.IDKey([]byte(pw), salt, argonTime, argonMemory, argonThreads, uint32(len(want)))
	return subtle.ConstantTimeCompare(got, want) == 1
}

// ---------- health & users ----------

func (s *server) handleHealth(w http.ResponseWriter, r *http.Request, _ int64, _ []string) {
	writeJSON(w, http.StatusOK, map[string]string{"status": "ok"})
}

func (s *server) handleRegister(w http.ResponseWriter, r *http.Request, _ int64, _ []string) {
	m, ok := readObject(w, r)
	if !ok {
		return
	}
	username, err1 := strField(m, "username")
	password, err2 := strField(m, "password")
	if err1 != nil || err2 != nil || username == nil || password == nil {
		writeErr(w, http.StatusBadRequest, "username and password are required")
		return
	}
	if !usernameRE.MatchString(*username) {
		writeErr(w, http.StatusBadRequest, "username must be 3-30 letters, digits, _ or -")
		return
	}
	pl := utf8.RuneCountInString(*password)
	if pl < 8 || pl > 100 {
		writeErr(w, http.StatusBadRequest, "password must be 8-100 characters")
		return
	}
	hash, err := hashPassword(*password)
	if err != nil {
		serverError(w, err)
		return
	}

	s.mu.Lock()
	defer s.mu.Unlock()
	var exists int
	if err := s.db.QueryRow("SELECT COUNT(*) FROM users WHERE username = ?", *username).Scan(&exists); err != nil {
		serverError(w, err)
		return
	}
	if exists > 0 {
		writeErr(w, http.StatusConflict, "username already taken")
		return
	}
	res, err := s.db.Exec("INSERT INTO users (username, password_hash) VALUES (?, ?)", *username, hash)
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
	writeJSON(w, http.StatusCreated, map[string]any{"id": id, "username": *username})
}

func (s *server) handleLogin(w http.ResponseWriter, r *http.Request, _ int64, _ []string) {
	m, ok := readObject(w, r)
	if !ok {
		return
	}
	username, err1 := strField(m, "username")
	password, err2 := strField(m, "password")
	if err1 != nil || err2 != nil || username == nil || password == nil {
		writeErr(w, http.StatusBadRequest, "username and password are required")
		return
	}
	var id int64
	var hash string
	s.mu.Lock()
	err := s.db.QueryRow("SELECT id, password_hash FROM users WHERE username = ?", *username).Scan(&id, &hash)
	s.mu.Unlock()
	if err == sql.ErrNoRows {
		writeErr(w, http.StatusUnauthorized, "invalid username or password")
		return
	}
	if err != nil {
		serverError(w, err)
		return
	}
	if !verifyPassword(*password, hash) {
		writeErr(w, http.StatusUnauthorized, "invalid username or password")
		return
	}
	token := randHex(32)
	s.tokMu.Lock()
	s.tokens[token] = id
	s.tokMu.Unlock()
	writeJSON(w, http.StatusOK, map[string]string{"token": token})
}

// ---------- teams ----------

type teamItem struct {
	ID   int64  `json:"id"`
	Name string `json:"name"`
	Role string `json:"role"`
}

type teamDetail struct {
	ID      int64    `json:"id"`
	Name    string   `json:"name"`
	Role    string   `json:"role"`
	Members []member `json:"members"`
}

func (s *server) handleTeamsList(w http.ResponseWriter, r *http.Request, uid int64, _ []string) {
	s.mu.Lock()
	defer s.mu.Unlock()
	rows, err := s.db.Query(`SELECT t.id, t.name, m.role FROM members m
		JOIN teams t ON t.id = m.team_id WHERE m.user_id = ? ORDER BY t.id`, uid)
	if err != nil {
		serverError(w, err)
		return
	}
	out := []teamItem{}
	for rows.Next() {
		var it teamItem
		if err := rows.Scan(&it.ID, &it.Name, &it.Role); err != nil {
			rows.Close()
			serverError(w, err)
			return
		}
		out = append(out, it)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		serverError(w, err)
		return
	}
	rows.Close()
	writeJSON(w, http.StatusOK, out)
}

func (s *server) handleTeamCreate(w http.ResponseWriter, r *http.Request, uid int64, _ []string) {
	m, ok := readObject(w, r)
	if !ok {
		return
	}
	name, err := strField(m, "name")
	if err != nil || name == nil || !validTeamName(*name) {
		writeErr(w, http.StatusBadRequest, "name must be 1-80 characters")
		return
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	var id int64
	err = withTx(s.db, func(tx *sql.Tx) error {
		res, err := tx.Exec("INSERT INTO teams (name) VALUES (?)", *name)
		if err != nil {
			return err
		}
		id, err = res.LastInsertId()
		if err != nil {
			return err
		}
		_, err = tx.Exec("INSERT INTO members (team_id, user_id, role) VALUES (?, ?, 'owner')", id, uid)
		return err
	})
	if err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, teamItem{ID: id, Name: *name, Role: "owner"})
}

func (s *server) handleTeamGet(w http.ResponseWriter, r *http.Request, uid int64, p []string) {
	teamID, ok := idParam(w, p[0])
	if !ok {
		return
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	role, ok := requireRole(w, s.db, teamID, uid)
	if !ok {
		return
	}
	var name string
	if err := s.db.QueryRow("SELECT name FROM teams WHERE id = ?", teamID).Scan(&name); err != nil {
		serverError(w, err)
		return
	}
	members, err := listMembers(s.db, teamID)
	if err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, teamDetail{ID: teamID, Name: name, Role: role, Members: members})
}

func (s *server) handleTeamUpdate(w http.ResponseWriter, r *http.Request, uid int64, p []string) {
	teamID, ok := idParam(w, p[0])
	if !ok {
		return
	}
	m, ok := readObject(w, r)
	if !ok {
		return
	}
	name, err := strField(m, "name")
	if err != nil || name == nil || !validTeamName(*name) {
		writeErr(w, http.StatusBadRequest, "name must be 1-80 characters")
		return
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	if _, ok := requireRole(w, s.db, teamID, uid, "owner"); !ok {
		return
	}
	if _, err := s.db.Exec("UPDATE teams SET name = ? WHERE id = ?", *name, teamID); err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, teamItem{ID: teamID, Name: *name, Role: "owner"})
}

func (s *server) handleTeamDelete(w http.ResponseWriter, r *http.Request, uid int64, p []string) {
	teamID, ok := idParam(w, p[0])
	if !ok {
		return
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	if _, ok := requireRole(w, s.db, teamID, uid, "owner"); !ok {
		return
	}
	err := withTx(s.db, func(tx *sql.Tx) error {
		for _, q := range []string{
			"DELETE FROM tasks WHERE team_id = ?",
			"DELETE FROM invitations WHERE team_id = ?",
			"DELETE FROM members WHERE team_id = ?",
			"DELETE FROM teams WHERE id = ?",
		} {
			if _, err := tx.Exec(q, teamID); err != nil {
				return err
			}
		}
		return nil
	})
	if err != nil {
		serverError(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

// ---------- members ----------

func (s *server) handleMemberUpdate(w http.ResponseWriter, r *http.Request, uid int64, p []string) {
	teamID, ok := idParam(w, p[0])
	if !ok {
		return
	}
	target, ok := idParam(w, p[1])
	if !ok {
		return
	}
	m, ok := readObject(w, r)
	if !ok {
		return
	}
	role, err := strField(m, "role")
	if err != nil || role == nil || !validRole(*role) {
		writeErr(w, http.StatusBadRequest, "role must be owner, editor or viewer")
		return
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	if _, ok := requireRole(w, s.db, teamID, uid, "owner"); !ok {
		return
	}
	cur, found, err := memberRole(s.db, teamID, target)
	if err != nil {
		serverError(w, err)
		return
	}
	if !found {
		writeErr(w, http.StatusNotFound, "member not found")
		return
	}
	if cur == "owner" && *role != "owner" {
		n, err := countOwners(s.db, teamID)
		if err != nil {
			serverError(w, err)
			return
		}
		if n <= 1 {
			writeErr(w, http.StatusConflict, "a team needs at least one owner")
			return
		}
	}
	if _, err := s.db.Exec("UPDATE members SET role = ? WHERE team_id = ? AND user_id = ?", *role, teamID, target); err != nil {
		serverError(w, err)
		return
	}
	var username string
	if err := s.db.QueryRow("SELECT username FROM users WHERE id = ?", target).Scan(&username); err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, member{UserID: target, Username: username, Role: *role})
}

func (s *server) handleMemberDelete(w http.ResponseWriter, r *http.Request, uid int64, p []string) {
	teamID, ok := idParam(w, p[0])
	if !ok {
		return
	}
	target, ok := idParam(w, p[1])
	if !ok {
		return
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	myRole, ok := requireRole(w, s.db, teamID, uid)
	if !ok {
		return
	}
	if myRole != "owner" && target != uid {
		writeErr(w, http.StatusForbidden, "forbidden")
		return
	}
	cur, found, err := memberRole(s.db, teamID, target)
	if err != nil {
		serverError(w, err)
		return
	}
	if !found {
		writeErr(w, http.StatusNotFound, "member not found")
		return
	}
	if cur == "owner" {
		n, err := countOwners(s.db, teamID)
		if err != nil {
			serverError(w, err)
			return
		}
		if n <= 1 {
			writeErr(w, http.StatusConflict, "a team needs at least one owner")
			return
		}
	}
	err = withTx(s.db, func(tx *sql.Tx) error {
		if _, err := tx.Exec("DELETE FROM members WHERE team_id = ? AND user_id = ?", teamID, target); err != nil {
			return err
		}
		_, err := tx.Exec("UPDATE tasks SET assignee_id = NULL WHERE team_id = ? AND assignee_id = ?", teamID, target)
		return err
	})
	if err != nil {
		serverError(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

// ---------- invitations ----------

func (s *server) handleInviteCreate(w http.ResponseWriter, r *http.Request, uid int64, p []string) {
	teamID, ok := idParam(w, p[0])
	if !ok {
		return
	}
	m, ok := readObject(w, r)
	if !ok {
		return
	}
	role, err := strField(m, "role")
	if err != nil || role == nil {
		writeErr(w, http.StatusBadRequest, "role is required")
		return
	}
	if *role != "editor" && *role != "viewer" {
		writeErr(w, http.StatusBadRequest, "role must be editor or viewer")
		return
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	if _, ok := requireRole(w, s.db, teamID, uid, "owner"); !ok {
		return
	}
	code := randHex(12)
	if _, err := s.db.Exec("INSERT INTO invitations (code, team_id, role) VALUES (?, ?, ?)", code, teamID, *role); err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, invite{Code: code, Role: *role})
}

func (s *server) handleInviteList(w http.ResponseWriter, r *http.Request, uid int64, p []string) {
	teamID, ok := idParam(w, p[0])
	if !ok {
		return
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	if _, ok := requireRole(w, s.db, teamID, uid, "owner"); !ok {
		return
	}
	list, err := listInvites(s.db, teamID)
	if err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, list)
}

func (s *server) handleInviteDelete(w http.ResponseWriter, r *http.Request, uid int64, p []string) {
	teamID, ok := idParam(w, p[0])
	if !ok {
		return
	}
	code := p[1]
	s.mu.Lock()
	defer s.mu.Unlock()
	if _, ok := requireRole(w, s.db, teamID, uid, "owner"); !ok {
		return
	}
	res, err := s.db.Exec("DELETE FROM invitations WHERE team_id = ? AND code = ?", teamID, code)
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
		writeErr(w, http.StatusNotFound, "invitation not found")
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

func (s *server) handleInviteAccept(w http.ResponseWriter, r *http.Request, uid int64, _ []string) {
	m, ok := readObject(w, r)
	if !ok {
		return
	}
	code, err := strField(m, "code")
	if err != nil || code == nil {
		writeErr(w, http.StatusBadRequest, "code is required")
		return
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	var teamID int64
	var role string
	err = s.db.QueryRow("SELECT team_id, role FROM invitations WHERE code = ?", *code).Scan(&teamID, &role)
	if err == sql.ErrNoRows {
		writeErr(w, http.StatusNotFound, "invitation not found")
		return
	}
	if err != nil {
		serverError(w, err)
		return
	}
	_, found, err := memberRole(s.db, teamID, uid)
	if err != nil {
		serverError(w, err)
		return
	}
	if found {
		writeErr(w, http.StatusConflict, "already a member of this team")
		return
	}
	var name string
	if err := s.db.QueryRow("SELECT name FROM teams WHERE id = ?", teamID).Scan(&name); err != nil {
		serverError(w, err)
		return
	}
	err = withTx(s.db, func(tx *sql.Tx) error {
		if _, err := tx.Exec("INSERT INTO members (team_id, user_id, role) VALUES (?, ?, ?)", teamID, uid, role); err != nil {
			return err
		}
		_, err := tx.Exec("DELETE FROM invitations WHERE code = ?", *code)
		return err
	})
	if err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, teamItem{ID: teamID, Name: name, Role: role})
}

// ---------- tasks ----------

type task struct {
	ID          int64   `json:"id"`
	TeamID      int64   `json:"team_id"`
	Title       string  `json:"title"`
	Description string  `json:"description"`
	Link        *string `json:"link"`
	AssigneeID  *int64  `json:"assignee_id"`
	Done        bool    `json:"done"`
	CreatedBy   int64   `json:"created_by"`
}

const taskCols = "id, team_id, title, description, link, assignee_id, done, created_by"

type scanner interface {
	Scan(dest ...any) error
}

func scanTask(sc scanner) (task, error) {
	var t task
	var link sql.NullString
	var assignee sql.NullInt64
	var done int64
	if err := sc.Scan(&t.ID, &t.TeamID, &t.Title, &t.Description, &link, &assignee, &done, &t.CreatedBy); err != nil {
		return task{}, err
	}
	if link.Valid {
		l := link.String
		t.Link = &l
	}
	if assignee.Valid {
		a := assignee.Int64
		t.AssigneeID = &a
	}
	t.Done = done != 0
	return t, nil
}

func loadTask(db dbtx, teamID, tid int64) (task, bool, error) {
	row := db.QueryRow("SELECT "+taskCols+" FROM tasks WHERE id = ? AND team_id = ?", tid, teamID)
	t, err := scanTask(row)
	if err == sql.ErrNoRows {
		return task{}, false, nil
	}
	if err != nil {
		return task{}, false, err
	}
	return t, true, nil
}

func listTasks(db dbtx, teamID int64) ([]task, error) {
	rows, err := db.Query("SELECT "+taskCols+" FROM tasks WHERE team_id = ? ORDER BY id", teamID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []task{}
	for rows.Next() {
		t, err := scanTask(rows)
		if err != nil {
			return nil, err
		}
		out = append(out, t)
	}
	return out, rows.Err()
}

// applyTaskFields applies the JSON fields present in m to t.
// It returns a non-empty message for validation errors (400) and a
// non-nil error for database failures (500).
func applyTaskFields(db dbtx, m map[string]json.RawMessage, t *task, creating bool) (string, error) {
	if _, has := m["title"]; has {
		v, err := strField(m, "title")
		if err != nil || v == nil {
			return "title must be a string", nil
		}
		if n := utf8.RuneCountInString(*v); n < 1 || n > 200 {
			return "title must be 1 to 200 characters", nil
		}
		t.Title = *v
	}
	if _, has := m["description"]; has {
		v, err := strField(m, "description")
		if err != nil {
			return "description must be a string", nil
		}
		if v == nil {
			if !creating {
				return "description must be a string", nil
			}
		} else {
			if utf8.RuneCountInString(*v) > 2000 {
				return "description must be at most 2000 characters", nil
			}
			t.Description = *v
		}
	}
	if _, has := m["link"]; has {
		v, err := strField(m, "link")
		if err != nil {
			return "link must be a string or null", nil
		}
		if v == nil {
			t.Link = nil
		} else {
			if !validLink(*v) {
				return "link must be an http or https address of at most 500 characters", nil
			}
			t.Link = v
		}
	}
	if _, has := m["assignee_id"]; has {
		v, err := int64Field(m, "assignee_id")
		if err != nil {
			return "assignee_id must be an integer or null", nil
		}
		if v == nil {
			t.AssigneeID = nil
		} else {
			_, found, err := memberRole(db, t.TeamID, *v)
			if err != nil {
				return "", err
			}
			if !found {
				return "assignee must be a member of the team", nil
			}
			t.AssigneeID = v
		}
	}
	if _, has := m["done"]; has {
		v, err := boolField(m, "done")
		if err != nil {
			return "done must be a boolean", nil
		}
		if v == nil {
			if !creating {
				return "done must be a boolean", nil
			}
		} else {
			t.Done = *v
		}
	}
	return "", nil
}

func taskArgs(t task) (any, any) {
	var link, assignee any
	if t.Link != nil {
		link = *t.Link
	}
	if t.AssigneeID != nil {
		assignee = *t.AssigneeID
	}
	return link, assignee
}

func (s *server) handleTaskCreate(w http.ResponseWriter, r *http.Request, uid int64, p []string) {
	teamID, ok := idParam(w, p[0])
	if !ok {
		return
	}
	m, ok := readObject(w, r)
	if !ok {
		return
	}
	if _, has := m["title"]; !has {
		writeErr(w, http.StatusBadRequest, "title is required")
		return
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	if _, ok := requireRole(w, s.db, teamID, uid, "owner", "editor"); !ok {
		return
	}
	t := task{TeamID: teamID, CreatedBy: uid}
	msg, err := applyTaskFields(s.db, m, &t, true)
	if err != nil {
		serverError(w, err)
		return
	}
	if msg != "" {
		writeErr(w, http.StatusBadRequest, msg)
		return
	}
	link, assignee := taskArgs(t)
	res, err := s.db.Exec(`INSERT INTO tasks (team_id, title, description, link, assignee_id, done, created_by)
		VALUES (?, ?, ?, ?, ?, ?, ?)`,
		teamID, t.Title, t.Description, link, assignee, boolToInt(t.Done), uid)
	if err != nil {
		serverError(w, err)
		return
	}
	id, err := res.LastInsertId()
	if err != nil {
		serverError(w, err)
		return
	}
	t.ID = id
	writeJSON(w, http.StatusCreated, t)
}

func (s *server) handleTaskList(w http.ResponseWriter, r *http.Request, uid int64, p []string) {
	teamID, ok := idParam(w, p[0])
	if !ok {
		return
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	if _, ok := requireRole(w, s.db, teamID, uid); !ok {
		return
	}
	qs := r.URL.Query()
	sortMode := "created"
	if vals, has := qs["sort"]; has {
		sortMode = vals[0]
		if sortMode != "created" && sortMode != "-created" && sortMode != "title" {
			writeErr(w, http.StatusBadRequest, "sort must be created, -created or title")
			return
		}
	}
	var doneFilter *bool
	if vals, has := qs["done"]; has {
		var v bool
		switch vals[0] {
		case "true":
			v = true
		case "false":
			v = false
		default:
			writeErr(w, http.StatusBadRequest, "done must be true or false")
			return
		}
		doneFilter = &v
	}
	query := strings.ToLower(qs.Get("q"))

	tasks, err := listTasks(s.db, teamID)
	if err != nil {
		serverError(w, err)
		return
	}
	out := []task{}
	for _, t := range tasks {
		if doneFilter != nil && t.Done != *doneFilter {
			continue
		}
		if query != "" && !strings.Contains(strings.ToLower(t.Title), query) {
			continue
		}
		out = append(out, t)
	}
	switch sortMode {
	case "title":
		sort.SliceStable(out, func(i, j int) bool { return out[i].Title < out[j].Title })
	case "-created":
		sort.SliceStable(out, func(i, j int) bool { return out[i].ID > out[j].ID })
	}
	writeJSON(w, http.StatusOK, out)
}

func (s *server) handleTaskGet(w http.ResponseWriter, r *http.Request, uid int64, p []string) {
	teamID, ok := idParam(w, p[0])
	if !ok {
		return
	}
	tid, ok := idParam(w, p[1])
	if !ok {
		return
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	if _, ok := requireRole(w, s.db, teamID, uid); !ok {
		return
	}
	t, found, err := loadTask(s.db, teamID, tid)
	if err != nil {
		serverError(w, err)
		return
	}
	if !found {
		writeErr(w, http.StatusNotFound, "task not found")
		return
	}
	writeJSON(w, http.StatusOK, t)
}

func (s *server) handleTaskUpdate(w http.ResponseWriter, r *http.Request, uid int64, p []string) {
	teamID, ok := idParam(w, p[0])
	if !ok {
		return
	}
	tid, ok := idParam(w, p[1])
	if !ok {
		return
	}
	m, ok := readObject(w, r)
	if !ok {
		return
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	if _, ok := requireRole(w, s.db, teamID, uid, "owner", "editor"); !ok {
		return
	}
	t, found, err := loadTask(s.db, teamID, tid)
	if err != nil {
		serverError(w, err)
		return
	}
	if !found {
		writeErr(w, http.StatusNotFound, "task not found")
		return
	}
	msg, err := applyTaskFields(s.db, m, &t, false)
	if err != nil {
		serverError(w, err)
		return
	}
	if msg != "" {
		writeErr(w, http.StatusBadRequest, msg)
		return
	}
	link, assignee := taskArgs(t)
	_, err = s.db.Exec(`UPDATE tasks SET title = ?, description = ?, link = ?, assignee_id = ?, done = ?
		WHERE id = ? AND team_id = ?`,
		t.Title, t.Description, link, assignee, boolToInt(t.Done), tid, teamID)
	if err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, t)
}

func (s *server) handleTaskDelete(w http.ResponseWriter, r *http.Request, uid int64, p []string) {
	teamID, ok := idParam(w, p[0])
	if !ok {
		return
	}
	tid, ok := idParam(w, p[1])
	if !ok {
		return
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	if _, ok := requireRole(w, s.db, teamID, uid, "owner", "editor"); !ok {
		return
	}
	_, found, err := loadTask(s.db, teamID, tid)
	if err != nil {
		serverError(w, err)
		return
	}
	if !found {
		writeErr(w, http.StatusNotFound, "task not found")
		return
	}
	if _, err := s.db.Exec("DELETE FROM tasks WHERE id = ? AND team_id = ?", tid, teamID); err != nil {
		serverError(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

// ---------- board ----------

type boardTask struct {
	Title       string
	Description string
	Link        string
	Assignee    string
	Done        bool
}

type boardData struct {
	Name    string
	Members []member
	Tasks   []boardTask
}

const boardSrc = `<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>{{.Name}}</title>
<style>
body { font-family: sans-serif; margin: 2em; }
li.done .title { text-decoration: line-through; color: #777; }
</style>
</head>
<body>
<h1>{{.Name}}</h1>
<h2>Members</h2>
<ul class="members">
{{range .Members}}<li>{{.Username}} ({{.Role}})</li>
{{else}}<li>No members</li>
{{end}}</ul>
<h2>Tasks</h2>
<ul class="tasks">
{{range .Tasks}}<li class="task{{if .Done}} done{{end}}">{{if .Link}}<a class="title" href="{{.Link}}" title="{{.Description}}">{{.Title}}</a>{{else}}<span class="title" title="{{.Description}}">{{.Title}}</span>{{end}} - assignee: {{if .Assignee}}{{.Assignee}}{{else}}none{{end}}, {{if .Done}}done{{else}}open{{end}}</li>
{{else}}<li>No tasks</li>
{{end}}</ul>
</body>
</html>
`

var boardTmpl = template.Must(template.New("board").Parse(boardSrc))

func (s *server) handleBoard(w http.ResponseWriter, r *http.Request, uid int64, p []string) {
	teamID, ok := idParam(w, p[0])
	if !ok {
		return
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	if _, ok := requireRole(w, s.db, teamID, uid); !ok {
		return
	}
	var name string
	if err := s.db.QueryRow("SELECT name FROM teams WHERE id = ?", teamID).Scan(&name); err != nil {
		serverError(w, err)
		return
	}
	members, err := listMembers(s.db, teamID)
	if err != nil {
		serverError(w, err)
		return
	}
	tasks, err := listTasks(s.db, teamID)
	if err != nil {
		serverError(w, err)
		return
	}
	names := make(map[int64]string, len(members))
	for _, mb := range members {
		names[mb.UserID] = mb.Username
	}
	data := boardData{Name: name, Members: members, Tasks: []boardTask{}}
	for _, t := range tasks {
		bt := boardTask{Title: t.Title, Description: t.Description, Done: t.Done}
		if t.Link != nil {
			bt.Link = *t.Link
		}
		if t.AssigneeID != nil {
			bt.Assignee = names[*t.AssigneeID]
		}
		data.Tasks = append(data.Tasks, bt)
	}
	var sb strings.Builder
	if err := boardTmpl.Execute(&sb, data); err != nil {
		serverError(w, err)
		return
	}
	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	w.WriteHeader(http.StatusOK)
	_, _ = io.WriteString(w, sb.String())
}

// ---------- setup ----------

func openDB(dir string) (*sql.DB, error) {
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return nil, err
	}
	abs, err := filepath.Abs(filepath.Join(dir, "planner.db"))
	if err != nil {
		return nil, err
	}
	dsn := "file:" + abs + "?_pragma=busy_timeout(10000)&_pragma=journal_mode(WAL)&_pragma=foreign_keys(0)"
	db, err := sql.Open("sqlite", dsn)
	if err != nil {
		return nil, err
	}
	db.SetMaxOpenConns(1)
	db.SetMaxIdleConns(1)
	for _, q := range schema {
		if _, err := db.Exec(q); err != nil {
			db.Close()
			return nil, err
		}
	}
	return db, nil
}

func main() {
	if len(os.Args) != 3 {
		fmt.Fprintln(os.Stderr, "usage: service PORT DATADIR")
		os.Exit(2)
	}
	port, dataDir := os.Args[1], os.Args[2]

	db, err := openDB(dataDir)
	if err != nil {
		log.Fatalf("open database: %v", err)
	}

	s := &server{db: db, tokens: make(map[string]int64)}
	s.routes = s.buildRoutes()

	ln, err := net.Listen("tcp", net.JoinHostPort("127.0.0.1", port))
	if err != nil {
		log.Fatalf("listen: %v", err)
	}
	srv := &http.Server{
		Handler:           s,
		ReadHeaderTimeout: 10 * time.Second,
	}
	log.Fatal(srv.Serve(ln))
}
```