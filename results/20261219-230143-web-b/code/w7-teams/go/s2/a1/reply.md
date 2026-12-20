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
	"html/template"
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
	"time"
	"unicode/utf8"

	"golang.org/x/crypto/argon2"
	_ "modernc.org/sqlite"
)

// mu serializes all database work so that check-then-act sequences are atomic.
var (
	db *sql.DB
	mu sync.Mutex
)

var roleRank = map[string]int{"viewer": 1, "editor": 2, "owner": 3}

type handlerFunc func(w http.ResponseWriter, r *http.Request, uid int64, params []string)

type route struct {
	method  string
	pattern string
	public  bool
	h       handlerFunc
}

var routes = []route{
	{"GET", "health", true, handleHealth},
	{"POST", "register", true, handleRegister},
	{"POST", "login", true, handleLogin},
	{"GET", "teams", false, handleListTeams},
	{"POST", "teams", false, handleCreateTeam},
	{"GET", "teams/#", false, handleGetTeam},
	{"PATCH", "teams/#", false, handleUpdateTeam},
	{"DELETE", "teams/#", false, handleDeleteTeam},
	{"PATCH", "teams/#/members/#", false, handleUpdateMember},
	{"DELETE", "teams/#/members/#", false, handleRemoveMember},
	{"POST", "teams/#/invitations", false, handleCreateInvitation},
	{"GET", "teams/#/invitations", false, handleListInvitations},
	{"DELETE", "teams/#/invitations/$", false, handleDeleteInvitation},
	{"POST", "invitations/accept", false, handleAcceptInvitation},
	{"POST", "teams/#/tasks", false, handleCreateTask},
	{"GET", "teams/#/tasks", false, handleListTasks},
	{"GET", "teams/#/tasks/#", false, handleGetTask},
	{"PATCH", "teams/#/tasks/#", false, handleUpdateTask},
	{"DELETE", "teams/#/tasks/#", false, handleDeleteTask},
	{"GET", "teams/#/board", false, handleBoard},
}

type teamSummary struct {
	ID   int64  `json:"id"`
	Name string `json:"name"`
	Role string `json:"role"`
}

type memberView struct {
	UserID   int64  `json:"user_id"`
	Username string `json:"username"`
	Role     string `json:"role"`
}

type teamDetail struct {
	ID      int64        `json:"id"`
	Name    string       `json:"name"`
	Role    string       `json:"role"`
	Members []memberView `json:"members"`
}

type inviteView struct {
	Code string `json:"code"`
	Role string `json:"role"`
}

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

func main() {
	if len(os.Args) != 3 {
		fmt.Fprintln(os.Stderr, "usage: service PORT DATADIR")
		os.Exit(2)
	}
	port, dataDir := os.Args[1], os.Args[2]
	if err := os.MkdirAll(dataDir, 0o755); err != nil {
		log.Fatal(err)
	}
	var err error
	db, err = sql.Open("sqlite", filepath.Join(dataDir, "planner.db"))
	if err != nil {
		log.Fatal(err)
	}
	db.SetMaxOpenConns(1)
	db.SetMaxIdleConns(1)
	db.SetConnMaxLifetime(0)
	for _, stmt := range []string{
		"PRAGMA busy_timeout=5000",
		"PRAGMA journal_mode=WAL",
		"PRAGMA synchronous=NORMAL",
	} {
		if _, err := db.Exec(stmt); err != nil {
			log.Fatal(err)
		}
	}
	if err := migrate(); err != nil {
		log.Fatal(err)
	}
	ln, err := net.Listen("tcp", net.JoinHostPort("127.0.0.1", port))
	if err != nil {
		log.Fatal(err)
	}
	srv := &http.Server{Handler: http.HandlerFunc(serve), ReadHeaderTimeout: 10 * time.Second}
	log.Fatal(srv.Serve(ln))
}

func migrate() error {
	stmts := []string{
		`CREATE TABLE IF NOT EXISTS users (
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			username TEXT NOT NULL UNIQUE,
			password_hash TEXT NOT NULL)`,
		`CREATE TABLE IF NOT EXISTS sessions (
			token TEXT PRIMARY KEY,
			user_id INTEGER NOT NULL)`,
		`CREATE TABLE IF NOT EXISTS teams (
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			name TEXT NOT NULL)`,
		`CREATE TABLE IF NOT EXISTS members (
			team_id INTEGER NOT NULL,
			user_id INTEGER NOT NULL,
			role TEXT NOT NULL,
			PRIMARY KEY (team_id, user_id))`,
		`CREATE INDEX IF NOT EXISTS members_user ON members(user_id)`,
		`CREATE TABLE IF NOT EXISTS invitations (
			code TEXT PRIMARY KEY,
			team_id INTEGER NOT NULL,
			role TEXT NOT NULL)`,
		`CREATE INDEX IF NOT EXISTS invitations_team ON invitations(team_id)`,
		`CREATE TABLE IF NOT EXISTS tasks (
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			team_id INTEGER NOT NULL,
			title TEXT NOT NULL,
			description TEXT NOT NULL,
			link TEXT,
			assignee_id INTEGER,
			done INTEGER NOT NULL,
			created_by INTEGER NOT NULL)`,
		`CREATE INDEX IF NOT EXISTS tasks_team ON tasks(team_id)`,
	}
	for _, s := range stmts {
		if _, err := db.Exec(s); err != nil {
			return err
		}
	}
	return nil
}

// ---------- generic HTTP plumbing ----------

func serve(w http.ResponseWriter, r *http.Request) {
	defer func() {
		if rec := recover(); rec != nil {
			log.Printf("internal error: %v", rec)
			writeErr(w, http.StatusInternalServerError, "internal error")
		}
	}()

	segs := splitPath(r.URL.Path)
	var matched *route
	var params []string
	pathFound := false
	for i := range routes {
		rt := &routes[i]
		p, ok := matchPattern(rt.pattern, segs)
		if !ok {
			continue
		}
		pathFound = true
		if rt.method == r.Method {
			matched = rt
			params = p
			break
		}
	}
	if matched == nil {
		if pathFound {
			writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
		} else {
			writeErr(w, http.StatusNotFound, "not found")
		}
		return
	}
	if matched.public {
		matched.h(w, r, 0, params)
		return
	}

	mu.Lock()
	defer mu.Unlock()
	uid, ok := authenticate(r)
	if !ok {
		writeErr(w, http.StatusUnauthorized, "unauthorized")
		return
	}
	matched.h(w, r, uid, params)
}

func splitPath(p string) []string {
	p = strings.Trim(p, "/")
	if p == "" {
		return nil
	}
	return strings.Split(p, "/")
}

// matchPattern: "#" matches a positive integer, "$" any non-empty segment,
// anything else must match literally.
func matchPattern(pattern string, segs []string) ([]string, bool) {
	pp := strings.Split(pattern, "/")
	if len(pp) != len(segs) {
		return nil, false
	}
	var params []string
	for i, p := range pp {
		switch p {
		case "#":
			id, err := strconv.ParseInt(segs[i], 10, 64)
			if err != nil || id <= 0 {
				return nil, false
			}
			params = append(params, segs[i])
		case "$":
			if segs[i] == "" {
				return nil, false
			}
			params = append(params, segs[i])
		default:
			if p != segs[i] {
				return nil, false
			}
		}
	}
	return params, true
}

func pid(s string) int64 {
	v, _ := strconv.ParseInt(s, 10, 64)
	return v
}

func must(err error) {
	if err != nil {
		panic(err)
	}
}

func writeJSON(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(v)
}

func writeErr(w http.ResponseWriter, status int, msg string) {
	writeJSON(w, status, map[string]string{"error": msg})
}

func noContent(w http.ResponseWriter) {
	w.WriteHeader(http.StatusNoContent)
}

func readBody(r *http.Request) (map[string]json.RawMessage, bool) {
	data, err := io.ReadAll(io.LimitReader(r.Body, 1<<20))
	if err != nil {
		return nil, false
	}
	var m map[string]json.RawMessage
	if err := json.Unmarshal(data, &m); err != nil || m == nil {
		return nil, false
	}
	return m, true
}

func isNull(raw json.RawMessage) bool {
	return string(bytes.TrimSpace(raw)) == "null"
}

func asString(raw json.RawMessage) (string, bool) {
	if isNull(raw) {
		return "", false
	}
	var s string
	if err := json.Unmarshal(raw, &s); err != nil {
		return "", false
	}
	return s, true
}

func asBool(raw json.RawMessage) (bool, bool) {
	if isNull(raw) {
		return false, false
	}
	var b bool
	if err := json.Unmarshal(raw, &b); err != nil {
		return false, false
	}
	return b, true
}

func asInt(raw json.RawMessage) (int64, bool) {
	if isNull(raw) {
		return 0, false
	}
	var v int64
	if err := json.Unmarshal(raw, &v); err != nil {
		return 0, false
	}
	return v, true
}

// reqString returns a required, non-null string field.
func reqString(m map[string]json.RawMessage, key string) (string, bool) {
	raw, ok := m[key]
	if !ok {
		return "", false
	}
	return asString(raw)
}

// optRaw returns an optional field that is present and not null.
func optRaw(m map[string]json.RawMessage, key string) (json.RawMessage, bool) {
	raw, ok := m[key]
	if !ok || isNull(raw) {
		return nil, false
	}
	return raw, true
}

func runeLen(s string) int { return utf8.RuneCountInString(s) }

func randomToken(n int) string {
	b := make([]byte, n)
	if _, err := rand.Read(b); err != nil {
		panic(err)
	}
	return hex.EncodeToString(b)
}

func nullStr(p *string) any {
	if p == nil {
		return nil
	}
	return *p
}

func nullInt(p *int64) any {
	if p == nil {
		return nil
	}
	return *p
}

func boolInt(b bool) int64 {
	if b {
		return 1
	}
	return 0
}

// ---------- passwords and sessions ----------

const (
	argonTime    = 2
	argonMemory  = 19 * 1024
	argonThreads = 1
	argonKeyLen  = 32
)

func hashPassword(pw string) string {
	salt := make([]byte, 16)
	if _, err := rand.Read(salt); err != nil {
		panic(err)
	}
	key := argon2.IDKey([]byte(pw), salt, argonTime, argonMemory, argonThreads, argonKeyLen)
	return base64.RawStdEncoding.EncodeToString(salt) + "$" + base64.RawStdEncoding.EncodeToString(key)
}

func verifyPassword(pw, stored string) bool {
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

// findUser takes the lock itself; used before hashing verification.
func findUser(username string) (int64, string, bool) {
	mu.Lock()
	defer mu.Unlock()
	var id int64
	var hash string
	err := db.QueryRow("SELECT id, password_hash FROM users WHERE username = ?", username).Scan(&id, &hash)
	if errors.Is(err, sql.ErrNoRows) {
		return 0, "", false
	}
	must(err)
	return id, hash, true
}

func createSession(token string, uid int64) {
	mu.Lock()
	defer mu.Unlock()
	_, err := db.Exec("INSERT INTO sessions (token, user_id) VALUES (?, ?)", token, uid)
	must(err)
}

// authenticate must be called with mu held.
func authenticate(r *http.Request) (int64, bool) {
	h := r.Header.Get("Authorization")
	if len(h) < 7 || !strings.EqualFold(h[:7], "Bearer ") {
		return 0, false
	}
	tok := strings.TrimSpace(h[7:])
	if tok == "" {
		return 0, false
	}
	var uid int64
	err := db.QueryRow("SELECT user_id FROM sessions WHERE token = ?", tok).Scan(&uid)
	if errors.Is(err, sql.ErrNoRows) {
		return 0, false
	}
	must(err)
	return uid, true
}

// ---------- validation helpers ----------

func validUsername(s string) bool {
	n := runeLen(s)
	if n < 3 || n > 30 {
		return false
	}
	for _, c := range s {
		ok := (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '_' || c == '-'
		if !ok {
			return false
		}
	}
	return true
}

func validTeamName(s string) bool {
	n := runeLen(s)
	return n >= 1 && n <= 80
}

func validLink(s string) bool {
	if runeLen(s) > 500 {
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

// ---------- membership helpers (mu held) ----------

func memberRole(teamID, uid int64) (string, bool) {
	var role string
	err := db.QueryRow("SELECT role FROM members WHERE team_id = ? AND user_id = ?", teamID, uid).Scan(&role)
	if errors.Is(err, sql.ErrNoRows) {
		return "", false
	}
	must(err)
	return role, true
}

// requireRole answers 404 for non-members and 403 for members lacking the role.
func requireRole(w http.ResponseWriter, teamID, uid int64, need string) (string, bool) {
	role, found := memberRole(teamID, uid)
	if !found {
		writeErr(w, http.StatusNotFound, "team not found")
		return "", false
	}
	if roleRank[role] < roleRank[need] {
		writeErr(w, http.StatusForbidden, "forbidden")
		return "", false
	}
	return role, true
}

func countOwners(teamID int64) int64 {
	var n int64
	must(db.QueryRow("SELECT COUNT(*) FROM members WHERE team_id = ? AND role = 'owner'", teamID).Scan(&n))
	return n
}

func lookupUsername(uid int64) string {
	var name string
	must(db.QueryRow("SELECT username FROM users WHERE id = ?", uid).Scan(&name))
	return name
}

func queryMembers(teamID int64) []memberView {
	rows, err := db.Query(`SELECT m.user_id, u.username, m.role
		FROM members m JOIN users u ON u.id = m.user_id
		WHERE m.team_id = ? ORDER BY m.user_id`, teamID)
	must(err)
	defer rows.Close()
	out := []memberView{}
	for rows.Next() {
		var mv memberView
		must(rows.Scan(&mv.UserID, &mv.Username, &mv.Role))
		out = append(out, mv)
	}
	must(rows.Err())
	return out
}

// ---------- public handlers ----------

func handleHealth(w http.ResponseWriter, r *http.Request, _ int64, _ []string) {
	writeJSON(w, http.StatusOK, map[string]string{"status": "ok"})
}

func handleRegister(w http.ResponseWriter, r *http.Request, _ int64, _ []string) {
	m, ok := readBody(r)
	if !ok {
		writeErr(w, 400, "invalid JSON object")
		return
	}
	username, ok1 := reqString(m, "username")
	password, ok2 := reqString(m, "password")
	if !ok1 || !ok2 {
		writeErr(w, 400, "username and password are required")
		return
	}
	if !validUsername(username) {
		writeErr(w, 400, "invalid username")
		return
	}
	if n := runeLen(password); n < 8 || n > 100 {
		writeErr(w, 400, "password must be 8-100 characters")
		return
	}
	hash := hashPassword(password)

	mu.Lock()
	defer mu.Unlock()
	var cnt int
	must(db.QueryRow("SELECT COUNT(*) FROM users WHERE username = ?", username).Scan(&cnt))
	if cnt > 0 {
		writeErr(w, 409, "username already taken")
		return
	}
	res, err := db.Exec("INSERT INTO users (username, password_hash) VALUES (?, ?)", username, hash)
	must(err)
	id, err := res.LastInsertId()
	must(err)
	writeJSON(w, 201, map[string]any{"id": id, "username": username})
}

func handleLogin(w http.ResponseWriter, r *http.Request, _ int64, _ []string) {
	m, ok := readBody(r)
	if !ok {
		writeErr(w, 400, "invalid JSON object")
		return
	}
	username, ok1 := reqString(m, "username")
	password, ok2 := reqString(m, "password")
	if !ok1 || !ok2 {
		writeErr(w, 400, "username and password are required")
		return
	}
	uid, hash, found := findUser(username)
	if !found || !verifyPassword(password, hash) {
		writeErr(w, 401, "wrong username or password")
		return
	}
	token := randomToken(32)
	createSession(token, uid)
	writeJSON(w, 200, map[string]string{"token": token})
}

// ---------- teams ----------

func handleListTeams(w http.ResponseWriter, r *http.Request, uid int64, _ []string) {
	rows, err := db.Query(`SELECT t.id, t.name, m.role
		FROM members m JOIN teams t ON t.id = m.team_id
		WHERE m.user_id = ? ORDER BY t.id`, uid)
	must(err)
	defer rows.Close()
	out := []teamSummary{}
	for rows.Next() {
		var t teamSummary
		must(rows.Scan(&t.ID, &t.Name, &t.Role))
		out = append(out, t)
	}
	must(rows.Err())
	writeJSON(w, 201-1, out)
}

func handleCreateTeam(w http.ResponseWriter, r *http.Request, uid int64, _ []string) {
	m, ok := readBody(r)
	if !ok {
		writeErr(w, 400, "invalid JSON object")
		return
	}
	name, ok := reqString(m, "name")
	if !ok || !validTeamName(name) {
		writeErr(w, 400, "name must be 1-80 characters")
		return
	}
	res, err := db.Exec("INSERT INTO teams (name) VALUES (?)", name)
	must(err)
	id, err := res.LastInsertId()
	must(err)
	_, err = db.Exec("INSERT INTO members (team_id, user_id, role) VALUES (?, ?, 'owner')", id, uid)
	must(err)
	writeJSON(w, 201, teamSummary{ID: id, Name: name, Role: "owner"})
}

func handleGetTeam(w http.ResponseWriter, r *http.Request, uid int64, params []string) {
	teamID := pid(params[0])
	role, ok := requireRole(w, teamID, uid, "viewer")
	if !ok {
		return
	}
	var name string
	must(db.QueryRow("SELECT name FROM teams WHERE id = ?", teamID).Scan(&name))
	writeJSON(w, 200, teamDetail{
		ID:      teamID,
		Name:    name,
		Role:    role,
		Members: queryMembers(teamID),
	})
}

func handleUpdateTeam(w http.ResponseWriter, r *http.Request, uid int64, params []string) {
	teamID := pid(params[0])
	if _, ok := requireRole(w, teamID, uid, "owner"); !ok {
		return
	}
	m, ok := readBody(r)
	if !ok {
		writeErr(w, 400, "invalid JSON object")
		return
	}
	name, ok := reqString(m, "name")
	if !ok || !validTeamName(name) {
		writeErr(w, 400, "name must be 1-80 characters")
		return
	}
	_, err := db.Exec("UPDATE teams SET name = ? WHERE id = ?", name, teamID)
	must(err)
	writeJSON(w, 200, teamSummary{ID: teamID, Name: name, Role: "owner"})
}

func handleDeleteTeam(w http.ResponseWriter, r *http.Request, uid int64, params []string) {
	teamID := pid(params[0])
	if _, ok := requireRole(w, teamID, uid, "owner"); !ok {
		return
	}
	_, err := db.Exec("DELETE FROM tasks WHERE team_id = ?", teamID)
	must(err)
	_, err = db.Exec("DELETE FROM invitations WHERE team_id = ?", teamID)
	must(err)
	_, err = db.Exec("DELETE FROM members WHERE team_id = ?", teamID)
	must(err)
	_, err = db.Exec("DELETE FROM teams WHERE id = ?", teamID)
	must(err)
	noContent(w)
}

func handleUpdateMember(w http.ResponseWriter, r *http.Request, uid int64, params []string) {
	teamID := pid(params[0])
	targetID := pid(params[1])
	if _, ok := requireRole(w, teamID, uid, "owner"); !ok {
		return
	}
	m, ok := readBody(r)
	if !ok {
		writeErr(w, 400, "invalid JSON object")
		return
	}
	newRole, ok := reqString(m, "role")
	if !ok {
		writeErr(w, 400, "role is required")
		return
	}
	if _, valid := roleRank[newRole]; !valid {
		writeErr(w, 400, "invalid role")
		return
	}
	curRole, found := memberRole(teamID, targetID)
	if !found {
		writeErr(w, 404, "member not found")
		return
	}
	if curRole == "owner" && newRole != "owner" && countOwners(teamID) <= 1 {
		writeErr(w, 409, "team must keep at least one owner")
		return
	}
	_, err := db.Exec("UPDATE members SET role = ? WHERE team_id = ? AND user_id = ?", newRole, teamID, targetID)
	must(err)
	writeJSON(w, 200, memberView{UserID: targetID, Username: lookupUsername(targetID), Role: newRole})
}

func handleRemoveMember(w http.ResponseWriter, r *http.Request, uid int64, params []string) {
	teamID := pid(params[0])
	targetID := pid(params[1])
	myRole, ok := requireRole(w, teamID, uid, "viewer")
	if !ok {
		return
	}
	if myRole != "owner" && uid != targetID {
		writeErr(w, 403, "forbidden")
		return
	}
	curRole, found := memberRole(teamID, targetID)
	if !found {
		writeErr(w, 404, "member not found")
		return
	}
	if curRole == "owner" && countOwners(teamID) <= 1 {
		writeErr(w, 409, "team must keep at least one owner")
		return
	}
	_, err := db.Exec("DELETE FROM members WHERE team_id = ? AND user_id = ?", teamID, targetID)
	must(err)
	_, err = db.Exec("UPDATE tasks SET assignee_id = NULL WHERE team_id = ? AND assignee_id = ?", teamID, targetID)
	must(err)
	noContent(w)
}

// ---------- invitations ----------

func handleCreateInvitation(w http.ResponseWriter, r *http.Request, uid int64, params []string) {
	teamID := pid(params[0])
	if _, ok := requireRole(w, teamID, uid, "owner"); !ok {
		return
	}
	m, ok := readBody(r)
	if !ok {
		writeErr(w, 400, "invalid JSON object")
		return
	}
	role, ok := reqString(m, "role")
	if !ok || (role != "editor" && role != "viewer") {
		writeErr(w, 400, "role must be editor or viewer")
		return
	}
	code := randomToken(12)
	_, err := db.Exec("INSERT INTO invitations (code, team_id, role) VALUES (?, ?, ?)", code, teamID, role)
	must(err)
	writeJSON(w, 201, inviteView{Code: code, Role: role})
}

func handleListInvitations(w http.ResponseWriter, r *http.Request, uid int64, params []string) {
	teamID := pid(params[0])
	if _, ok := requireRole(w, teamID, uid, "owner"); !ok {
		return
	}
	rows, err := db.Query("SELECT code, role FROM invitations WHERE team_id = ? ORDER BY rowid", teamID)
	must(err)
	defer rows.Close()
	out := []inviteView{}
	for rows.Next() {
		var iv inviteView
		must(rows.Scan(&iv.Code, &iv.Role))
		out = append(out, iv)
	}
	must(rows.Err())
	writeJSON(w, 200, out)
}

func handleDeleteInvitation(w http.ResponseWriter, r *http.Request, uid int64, params []string) {
	teamID := pid(params[0])
	code := params[1]
	if _, ok := requireRole(w, teamID, uid, "owner"); !ok {
		return
	}
	res, err := db.Exec("DELETE FROM invitations WHERE team_id = ? AND code = ?", teamID, code)
	must(err)
	n, err := res.RowsAffected()
	must(err)
	if n == 0 {
		writeErr(w, 404, "invitation not found")
		return
	}
	noContent(w)
}

func handleAcceptInvitation(w http.ResponseWriter, r *http.Request, uid int64, _ []string) {
	m, ok := readBody(r)
	if !ok {
		writeErr(w, 400, "invalid JSON object")
		return
	}
	code, ok := reqString(m, "code")
	if !ok || code == "" {
		writeErr(w, 400, "code is required")
		return
	}
	var teamID int64
	var role string
	err := db.QueryRow("SELECT team_id, role FROM invitations WHERE code = ?", code).Scan(&teamID, &role)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, 404, "invitation not found")
		return
	}
	must(err)
	if _, found := memberRole(teamID, uid); found {
		writeErr(w, 409, "already a member of this team")
		return
	}
	_, err = db.Exec("INSERT INTO members (team_id, user_id, role) VALUES (?, ?, ?)", teamID, uid, role)
	must(err)
	_, err = db.Exec("DELETE FROM invitations WHERE code = ?", code)
	must(err)
	var name string
	must(db.QueryRow("SELECT name FROM teams WHERE id = ?", teamID).Scan(&name))
	writeJSON(w, 200, teamSummary{ID: teamID, Name: name, Role: role})
}

// ---------- tasks ----------

type taskScanner interface {
	Scan(dest ...any) error
}

func scanTask(s taskScanner) (task, error) {
	var t task
	var link sql.NullString
	var asg sql.NullInt64
	var done int64
	if err := s.Scan(&t.ID, &t.TeamID, &t.Title, &t.Description, &link, &asg, &done, &t.CreatedBy); err != nil {
		return t, err
	}
	if link.Valid {
		l := link.String
		t.Link = &l
	}
	if asg.Valid {
		a := asg.Int64
		t.AssigneeID = &a
	}
	t.Done = done != 0
	return t, nil
}

func queryTasks(q string, args ...any) []task {
	rows, err := db.Query(q, args...)
	must(err)
	defer rows.Close()
	out := []task{}
	for rows.Next() {
		t, err := scanTask(rows)
		must(err)
		out = append(out, t)
	}
	must(rows.Err())
	return out
}

func loadTask(teamID, taskID int64) (task, bool) {
	rows := queryTasks("SELECT "+taskCols+" FROM tasks WHERE id = ? AND team_id = ?", taskID, teamID)
	if len(rows) == 0 {
		return task{}, false
	}
	return rows[0], true
}

func handleCreateTask(w http.ResponseWriter, r *http.Request, uid int64, params []string) {
	teamID := pid(params[0])
	if _, ok := requireRole(w, teamID, uid, "editor"); !ok {
		return
	}
	m, ok := readBody(r)
	if !ok {
		writeErr(w, 400, "invalid JSON object")
		return
	}
	title, ok := reqString(m, "title")
	if !ok || runeLen(title) < 1 || runeLen(title) > 200 {
		writeErr(w, 400, "title must be 1-200 characters")
		return
	}
	description := ""
	if raw, present := optRaw(m, "description"); present {
		s, ok := asString(raw)
		if !ok || runeLen(s) > 2000 {
			writeErr(w, 400, "description must be a string of up to 2000 characters")
			return
		}
		description = s
	}
	var link *string
	if raw, present := optRaw(m, "link"); present {
		s, ok := asString(raw)
		if !ok || !validLink(s) {
			writeErr(w, 400, "link must be an http or https address of up to 500 characters")
			return
		}
		link = &s
	}
	var assignee *int64
	if raw, present := optRaw(m, "assignee_id"); present {
		id, ok := asInt(raw)
		if !ok {
			writeErr(w, 400, "assignee_id must be an integer")
			return
		}
		if _, isMember := memberRole(teamID, id); !isMember {
			writeErr(w, 400, "assignee must be a member of the team")
			return
		}
		assignee = &id
	}
	done := false
	if raw, present := optRaw(m, "done"); present {
		b, ok := asBool(raw)
		if !ok {
			writeErr(w, 400, "done must be a boolean")
			return
		}
		done = b
	}
	res, err := db.Exec(`INSERT INTO tasks (team_id, title, description, link, assignee_id, done, created_by)
		VALUES (?, ?, ?, ?, ?, ?, ?)`,
		teamID, title, description, nullStr(link), nullInt(assignee), boolInt(done), uid)
	must(err)
	id, err := res.LastInsertId()
	must(err)
	writeJSON(w, 201, task{
		ID:          id,
		TeamID:      teamID,
		Title:       title,
		Description: description,
		Link:        link,
		AssigneeID:  assignee,
		Done:        done,
		CreatedBy:   uid,
	})
}

func handleListTasks(w http.ResponseWriter, r *http.Request, uid int64, params []string) {
	teamID := pid(params[0])
	if _, ok := requireRole(w, teamID, uid, "viewer"); !ok {
		return
	}
	q := r.URL.Query()
	sortKey := "created"
	if q.Has("sort") {
		switch v := q.Get("sort"); v {
		case "created", "-created", "title":
			sortKey = v
		default:
			writeErr(w, 400, "sort must be created, -created or title")
			return
		}
	}
	var doneFilter *bool
	if q.Has("done") {
		switch v := q.Get("done"); v {
		case "true":
			b := true
			doneFilter = &b
		case "false":
			b := false
			doneFilter = &b
		default:
			writeErr(w, 400, "done must be true or false")
			return
		}
	}
	search := strings.ToLower(q.Get("q"))

	all := queryTasks("SELECT "+taskCols+" FROM tasks WHERE team_id = ? ORDER BY id", teamID)
	out := []task{}
	for _, t := range all {
		if doneFilter != nil && t.Done != *doneFilter {
			continue
		}
		if search != "" && !strings.Contains(strings.ToLower(t.Title), search) {
			continue
		}
		out = append(out, t)
	}
	switch sortKey {
	case "title":
		sort.SliceStable(out, func(i, j int) bool { return out[i].Title < out[j].Title })
	case "-created":
		for i, j := 0, len(out)-1; i < j; i, j = i+1, j-1 {
			out[i], out[j] = out[j], out[i]
		}
	}
	writeJSON(w, 200, out)
}

func handleGetTask(w http.ResponseWriter, r *http.Request, uid int64, params []string) {
	teamID := pid(params[0])
	taskID := pid(params[1])
	if _, ok := requireRole(w, teamID, uid, "viewer"); !ok {
		return
	}
	t, found := loadTask(teamID, taskID)
	if !found {
		writeErr(w, 404, "task not found")
		return
	}
	writeJSON(w, 200, t)
}

func handleUpdateTask(w http.ResponseWriter, r *http.Request, uid int64, params []string) {
	teamID := pid(params[0])
	taskID := pid(params[1])
	if _, ok := requireRole(w, teamID, uid, "editor"); !ok {
		return
	}
	t, found := loadTask(teamID, taskID)
	if !found {
		writeErr(w, 404, "task not found")
		return
	}
	m, ok := readBody(r)
	if !ok {
		writeErr(w, 400, "invalid JSON object")
		return
	}
	if raw, present := m["title"]; present {
		s, ok := asString(raw)
		if !ok || runeLen(s) < 1 || runeLen(s) > 200 {
			writeErr(w, 400, "title must be 1-200 characters")
			return
		}
		t.Title = s
	}
	if raw, present := m["description"]; present {
		s, ok := asString(raw)
		if !ok || runeLen(s) > 2000 {
			writeErr(w, 400, "description must be a string of up to 2000 characters")
			return
		}
		t.Description = s
	}
	if raw, present := m["link"]; present {
		if isNull(raw) {
			t.Link = nil
		} else {
			s, ok := asString(raw)
			if !ok || !validLink(s) {
				writeErr(w, 400, "link must be an http or https address of up to 500 characters")
				return
			}
			t.Link = &s
		}
	}
	if raw, present := m["assignee_id"]; present {
		if isNull(raw) {
			t.AssigneeID = nil
		} else {
			id, ok := asInt(raw)
			if !ok {
				writeErr(w, 400, "assignee_id must be an integer")
				return
			}
			if _, isMember := memberRole(teamID, id); !isMember {
				writeErr(w, 400, "assignee must be a member of the team")
				return
			}
			t.AssigneeID = &id
		}
	}
	if raw, present := m["done"]; present {
		b, ok := asBool(raw)
		if !ok {
			writeErr(w, 400, "done must be a boolean")
			return
		}
		t.Done = b
	}
	_, err := db.Exec(`UPDATE tasks SET title = ?, description = ?, link = ?, assignee_id = ?, done = ?
		WHERE id = ? AND team_id = ?`,
		t.Title, t.Description, nullStr(t.Link), nullInt(t.AssigneeID), boolInt(t.Done), taskID, teamID)
	must(err)
	writeJSON(w, 200, t)
}

func handleDeleteTask(w http.ResponseWriter, r *http.Request, uid int64, params []string) {
	teamID := pid(params[0])
	taskID := pid(params[1])
	if _, ok := requireRole(w, teamID, uid, "editor"); !ok {
		return
	}
	res, err := db.Exec("DELETE FROM tasks WHERE id = ? AND team_id = ?", taskID, teamID)
	must(err)
	n, err := res.RowsAffected()
	must(err)
	if n == 0 {
		writeErr(w, 404, "task not found")
		return
	}
	noContent(w)
}

// ---------- board ----------

type boardTask struct {
	ID          int64
	Title       string
	Description string
	Link        string
	HasLink     bool
	Assignee    string
	Done        bool
}

type boardData struct {
	TeamName string
	Members  []memberView
	Tasks    []boardTask
}

var boardTmpl = template.Must(template.New("board").Parse(`<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>{{.TeamName}}</title>
</head>
<body>
<h1 id="team-name">{{.TeamName}}</h1>
<h2>Members</h2>
<ul id="members">
{{range .Members}}<li>{{.Username}} ({{.Role}})</li>
{{else}}<li>No members</li>
{{end}}</ul>
<h2>Tasks</h2>
<table id="tasks">
<thead><tr><th>ID</th><th>Title</th><th>Assignee</th><th>Done</th></tr></thead>
<tbody>
{{range .Tasks}}<tr>
<td>{{.ID}}</td>
<td>{{if .HasLink}}<a href="{{.Link}}" title="{{.Description}}">{{.Title}}</a>{{else}}<span title="{{.Description}}">{{.Title}}</span>{{end}}</td>
<td>{{.Assignee}}</td>
<td>{{if .Done}}yes{{else}}no{{end}}</td>
</tr>
{{else}}<tr><td colspan="4">No tasks</td></tr>
{{end}}</tbody>
</table>
</body>
</html>
`))

func handleBoard(w http.ResponseWriter, r *http.Request, uid int64, params []string) {
	teamID := pid(params[0])
	if _, ok := requireRole(w, teamID, uid, "viewer"); !ok {
		return
	}
	var name string
	must(db.QueryRow("SELECT name FROM teams WHERE id = ?", teamID).Scan(&name))
	members := queryMembers(teamID)
	names := make(map[int64]string, len(members))
	for _, mv := range members {
		names[mv.UserID] = mv.Username
	}
	tasks := queryTasks("SELECT "+taskCols+" FROM tasks WHERE team_id = ? ORDER BY id", teamID)
	bts := []boardTask{}
	for _, t := range tasks {
		bt := boardTask{ID: t.ID, Title: t.Title, Description: t.Description, Done: t.Done, Assignee: "-"}
		if t.Link != nil {
			bt.Link = *t.Link
			bt.HasLink = true
		}
		if t.AssigneeID != nil {
			if n, ok := names[*t.AssigneeID]; ok && n != "" {
				bt.Assignee = n
			}
		}
		bts = append(bts, bt)
	}
	var buf bytes.Buffer
	if err := boardTmpl.Execute(&buf, boardData{TeamName: name, Members: members, Tasks: bts}); err != nil {
		panic(err)
	}
	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	w.WriteHeader(http.StatusOK)
	_, _ = w.Write(buf.Bytes())
}
```