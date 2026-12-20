```go
package main

import (
	"bytes"
	"crypto/rand"
	"crypto/subtle"
	"database/sql"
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
	argonTime    = 2
	argonMemory  = 19 * 1024
	argonThreads = 1
	argonKeyLen  = 32
	maxBodyBytes = 1 << 20
)

var usernameRe = regexp.MustCompile(`^[A-Za-z0-9_-]{3,30}$`)

// ---------- errors and responses ----------

type httpErr struct {
	code int
	msg  string
}

func (e *httpErr) Error() string { return e.msg }

func badReq(msg string) error       { return &httpErr{http.StatusBadRequest, msg} }
func unauthorized(msg string) error { return &httpErr{http.StatusUnauthorized, msg} }
func forbidden(msg string) error    { return &httpErr{http.StatusForbidden, msg} }
func notFound(msg string) error     { return &httpErr{http.StatusNotFound, msg} }
func conflict(msg string) error     { return &httpErr{http.StatusConflict, msg} }

func errBody(msg string) map[string]string { return map[string]string{"error": msg} }

func writeJSON(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(v)
}

func writeErr(w http.ResponseWriter, err error) {
	var he *httpErr
	if errors.As(err, &he) {
		writeJSON(w, he.code, errBody(he.msg))
		return
	}
	log.Printf("internal error: %v", err)
	writeJSON(w, http.StatusInternalServerError, errBody("internal error"))
}

// ---------- request helpers ----------

func readBody(r *http.Request) (map[string]json.RawMessage, error) {
	data, err := io.ReadAll(io.LimitReader(r.Body, maxBodyBytes+1))
	if err != nil {
		return nil, badReq("cannot read body")
	}
	if len(data) > maxBodyBytes {
		return nil, badReq("body too large")
	}
	var m map[string]json.RawMessage
	if err := json.Unmarshal(data, &m); err != nil {
		return nil, badReq("invalid JSON object")
	}
	if m == nil {
		m = map[string]json.RawMessage{}
	}
	return m, nil
}

func isNull(raw json.RawMessage) bool {
	return string(bytes.TrimSpace(raw)) == "null"
}

func reqString(m map[string]json.RawMessage, key string) (string, error) {
	raw, ok := m[key]
	if !ok || isNull(raw) {
		return "", badReq(key + " is required")
	}
	var s string
	if err := json.Unmarshal(raw, &s); err != nil {
		return "", badReq(key + " must be a string")
	}
	return s, nil
}

func parseID(s string) (int64, error) {
	v, err := strconv.ParseInt(s, 10, 64)
	if err != nil || v <= 0 {
		return 0, notFound("not found")
	}
	return v, nil
}

func runeLen(s string) int { return utf8.RuneCountInString(s) }

func randHex(n int) string {
	b := make([]byte, n)
	_, _ = rand.Read(b)
	return hex.EncodeToString(b)
}

func isUniqueErr(err error) bool {
	return strings.Contains(err.Error(), "UNIQUE constraint failed")
}

// ---------- passwords ----------

func hashPassword(pw string) string {
	salt := make([]byte, 16)
	_, _ = rand.Read(salt)
	key := argon2.IDKey([]byte(pw), salt, argonTime, argonMemory, argonThreads, argonKeyLen)
	return hex.EncodeToString(salt) + "$" + hex.EncodeToString(key)
}

func checkPassword(pw, enc string) bool {
	parts := strings.Split(enc, "$")
	if len(parts) != 2 {
		return false
	}
	salt, err1 := hex.DecodeString(parts[0])
	want, err2 := hex.DecodeString(parts[1])
	if err1 != nil || err2 != nil || len(want) == 0 {
		return false
	}
	got := argon2.IDKey([]byte(pw), salt, argonTime, argonMemory, argonThreads, uint32(len(want)))
	return subtle.ConstantTimeCompare(got, want) == 1
}

// ---------- database access ----------

// dbc is implemented by both *sql.DB and *sql.Tx.
type dbc interface {
	Exec(query string, args ...any) (sql.Result, error)
	Query(query string, args ...any) (*sql.Rows, error)
	QueryRow(query string, args ...any) *sql.Row
}

func roleRank(role string) int {
	switch role {
	case "viewer":
		return 1
	case "editor":
		return 2
	case "owner":
		return 3
	}
	return 0
}

func validRole(role string) bool {
	return role == "viewer" || role == "editor" || role == "owner"
}

func memberRole(q dbc, teamID, uid int64) (string, bool, error) {
	var role string
	err := q.QueryRow("SELECT role FROM members WHERE team_id = ? AND user_id = ?", teamID, uid).Scan(&role)
	if errors.Is(err, sql.ErrNoRows) {
		return "", false, nil
	}
	if err != nil {
		return "", false, err
	}
	return role, true, nil
}

// requireRole returns 404 for non-members and 403 for members with too low a role.
func requireRole(q dbc, teamID, uid int64, min string) (string, error) {
	role, ok, err := memberRole(q, teamID, uid)
	if err != nil {
		return "", err
	}
	if !ok {
		return "", notFound("team not found")
	}
	if roleRank(role) < roleRank(min) {
		return "", forbidden("insufficient role")
	}
	return role, nil
}

func countOwners(q dbc, teamID int64) (int, error) {
	var n int
	err := q.QueryRow("SELECT COUNT(*) FROM members WHERE team_id = ? AND role = 'owner'", teamID).Scan(&n)
	return n, err
}

func teamName(q dbc, teamID int64) (string, error) {
	var name string
	err := q.QueryRow("SELECT name FROM teams WHERE id = ?", teamID).Scan(&name)
	if errors.Is(err, sql.ErrNoRows) {
		return "", notFound("team not found")
	}
	return name, err
}

type memberView struct {
	UserID   int64  `json:"user_id"`
	Username string `json:"username"`
	Role     string `json:"role"`
}

func loadMembers(q dbc, teamID int64) ([]memberView, error) {
	rows, err := q.Query(`SELECT m.user_id, u.username, m.role FROM members m
		JOIN users u ON u.id = m.user_id WHERE m.team_id = ? ORDER BY m.user_id`, teamID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []memberView{}
	for rows.Next() {
		var v memberView
		if err := rows.Scan(&v.UserID, &v.Username, &v.Role); err != nil {
			return nil, err
		}
		out = append(out, v)
	}
	return out, rows.Err()
}

type inviteView struct {
	Code string `json:"code"`
	Role string `json:"role"`
}

func loadInvites(q dbc, teamID int64) ([]inviteView, error) {
	rows, err := q.Query("SELECT code, role FROM invitations WHERE team_id = ? ORDER BY id", teamID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []inviteView{}
	for rows.Next() {
		var v inviteView
		if err := rows.Scan(&v.Code, &v.Role); err != nil {
			return nil, err
		}
		out = append(out, v)
	}
	return out, rows.Err()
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

const taskCols = `id, team_id, title, description, link, assignee_id, done, created_by`

type rowScanner interface {
	Scan(dest ...any) error
}

func scanTask(s rowScanner) (task, error) {
	var t task
	var link sql.NullString
	var assignee sql.NullInt64
	var done int64
	err := s.Scan(&t.ID, &t.TeamID, &t.Title, &t.Description, &link, &assignee, &done, &t.CreatedBy)
	if err != nil {
		return task{}, err
	}
	if link.Valid {
		v := link.String
		t.Link = &v
	}
	if assignee.Valid {
		v := assignee.Int64
		t.AssigneeID = &v
	}
	t.Done = done != 0
	return t, nil
}

func loadTasks(q dbc, teamID int64) ([]task, error) {
	rows, err := q.Query("SELECT "+taskCols+" FROM tasks WHERE team_id = ? ORDER BY id", teamID)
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

func loadTask(q dbc, teamID, taskID int64) (task, error) {
	t, err := scanTask(q.QueryRow("SELECT "+taskCols+" FROM tasks WHERE id = ? AND team_id = ?", taskID, teamID))
	if errors.Is(err, sql.ErrNoRows) {
		return task{}, notFound("task not found")
	}
	return t, err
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

func insertTask(q dbc, t task) (int64, error) {
	res, err := q.Exec(`INSERT INTO tasks (team_id, title, description, link, assignee_id, done, created_by)
		VALUES (?, ?, ?, ?, ?, ?, ?)`,
		t.TeamID, t.Title, t.Description, nullStr(t.Link), nullInt(t.AssigneeID), boolInt(t.Done), t.CreatedBy)
	if err != nil {
		return 0, err
	}
	return res.LastInsertId()
}

func updateTask(q dbc, t task) error {
	_, err := q.Exec(`UPDATE tasks SET title = ?, description = ?, link = ?, assignee_id = ?, done = ?
		WHERE id = ? AND team_id = ?`,
		t.Title, t.Description, nullStr(t.Link), nullInt(t.AssigneeID), boolInt(t.Done), t.ID, t.TeamID)
	return err
}

func validLink(s string) bool {
	if runeLen(s) > 500 || strings.ContainsAny(s, " \t\r\n") {
		return false
	}
	ls := strings.ToLower(s)
	if !strings.HasPrefix(ls, "http://") && !strings.HasPrefix(ls, "https://") {
		return false
	}
	u, err := url.Parse(s)
	return err == nil && u.Host != ""
}

// applyTaskFields validates the given body fields and applies them to t.
// For create, title is required. Null optional fields reset to their defaults.
func applyTaskFields(q dbc, teamID int64, m map[string]json.RawMessage, t *task, create bool) error {
	if create {
		if raw, ok := m["title"]; !ok || isNull(raw) {
			return badReq("title is required")
		}
	}
	if raw, ok := m["title"]; ok {
		var s string
		if isNull(raw) || json.Unmarshal(raw, &s) != nil {
			return badReq("title must be a string")
		}
		if strings.TrimSpace(s) == "" || runeLen(s) > 200 {
			return badReq("title must be 1-200 characters")
		}
		t.Title = s
	}
	if raw, ok := m["description"]; ok {
		if isNull(raw) {
			t.Description = ""
		} else {
			var s string
			if err := json.Unmarshal(raw, &s); err != nil {
				return badReq("description must be a string")
			}
			if runeLen(s) > 2000 {
				return badReq("description must be at most 2000 characters")
			}
			t.Description = s
		}
	}
	if raw, ok := m["link"]; ok {
		if isNull(raw) {
			t.Link = nil
		} else {
			var s string
			if err := json.Unmarshal(raw, &s); err != nil || !validLink(s) {
				return badReq("link must be an http or https address of at most 500 characters")
			}
			t.Link = &s
		}
	}
	if raw, ok := m["assignee_id"]; ok {
		if isNull(raw) {
			t.AssigneeID = nil
		} else {
			var id int64
			if err := json.Unmarshal(raw, &id); err != nil {
				return badReq("assignee_id must be an integer")
			}
			_, isMember, err := memberRole(q, teamID, id)
			if err != nil {
				return err
			}
			if !isMember {
				return badReq("assignee is not a member of the team")
			}
			t.AssigneeID = &id
		}
	}
	if raw, ok := m["done"]; ok {
		if isNull(raw) {
			t.Done = false
		} else {
			var b bool
			if err := json.Unmarshal(raw, &b); err != nil {
				return badReq("done must be a boolean")
			}
			t.Done = b
		}
	}
	return nil
}

// ---------- app ----------

type handlerFn func(a *App, w http.ResponseWriter, r *http.Request, uid int64, p []string) error

type route struct {
	method string
	parts  []string
	auth   bool
	h      handlerFn
}

type App struct {
	db       *sql.DB
	mu       sync.RWMutex
	sessions map[string]int64
	routes   []route
}

func (a *App) buildRoutes() []route {
	return []route{
		{"GET", []string{"health"}, false, (*App).health},
		{"POST", []string{"register"}, false, (*App).register},
		{"POST", []string{"login"}, false, (*App).login},
		{"POST", []string{"invitations", "accept"}, true, (*App).acceptInvite},
		{"POST", []string{"teams"}, true, (*App).createTeam},
		{"GET", []string{"teams"}, true, (*App).listTeams},
		{"GET", []string{"teams", ":id"}, true, (*App).getTeam},
		{"PATCH", []string{"teams", ":id"}, true, (*App).patchTeam},
		{"DELETE", []string{"teams", ":id"}, true, (*App).deleteTeam},
		{"PATCH", []string{"teams", ":id", "members", ":uid"}, true, (*App).patchMember},
		{"DELETE", []string{"teams", ":id", "members", ":uid"}, true, (*App).deleteMember},
		{"POST", []string{"teams", ":id", "invitations"}, true, (*App).createInvite},
		{"GET", []string{"teams", ":id", "invitations"}, true, (*App).listInvites},
		{"DELETE", []string{"teams", ":id", "invitations", ":code"}, true, (*App).deleteInvite},
		{"POST", []string{"teams", ":id", "tasks"}, true, (*App).createTask},
		{"GET", []string{"teams", ":id", "tasks"}, true, (*App).listTasks},
		{"GET", []string{"teams", ":id", "tasks", ":tid"}, true, (*App).getTask},
		{"PATCH", []string{"teams", ":id", "tasks", ":tid"}, true, (*App).patchTask},
		{"DELETE", []string{"teams", ":id", "tasks", ":tid"}, true, (*App).deleteTask},
		{"GET", []string{"teams", ":id", "board"}, true, (*App).board},
	}
}

func splitPath(p string) []string {
	p = strings.Trim(p, "/")
	if p == "" {
		return nil
	}
	return strings.Split(p, "/")
}

func matchRoute(parts, segs []string) ([]string, bool) {
	if len(parts) != len(segs) {
		return nil, false
	}
	var params []string
	for i, part := range parts {
		if strings.HasPrefix(part, ":") {
			params = append(params, segs[i])
			continue
		}
		if part != segs[i] {
			return nil, false
		}
	}
	return params, true
}

func (a *App) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	defer func() {
		if rec := recover(); rec != nil {
			log.Printf("panic: %v", rec)
			writeJSON(w, http.StatusInternalServerError, errBody("internal error"))
		}
	}()
	segs := splitPath(r.URL.Path)
	var found *route
	var params []string
	pathFound := false
	for i := range a.routes {
		rt := &a.routes[i]
		ps, ok := matchRoute(rt.parts, segs)
		if !ok {
			continue
		}
		pathFound = true
		if rt.method == r.Method {
			found = rt
			params = ps
			break
		}
	}
	if found == nil {
		if pathFound {
			writeJSON(w, http.StatusMethodNotAllowed, errBody("method not allowed"))
		} else {
			writeJSON(w, http.StatusNotFound, errBody("not found"))
		}
		return
	}
	var uid int64
	if found.auth {
		id, err := a.authUser(r)
		if err != nil {
			writeErr(w, err)
			return
		}
		uid = id
	}
	if err := found.h(a, w, r, uid, params); err != nil {
		writeErr(w, err)
	}
}

func (a *App) authUser(r *http.Request) (int64, error) {
	h := r.Header.Get("Authorization")
	if len(h) < 7 || !strings.EqualFold(h[:7], "Bearer ") {
		return 0, unauthorized("missing token")
	}
	tok := strings.TrimSpace(h[7:])
	a.mu.RLock()
	uid, ok := a.sessions[tok]
	a.mu.RUnlock()
	if !ok || tok == "" {
		return 0, unauthorized("invalid token")
	}
	return uid, nil
}

// ---------- health, users ----------

func (a *App) health(w http.ResponseWriter, r *http.Request, _ int64, _ []string) error {
	writeJSON(w, http.StatusOK, map[string]string{"status": "ok"})
	return nil
}

func (a *App) register(w http.ResponseWriter, r *http.Request, _ int64, _ []string) error {
	m, err := readBody(r)
	if err != nil {
		return err
	}
	username, err := reqString(m, "username")
	if err != nil {
		return err
	}
	password, err := reqString(m, "password")
	if err != nil {
		return err
	}
	if !usernameRe.MatchString(username) {
		return badReq("username must be 3-30 letters, digits, _ or -")
	}
	if n := runeLen(password); n < 8 || n > 100 {
		return badReq("password must be 8-100 characters")
	}
	res, err := a.db.Exec("INSERT INTO users (username, pass) VALUES (?, ?)", username, hashPassword(password))
	if err != nil {
		if isUniqueErr(err) {
			return conflict("username is taken")
		}
		return err
	}
	id, err := res.LastInsertId()
	if err != nil {
		return err
	}
	writeJSON(w, http.StatusCreated, map[string]any{"id": id, "username": username})
	return nil
}

func (a *App) login(w http.ResponseWriter, r *http.Request, _ int64, _ []string) error {
	m, err := readBody(r)
	if err != nil {
		return err
	}
	username, err := reqString(m, "username")
	if err != nil {
		return err
	}
	password, err := reqString(m, "password")
	if err != nil {
		return err
	}
	var id int64
	var hash string
	err = a.db.QueryRow("SELECT id, pass FROM users WHERE username = ?", username).Scan(&id, &hash)
	if errors.Is(err, sql.ErrNoRows) {
		return unauthorized("invalid username or password")
	}
	if err != nil {
		return err
	}
	if !checkPassword(password, hash) {
		return unauthorized("invalid username or password")
	}
	tok := randHex(32)
	a.mu.Lock()
	a.sessions[tok] = id
	a.mu.Unlock()
	writeJSON(w, http.StatusOK, map[string]string{"token": tok})
	return nil
}

// ---------- teams ----------

func checkTeamName(s string) error {
	if strings.TrimSpace(s) == "" || runeLen(s) > 80 {
		return badReq("name must be 1-80 characters")
	}
	return nil
}

func (a *App) createTeam(w http.ResponseWriter, r *http.Request, uid int64, _ []string) error {
	m, err := readBody(r)
	if err != nil {
		return err
	}
	name, err := reqString(m, "name")
	if err != nil {
		return err
	}
	if err := checkTeamName(name); err != nil {
		return err
	}
	tx, err := a.db.Begin()
	if err != nil {
		return err
	}
	defer tx.Rollback()
	res, err := tx.Exec("INSERT INTO teams (name) VALUES (?)", name)
	if err != nil {
		return err
	}
	id, err := res.LastInsertId()
	if err != nil {
		return err
	}
	if _, err := tx.Exec("INSERT INTO members (team_id, user_id, role) VALUES (?, ?, 'owner')", id, uid); err != nil {
		return err
	}
	if err := tx.Commit(); err != nil {
		return err
	}
	writeJSON(w, http.StatusCreated, map[string]any{"id": id, "name": name, "role": "owner"})
	return nil
}

type teamRef struct {
	ID   int64  `json:"id"`
	Name string `json:"name"`
	Role string `json:"role"`
}

func (a *App) listTeams(w http.ResponseWriter, r *http.Request, uid int64, _ []string) error {
	rows, err := a.db.Query(`SELECT t.id, t.name, m.role FROM members m
		JOIN teams t ON t.id = m.team_id WHERE m.user_id = ? ORDER BY t.id`, uid)
	if err != nil {
		return err
	}
	defer rows.Close()
	out := []teamRef{}
	for rows.Next() {
		var t teamRef
		if err := rows.Scan(&t.ID, &t.Name, &t.Role); err != nil {
			return err
		}
		out = append(out, t)
	}
	if err := rows.Err(); err != nil {
		return err
	}
	writeJSON(w, http.StatusOK, out)
	return nil
}

func (a *App) getTeam(w http.ResponseWriter, r *http.Request, uid int64, p []string) error {
	teamID, err := parseID(p[0])
	if err != nil {
		return err
	}
	role, err := requireRole(a.db, teamID, uid, "viewer")
	if err != nil {
		return err
	}
	name, err := teamName(a.db, teamID)
	if err != nil {
		return err
	}
	members, err := loadMembers(a.db, teamID)
	if err != nil {
		return err
	}
	writeJSON(w, http.StatusOK, map[string]any{"id": teamID, "name": name, "role": role, "members": members})
	return nil
}

func (a *App) patchTeam(w http.ResponseWriter, r *http.Request, uid int64, p []string) error {
	teamID, err := parseID(p[0])
	if err != nil {
		return err
	}
	if _, err := requireRole(a.db, teamID, uid, "owner"); err != nil {
		return err
	}
	m, err := readBody(r)
	if err != nil {
		return err
	}
	name, err := reqString(m, "name")
	if err != nil {
		return err
	}
	if err := checkTeamName(name); err != nil {
		return err
	}
	if _, err := a.db.Exec("UPDATE teams SET name = ? WHERE id = ?", name, teamID); err != nil {
		return err
	}
	writeJSON(w, http.StatusOK, map[string]any{"id": teamID, "name": name, "role": "owner"})
	return nil
}

func (a *App) deleteTeam(w http.ResponseWriter, r *http.Request, uid int64, p []string) error {
	teamID, err := parseID(p[0])
	if err != nil {
		return err
	}
	if _, err := requireRole(a.db, teamID, uid, "owner"); err != nil {
		return err
	}
	tx, err := a.db.Begin()
	if err != nil {
		return err
	}
	defer tx.Rollback()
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
	if err := tx.Commit(); err != nil {
		return err
	}
	w.WriteHeader(http.StatusNoContent)
	return nil
}

func (a *App) patchMember(w http.ResponseWriter, r *http.Request, uid int64, p []string) error {
	teamID, err := parseID(p[0])
	if err != nil {
		return err
	}
	if _, err := requireRole(a.db, teamID, uid, "owner"); err != nil {
		return err
	}
	targetID, err := parseID(p[1])
	if err != nil {
		return err
	}
	m, err := readBody(r)
	if err != nil {
		return err
	}
	role, err := reqString(m, "role")
	if err != nil {
		return err
	}
	if !validRole(role) {
		return badReq("role must be viewer, editor or owner")
	}
	tx, err := a.db.Begin()
	if err != nil {
		return err
	}
	defer tx.Rollback()
	cur, ok, err := memberRole(tx, teamID, targetID)
	if err != nil {
		return err
	}
	if !ok {
		return notFound("member not found")
	}
	if cur == "owner" && role != "owner" {
		n, err := countOwners(tx, teamID)
		if err != nil {
			return err
		}
		if n <= 1 {
			return conflict("team must keep at least one owner")
		}
	}
	if _, err := tx.Exec("UPDATE members SET role = ? WHERE team_id = ? AND user_id = ?", role, teamID, targetID); err != nil {
		return err
	}
	var username string
	if err := tx.QueryRow("SELECT username FROM users WHERE id = ?", targetID).Scan(&username); err != nil {
		return err
	}
	if err := tx.Commit(); err != nil {
		return err
	}
	writeJSON(w, http.StatusOK, memberView{UserID: targetID, Username: username, Role: role})
	return nil
}

func (a *App) deleteMember(w http.ResponseWriter, r *http.Request, uid int64, p []string) error {
	teamID, err := parseID(p[0])
	if err != nil {
		return err
	}
	targetID, err := parseID(p[1])
	if err != nil {
		return err
	}
	myRole, err := requireRole(a.db, teamID, uid, "viewer")
	if err != nil {
		return err
	}
	if myRole != "owner" && targetID != uid {
		return forbidden("only owners can remove other members")
	}
	tx, err := a.db.Begin()
	if err != nil {
		return err
	}
	defer tx.Rollback()
	tRole, ok, err := memberRole(tx, teamID, targetID)
	if err != nil {
		return err
	}
	if !ok {
		return notFound("member not found")
	}
	if tRole == "owner" {
		n, err := countOwners(tx, teamID)
		if err != nil {
			return err
		}
		if n <= 1 {
			return conflict("team must keep at least one owner")
		}
	}
	if _, err := tx.Exec("DELETE FROM members WHERE team_id = ? AND user_id = ?", teamID, targetID); err != nil {
		return err
	}
	if _, err := tx.Exec("UPDATE tasks SET assignee_id = NULL WHERE team_id = ? AND assignee_id = ?", teamID, targetID); err != nil {
		return err
	}
	if err := tx.Commit(); err != nil {
		return err
	}
	w.WriteHeader(http.StatusNoContent)
	return nil
}

// ---------- invitations ----------

func (a *App) createInvite(w http.ResponseWriter, r *http.Request, uid int64, p []string) error {
	teamID, err := parseID(p[0])
	if err != nil {
		return err
	}
	if _, err := requireRole(a.db, teamID, uid, "owner"); err != nil {
		return err
	}
	m, err := readBody(r)
	if err != nil {
		return err
	}
	role, err := reqString(m, "role")
	if err != nil {
		return err
	}
	if role != "editor" && role != "viewer" {
		return badReq("role must be editor or viewer")
	}
	code := randHex(16)
	if _, err := a.db.Exec("INSERT INTO invitations (code, team_id, role) VALUES (?, ?, ?)", code, teamID, role); err != nil {
		return err
	}
	writeJSON(w, http.StatusCreated, inviteView{Code: code, Role: role})
	return nil
}

func (a *App) listInvites(w http.ResponseWriter, r *http.Request, uid int64, p []string) error {
	teamID, err := parseID(p[0])
	if err != nil {
		return err
	}
	if _, err := requireRole(a.db, teamID, uid, "owner"); err != nil {
		return err
	}
	invs, err := loadInvites(a.db, teamID)
	if err != nil {
		return err
	}
	writeJSON(w, http.StatusOK, invs)
	return nil
}

func (a *App) deleteInvite(w http.ResponseWriter, r *http.Request, uid int64, p []string) error {
	teamID, err := parseID(p[0])
	if err != nil {
		return err
	}
	if _, err := requireRole(a.db, teamID, uid, "owner"); err != nil {
		return err
	}
	res, err := a.db.Exec("DELETE FROM invitations WHERE team_id = ? AND code = ?", teamID, p[1])
	if err != nil {
		return err
	}
	n, err := res.RowsAffected()
	if err != nil {
		return err
	}
	if n == 0 {
		return notFound("invitation not found")
	}
	w.WriteHeader(http.StatusNoContent)
	return nil
}

func (a *App) acceptInvite(w http.ResponseWriter, r *http.Request, uid int64, _ []string) error {
	m, err := readBody(r)
	if err != nil {
		return err
	}
	code, err := reqString(m, "code")
	if err != nil {
		return err
	}
	tx, err := a.db.Begin()
	if err != nil {
		return err
	}
	defer tx.Rollback()
	var teamID int64
	var role string
	err = tx.QueryRow("SELECT team_id, role FROM invitations WHERE code = ?", code).Scan(&teamID, &role)
	if errors.Is(err, sql.ErrNoRows) {
		return notFound("invitation not found")
	}
	if err != nil {
		return err
	}
	_, isMember, err := memberRole(tx, teamID, uid)
	if err != nil {
		return err
	}
	if isMember {
		return conflict("already a member of this team")
	}
	if _, err := tx.Exec("DELETE FROM invitations WHERE code = ?", code); err != nil {
		return err
	}
	if _, err := tx.Exec("INSERT INTO members (team_id, user_id, role) VALUES (?, ?, ?)", teamID, uid, role); err != nil {
		return err
	}
	name, err := teamName(tx, teamID)
	if err != nil {
		return err
	}
	if err := tx.Commit(); err != nil {
		return err
	}
	writeJSON(w, http.StatusOK, teamRef{ID: teamID, Name: name, Role: role})
	return nil
}

// ---------- task handlers ----------

func (a *App) createTask(w http.ResponseWriter, r *http.Request, uid int64, p []string) error {
	teamID, err := parseID(p[0])
	if err != nil {
		return err
	}
	if _, err := requireRole(a.db, teamID, uid, "editor"); err != nil {
		return err
	}
	m, err := readBody(r)
	if err != nil {
		return err
	}
	tx, err := a.db.Begin()
	if err != nil {
		return err
	}
	defer tx.Rollback()
	t := task{TeamID: teamID, CreatedBy: uid}
	if err := applyTaskFields(tx, teamID, m, &t, true); err != nil {
		return err
	}
	id, err := insertTask(tx, t)
	if err != nil {
		return err
	}
	t.ID = id
	if err := tx.Commit(); err != nil {
		return err
	}
	writeJSON(w, http.StatusCreated, t)
	return nil
}

func (a *App) listTasks(w http.ResponseWriter, r *http.Request, uid int64, p []string) error {
	teamID, err := parseID(p[0])
	if err != nil {
		return err
	}
	if _, err := requireRole(a.db, teamID, uid, "viewer"); err != nil {
		return err
	}
	q := r.URL.Query()
	sortKey := "created"
	if vals, ok := q["sort"]; ok {
		switch vals[0] {
		case "created", "-created", "title":
			sortKey = vals[0]
		default:
			return badReq("sort must be created, -created or title")
		}
	}
	var doneFilter *bool
	if vals, ok := q["done"]; ok {
		var b bool
		switch vals[0] {
		case "true":
			b = true
		case "false":
			b = false
		default:
			return badReq("done must be true or false")
		}
		doneFilter = &b
	}
	search := strings.ToLower(q.Get("q"))

	all, err := loadTasks(a.db, teamID)
	if err != nil {
		return err
	}
	out := make([]task, 0, len(all))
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
	case "-created":
		for i, j := 0, len(out)-1; i < j; i, j = i+1, j-1 {
			out[i], out[j] = out[j], out[i]
		}
	case "title":
		sort.SliceStable(out, func(i, j int) bool { return out[i].Title < out[j].Title })
	}
	writeJSON(w, http.StatusOK, out)
	return nil
}

func (a *App) getTask(w http.ResponseWriter, r *http.Request, uid int64, p []string) error {
	teamID, err := parseID(p[0])
	if err != nil {
		return err
	}
	if _, err := requireRole(a.db, teamID, uid, "viewer"); err != nil {
		return err
	}
	taskID, err := parseID(p[1])
	if err != nil {
		return err
	}
	t, err := loadTask(a.db, teamID, taskID)
	if err != nil {
		return err
	}
	writeJSON(w, http.StatusOK, t)
	return nil
}

func (a *App) patchTask(w http.ResponseWriter, r *http.Request, uid int64, p []string) error {
	teamID, err := parseID(p[0])
	if err != nil {
		return err
	}
	if _, err := requireRole(a.db, teamID, uid, "editor"); err != nil {
		return err
	}
	taskID, err := parseID(p[1])
	if err != nil {
		return err
	}
	m, err := readBody(r)
	if err != nil {
		return err
	}
	tx, err := a.db.Begin()
	if err != nil {
		return err
	}
	defer tx.Rollback()
	t, err := loadTask(tx, teamID, taskID)
	if err != nil {
		return err
	}
	if err := applyTaskFields(tx, teamID, m, &t, false); err != nil {
		return err
	}
	if err := updateTask(tx, t); err != nil {
		return err
	}
	if err := tx.Commit(); err != nil {
		return err
	}
	writeJSON(w, http.StatusOK, t)
	return nil
}

func (a *App) deleteTask(w http.ResponseWriter, r *http.Request, uid int64, p []string) error {
	teamID, err := parseID(p[0])
	if err != nil {
		return err
	}
	if _, err := requireRole(a.db, teamID, uid, "editor"); err != nil {
		return err
	}
	taskID, err := parseID(p[1])
	if err != nil {
		return err
	}
	res, err := a.db.Exec("DELETE FROM tasks WHERE id = ? AND team_id = ?", taskID, teamID)
	if err != nil {
		return err
	}
	n, err := res.RowsAffected()
	if err != nil {
		return err
	}
	if n == 0 {
		return notFound("task not found")
	}
	w.WriteHeader(http.StatusNoContent)
	return nil
}

// ---------- board ----------

type boardTask struct {
	Title       string
	Description string
	Link        string
	HasLink     bool
	Assignee    string
	Done        bool
}

const boardHTML = `<!DOCTYPE html>
<html>
<head><meta charset="utf-8"><title>{{.Team}}</title></head>
<body>
<h1>{{.Team}}</h1>
<h2>Members</h2>
<ul>
{{range .Members}}<li>{{.Username}} ({{.Role}})</li>
{{end}}</ul>
<h2>Tasks</h2>
<table>
<tr><th>Title</th><th>Assignee</th><th>Status</th></tr>
{{range .Tasks}}<tr>
<td>{{if .HasLink}}<a href="{{.Link}}" title="{{.Description}}">{{.Title}}</a>{{else}}<span title="{{.Description}}">{{.Title}}</span>{{end}}</td>
<td>{{.Assignee}}</td>
<td>{{if .Done}}done{{else}}open{{end}}</td>
</tr>
{{end}}</table>
</body>
</html>
`

var boardTmpl = template.Must(template.New("board").Parse(boardHTML))

func (a *App) board(w http.ResponseWriter, r *http.Request, uid int64, p []string) error {
	teamID, err := parseID(p[0])
	if err != nil {
		return err
	}
	if _, err := requireRole(a.db, teamID, uid, "viewer"); err != nil {
		return err
	}
	name, err := teamName(a.db, teamID)
	if err != nil {
		return err
	}
	members, err := loadMembers(a.db, teamID)
	if err != nil {
		return err
	}
	tasks, err := loadTasks(a.db, teamID)
	if err != nil {
		return err
	}
	names := map[int64]string{}
	for _, mv := range members {
		names[mv.UserID] = mv.Username
	}
	view := struct {
		Team    string
		Members []memberView
		Tasks   []boardTask
	}{Team: name, Members: members, Tasks: []boardTask{}}
	for _, t := range tasks {
		bt := boardTask{Title: t.Title, Description: t.Description, Done: t.Done}
		if t.Link != nil {
			bt.Link = *t.Link
			bt.HasLink = true
		}
		if t.AssigneeID != nil {
			bt.Assignee = names[*t.AssigneeID]
		}
		view.Tasks = append(view.Tasks, bt)
	}
	var buf bytes.Buffer
	if err := boardTmpl.Execute(&buf, view); err != nil {
		return err
	}
	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	w.WriteHeader(http.StatusOK)
	_, _ = w.Write(buf.Bytes())
	return nil
}

// ---------- startup ----------

var schemaStmts = []string{
	`CREATE TABLE IF NOT EXISTS users (
		id INTEGER PRIMARY KEY AUTOINCREMENT,
		username TEXT NOT NULL UNIQUE,
		pass TEXT NOT NULL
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
	`CREATE TABLE IF NOT EXISTS invitations (
		id INTEGER PRIMARY KEY AUTOINCREMENT,
		code TEXT NOT NULL UNIQUE,
		team_id INTEGER NOT NULL,
		role TEXT NOT NULL
	)`,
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
	`CREATE INDEX IF NOT EXISTS tasks_team ON tasks (team_id)`,
}

func main() {
	if len(os.Args) != 3 {
		fmt.Fprintln(os.Stderr, "usage: service PORT DATADIR")
		os.Exit(2)
	}
	port, dataDir := os.Args[1], os.Args[2]
	if err := os.MkdirAll(dataDir, 0o755); err != nil {
		log.Fatalf("cannot create data dir: %v", err)
	}
	db, err := sql.Open("sqlite", filepath.Join(dataDir, "planner.db"))
	if err != nil {
		log.Fatalf("cannot open database: %v", err)
	}
	// A single connection serializes all database access, which keeps
	// SQLite free of busy/snapshot conflicts for this small service.
	db.SetMaxOpenConns(1)
	db.SetMaxIdleConns(1)
	db.SetConnMaxLifetime(0)

	for _, stmt := range []string{
		"PRAGMA journal_mode=WAL",
		"PRAGMA busy_timeout=5000",
		"PRAGMA synchronous=NORMAL",
	} {
		if _, err := db.Exec(stmt); err != nil {
			log.Fatalf("pragma %q: %v", stmt, err)
		}
	}
	for _, stmt := range schemaStmts {
		if _, err := db.Exec(stmt); err != nil {
			log.Fatalf("schema: %v", err)
		}
	}

	app := &App{db: db, sessions: map[string]int64{}}
	app.routes = app.buildRoutes()

	ln, err := net.Listen("tcp", "127.0.0.1:"+port)
	if err != nil {
		log.Fatalf("listen: %v", err)
	}
	srv := &http.Server{Handler: app, ReadHeaderTimeout: 10 * time.Second}
	log.Fatal(srv.Serve(ln))
}
```