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
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"time"
	"unicode/utf8"

	_ "modernc.org/sqlite"

	"golang.org/x/crypto/argon2"
)

const (
	timeLayout = "2006-01-02T15:04"
	dayLayout  = "2006-01-02"
	maxBody    = 1 << 20
	dayLimit   = 6 * 60 // minutes per user per day
)

var (
	reUsername = regexp.MustCompile(`^[A-Za-z0-9_-]{3,30}$`)
	reDateTime = regexp.MustCompile(`^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$`)
	reDate     = regexp.MustCompile(`^\d{4}-\d{2}-\d{2}$`)
	screenTmpl = template.Must(template.New("screen").Parse(screenHTML))
)

const screenHTML = `<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta http-equiv="refresh" content="60">
<title>{{.RoomName}} - {{.Date}}</title>
<style>
body { font-family: sans-serif; margin: 2em; }
table { border-collapse: collapse; width: 100%; }
th, td { border-bottom: 1px solid #ccc; padding: .5em; text-align: left; font-size: 1.2em; }
</style>
</head>
<body>
<h1>{{.RoomName}}</h1>
<p>{{.Date}}</p>
<table>
<thead><tr><th>Start</th><th>End</th><th>Title</th><th>Booked by</th></tr></thead>
<tbody>
{{range .Items}}<tr><td>{{.Start}}</td><td>{{.End}}</td><td>{{.Title}}</td><td>{{.BookedBy}}</td></tr>
{{else}}<tr><td colspan="4">No bookings</td></tr>
{{end}}</tbody>
</table>
</body>
</html>
`

var schemaStatements = []string{
	`PRAGMA journal_mode=WAL`,
	`PRAGMA busy_timeout=5000`,
	`CREATE TABLE IF NOT EXISTS users (
		id INTEGER PRIMARY KEY AUTOINCREMENT,
		username TEXT NOT NULL UNIQUE,
		salt BLOB NOT NULL,
		hash BLOB NOT NULL
	)`,
	`CREATE TABLE IF NOT EXISTS sessions (
		token TEXT PRIMARY KEY,
		user_id INTEGER NOT NULL
	)`,
	`CREATE TABLE IF NOT EXISTS rooms (
		id INTEGER PRIMARY KEY AUTOINCREMENT,
		name TEXT NOT NULL UNIQUE,
		capacity INTEGER NOT NULL
	)`,
	`CREATE TABLE IF NOT EXISTS bookings (
		id INTEGER PRIMARY KEY AUTOINCREMENT,
		room_id INTEGER NOT NULL,
		user_id INTEGER NOT NULL,
		day TEXT NOT NULL,
		start TEXT NOT NULL,
		end TEXT NOT NULL,
		title TEXT NOT NULL,
		private INTEGER NOT NULL
	)`,
	`CREATE INDEX IF NOT EXISTS bookings_room_start ON bookings (room_id, start)`,
	`CREATE INDEX IF NOT EXISTS bookings_user_day ON bookings (user_id, day)`,
}

const bookingSelect = `SELECT b.id, b.room_id, b.user_id, b.start, b.end, b.title, b.private, u.username
FROM bookings b JOIN users u ON u.id = b.user_id`

var sortOrders = map[string]string{
	"start":  "b.start ASC, b.id ASC",
	"-start": "b.start DESC, b.id DESC",
	"title":  "b.title ASC, b.start ASC, b.id ASC",
}

type App struct {
	db       *sql.DB
	adminKey string
}

// querier is implemented by *sql.DB and *sql.Tx.
type querier interface {
	Query(query string, args ...any) (*sql.Rows, error)
	QueryRow(query string, args ...any) *sql.Row
	Exec(query string, args ...any) (sql.Result, error)
}

type room struct {
	ID       int64  `json:"id"`
	Name     string `json:"name"`
	Capacity int64  `json:"capacity"`
}

type bookingRow struct {
	ID       int64
	RoomID   int64
	UserID   int64
	Start    string
	End      string
	Title    string
	Private  bool
	Username string
}

type bookingView struct {
	ID       int64  `json:"id"`
	RoomID   int64  `json:"room_id"`
	Start    string `json:"start"`
	End      string `json:"end"`
	Title    string `json:"title"`
	Private  bool   `json:"private"`
	BookedBy string `json:"booked_by"`
}

func (b bookingRow) view(viewer int64) bookingView {
	title := b.Title
	if b.Private && b.UserID != viewer {
		title = "Private"
	}
	return bookingView{
		ID:       b.ID,
		RoomID:   b.RoomID,
		Start:    b.Start,
		End:      b.End,
		Title:    title,
		Private:  b.Private,
		BookedBy: b.Username,
	}
}

func toViews(rows []bookingRow, viewer int64) []bookingView {
	out := make([]bookingView, 0, len(rows))
	for _, r := range rows {
		out = append(out, r.view(viewer))
	}
	return out
}

type screenItem struct {
	Start    string
	End      string
	Title    string
	BookedBy string
}

type screenData struct {
	RoomName string
	Date     string
	Items    []screenItem
}

// ---------- JSON / request helpers ----------

type fields map[string]json.RawMessage

func writeJSON(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(v)
}

func writeErr(w http.ResponseWriter, status int, msg string) {
	writeJSON(w, status, map[string]string{"error": msg})
}

func badRequest(w http.ResponseWriter, err error) {
	writeErr(w, http.StatusBadRequest, err.Error())
}

func writeNotFound(w http.ResponseWriter) {
	writeErr(w, http.StatusNotFound, "not found")
}

func serverError(w http.ResponseWriter, err error) {
	log.Printf("internal error: %v", err)
	writeErr(w, http.StatusInternalServerError, "internal error")
}

func readFields(r *http.Request) (fields, error) {
	body, err := io.ReadAll(io.LimitReader(r.Body, maxBody+1))
	if err != nil {
		return nil, errors.New("cannot read body")
	}
	if len(body) > maxBody {
		return nil, errors.New("body too large")
	}
	var f fields
	if err := json.Unmarshal(body, &f); err != nil || f == nil {
		return nil, errors.New("request body must be a JSON object")
	}
	return f, nil
}

func isNull(raw json.RawMessage) bool {
	return bytes.Equal(bytes.TrimSpace(raw), []byte("null"))
}

func optString(f fields, key string) (*string, error) {
	raw, ok := f[key]
	if !ok {
		return nil, nil
	}
	if isNull(raw) {
		return nil, fmt.Errorf("%s must not be null", key)
	}
	var v string
	if err := json.Unmarshal(raw, &v); err != nil {
		return nil, fmt.Errorf("%s must be a string", key)
	}
	return &v, nil
}

func optInt64(f fields, key string) (*int64, error) {
	raw, ok := f[key]
	if !ok {
		return nil, nil
	}
	if isNull(raw) {
		return nil, fmt.Errorf("%s must not be null", key)
	}
	var v int64
	if err := json.Unmarshal(raw, &v); err != nil {
		return nil, fmt.Errorf("%s must be an integer", key)
	}
	return &v, nil
}

func optBool(f fields, key string) (*bool, error) {
	raw, ok := f[key]
	if !ok {
		return nil, nil
	}
	if isNull(raw) {
		return nil, fmt.Errorf("%s must not be null", key)
	}
	var v bool
	if err := json.Unmarshal(raw, &v); err != nil {
		return nil, fmt.Errorf("%s must be a boolean", key)
	}
	return &v, nil
}

func requiredString(f fields, key string) (string, error) {
	v, err := optString(f, key)
	if err != nil {
		return "", err
	}
	if v == nil {
		return "", fmt.Errorf("%s is required", key)
	}
	return *v, nil
}

func requiredInt64(f fields, key string) (int64, error) {
	v, err := optInt64(f, key)
	if err != nil {
		return 0, err
	}
	if v == nil {
		return 0, fmt.Errorf("%s is required", key)
	}
	return *v, nil
}

func lenBetween(s string, min, max int) bool {
	n := utf8.RuneCountInString(s)
	return n >= min && n <= max
}

func parseIntParam(s string, min, max int64) (int64, error) {
	n, err := strconv.ParseInt(s, 10, 64)
	if err != nil || n < min || n > max {
		return 0, fmt.Errorf("must be an integer from %d to %d", min, max)
	}
	return n, nil
}

func pathID(r *http.Request) (int64, bool) {
	n, err := strconv.ParseInt(r.PathValue("id"), 10, 64)
	return n, err == nil
}

func parseDateTime(s string) (time.Time, error) {
	if !reDateTime.MatchString(s) {
		return time.Time{}, errors.New("times must look like 2031-05-20T09:30")
	}
	t, err := time.Parse(timeLayout, s)
	if err != nil {
		return time.Time{}, errors.New("times must look like 2031-05-20T09:30")
	}
	return t, nil
}

func dateParam(r *http.Request) (string, error) {
	q := r.URL.Query()
	if !q.Has("date") {
		return "", errors.New("date is required")
	}
	s := q.Get("date")
	if !reDate.MatchString(s) {
		return "", errors.New("date must look like 2031-05-20")
	}
	t, err := time.Parse(dayLayout, s)
	if err != nil {
		return "", errors.New("date must look like 2031-05-20")
	}
	return t.Format(dayLayout), nil
}

func fmtT(t time.Time) string {
	return t.Format(timeLayout)
}

func clock(s string) string {
	t, err := parseDateTime(s)
	if err != nil {
		return s
	}
	return t.Format("15:04")
}

func minutesBetween(s, e time.Time) int {
	return int(e.Sub(s) / time.Minute)
}

func boolInt(b bool) int {
	if b {
		return 1
	}
	return 0
}

func isUnique(err error) bool {
	return strings.Contains(err.Error(), "UNIQUE")
}

func validateSlot(s, e time.Time) error {
	if s.Format(dayLayout) != e.Format(dayLayout) {
		return errors.New("start and end must be on the same day")
	}
	if s.Minute()%15 != 0 || e.Minute()%15 != 0 {
		return errors.New("times must be full quarter hours")
	}
	if s.Hour()*60+s.Minute() < 7*60 {
		return errors.New("bookings may not start before 07:00")
	}
	if e.Hour()*60+e.Minute() > 20*60 {
		return errors.New("bookings may not end after 20:00")
	}
	d := e.Sub(s)
	if d < 15*time.Minute || d > 4*time.Hour {
		return errors.New("a booking lasts between 15 minutes and 4 hours")
	}
	return nil
}

// ---------- auth ----------

func hashPassword(pw string) ([]byte, []byte, error) {
	salt := make([]byte, 16)
	if _, err := rand.Read(salt); err != nil {
		return nil, nil, err
	}
	return salt, argon2.IDKey([]byte(pw), salt, 2, 32*1024, 2, 32), nil
}

func checkPassword(pw string, salt, hash []byte) bool {
	h := argon2.IDKey([]byte(pw), salt, 2, 32*1024, 2, 32)
	return subtle.ConstantTimeCompare(h, hash) == 1
}

func newToken() (string, error) {
	b := make([]byte, 32)
	if _, err := rand.Read(b); err != nil {
		return "", err
	}
	return base64.RawURLEncoding.EncodeToString(b), nil
}

func bearerToken(r *http.Request) string {
	h := r.Header.Get("Authorization")
	const p = "Bearer "
	if len(h) < len(p) || !strings.EqualFold(h[:len(p)], p) {
		return ""
	}
	return strings.TrimSpace(h[len(p):])
}

// requireUser answers 401 itself when the token is missing or invalid.
func (a *App) requireUser(w http.ResponseWriter, r *http.Request) (int64, string, bool) {
	tok := bearerToken(r)
	if tok == "" {
		writeErr(w, http.StatusUnauthorized, "login required")
		return 0, "", false
	}
	var id int64
	var name string
	err := a.db.QueryRow(
		"SELECT u.id, u.username FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.token = ?", tok,
	).Scan(&id, &name)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, http.StatusUnauthorized, "login required")
		return 0, "", false
	}
	if err != nil {
		serverError(w, err)
		return 0, "", false
	}
	return id, name, true
}

// requireManager answers 403 itself when the admin key is wrong.
func (a *App) requireManager(w http.ResponseWriter, r *http.Request) bool {
	key := r.Header.Get("X-Admin-Key")
	if a.adminKey == "" || key == "" || subtle.ConstantTimeCompare([]byte(key), []byte(a.adminKey)) != 1 {
		writeErr(w, http.StatusForbidden, "manager key required")
		return false
	}
	return true
}

func (a *App) handleRegister(w http.ResponseWriter, r *http.Request) {
	f, err := readFields(r)
	if err != nil {
		badRequest(w, err)
		return
	}
	username, err := requiredString(f, "username")
	if err != nil {
		badRequest(w, err)
		return
	}
	password, err := requiredString(f, "password")
	if err != nil {
		badRequest(w, err)
		return
	}
	if !reUsername.MatchString(username) {
		writeErr(w, http.StatusBadRequest, "username must be 3-30 letters, digits, _ or -")
		return
	}
	if !lenBetween(password, 8, 100) {
		writeErr(w, http.StatusBadRequest, "password must be 8-100 characters")
		return
	}
	salt, hash, err := hashPassword(password)
	if err != nil {
		serverError(w, err)
		return
	}
	res, err := a.db.Exec("INSERT INTO users (username, salt, hash) VALUES (?, ?, ?)", username, salt, hash)
	if err != nil {
		if isUnique(err) {
			writeErr(w, http.StatusConflict, "username is taken")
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

func (a *App) handleLogin(w http.ResponseWriter, r *http.Request) {
	f, err := readFields(r)
	if err != nil {
		badRequest(w, err)
		return
	}
	username, err := requiredString(f, "username")
	if err != nil {
		badRequest(w, err)
		return
	}
	password, err := requiredString(f, "password")
	if err != nil {
		badRequest(w, err)
		return
	}
	var id int64
	var salt, hash []byte
	err = a.db.QueryRow("SELECT id, salt, hash FROM users WHERE username = ?", username).Scan(&id, &salt, &hash)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, http.StatusUnauthorized, "wrong username or password")
		return
	}
	if err != nil {
		serverError(w, err)
		return
	}
	if !checkPassword(password, salt, hash) {
		writeErr(w, http.StatusUnauthorized, "wrong username or password")
		return
	}
	tok, err := newToken()
	if err != nil {
		serverError(w, err)
		return
	}
	if _, err := a.db.Exec("INSERT INTO sessions (token, user_id) VALUES (?, ?)", tok, id); err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]string{"token": tok})
}

func (a *App) handleLogout(w http.ResponseWriter, r *http.Request) {
	if _, _, ok := a.requireUser(w, r); !ok {
		return
	}
	if _, err := a.db.Exec("DELETE FROM sessions WHERE token = ?", bearerToken(r)); err != nil {
		serverError(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

// ---------- rooms ----------

func roomExists(q querier, id int64) (bool, error) {
	var n int
	if err := q.QueryRow("SELECT COUNT(*) FROM rooms WHERE id = ?", id).Scan(&n); err != nil {
		return false, err
	}
	return n > 0, nil
}

func (a *App) createRoom(w http.ResponseWriter, r *http.Request) {
	if !a.requireManager(w, r) {
		return
	}
	f, err := readFields(r)
	if err != nil {
		badRequest(w, err)
		return
	}
	name, err := requiredString(f, "name")
	if err != nil {
		badRequest(w, err)
		return
	}
	capacity, err := requiredInt64(f, "capacity")
	if err != nil {
		badRequest(w, err)
		return
	}
	if !lenBetween(name, 1, 60) {
		writeErr(w, http.StatusBadRequest, "name must be 1-60 characters")
		return
	}
	if capacity < 1 || capacity > 500 {
		writeErr(w, http.StatusBadRequest, "capacity must be from 1 to 500")
		return
	}
	res, err := a.db.Exec("INSERT INTO rooms (name, capacity) VALUES (?, ?)", name, capacity)
	if err != nil {
		if isUnique(err) {
			writeErr(w, http.StatusConflict, "room name already exists")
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
	writeJSON(w, http.StatusCreated, room{ID: id, Name: name, Capacity: capacity})
}

func (a *App) listRooms(w http.ResponseWriter, r *http.Request) {
	if _, _, ok := a.requireUser(w, r); !ok {
		return
	}
	q := r.URL.Query()
	query := `SELECT r.id, r.name, r.capacity FROM rooms r WHERE 1=1`
	var args []any

	if q.Has("people") {
		n, err := parseIntParam(q.Get("people"), 1, 500)
		if err != nil {
			writeErr(w, http.StatusBadRequest, "people "+err.Error())
			return
		}
		query += " AND r.capacity >= ?"
		args = append(args, n)
	}

	hasFrom, hasTo := q.Has("free_from"), q.Has("free_to")
	if hasFrom || hasTo {
		if !(hasFrom && hasTo) {
			writeErr(w, http.StatusBadRequest, "free_from and free_to must be given together")
			return
		}
		from, err := parseDateTime(q.Get("free_from"))
		if err != nil {
			badRequest(w, err)
			return
		}
		to, err := parseDateTime(q.Get("free_to"))
		if err != nil {
			badRequest(w, err)
			return
		}
		if !from.Before(to) {
			writeErr(w, http.StatusBadRequest, "free_from must be before free_to")
			return
		}
		query += " AND NOT EXISTS (SELECT 1 FROM bookings b WHERE b.room_id = r.id AND b.start < ? AND b.end > ?)"
		args = append(args, fmtT(to), fmtT(from))
	}
	query += " ORDER BY r.name, r.id"

	rows, err := a.db.Query(query, args...)
	if err != nil {
		serverError(w, err)
		return
	}
	defer rows.Close()
	out := []room{}
	for rows.Next() {
		var rm room
		if err := rows.Scan(&rm.ID, &rm.Name, &rm.Capacity); err != nil {
			serverError(w, err)
			return
		}
		out = append(out, rm)
	}
	if err := rows.Err(); err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, out)
}

func (a *App) deleteRoom(w http.ResponseWriter, r *http.Request) {
	if !a.requireManager(w, r) {
		return
	}
	id, ok := pathID(r)
	if !ok {
		writeNotFound(w)
		return
	}
	tx, err := a.db.Begin()
	if err != nil {
		serverError(w, err)
		return
	}
	defer tx.Rollback()
	exists, err := roomExists(tx, id)
	if err != nil {
		serverError(w, err)
		return
	}
	if !exists {
		writeNotFound(w)
		return
	}
	if _, err := tx.Exec("DELETE FROM bookings WHERE room_id = ?", id); err != nil {
		serverError(w, err)
		return
	}
	if _, err := tx.Exec("DELETE FROM rooms WHERE id = ?", id); err != nil {
		serverError(w, err)
		return
	}
	if err := tx.Commit(); err != nil {
		serverError(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

// ---------- bookings ----------

func queryBookings(q querier, query string, args ...any) ([]bookingRow, error) {
	rows, err := q.Query(query, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []bookingRow
	for rows.Next() {
		var b bookingRow
		var priv int64
		if err := rows.Scan(&b.ID, &b.RoomID, &b.UserID, &b.Start, &b.End, &b.Title, &priv, &b.Username); err != nil {
			return nil, err
		}
		b.Private = priv != 0
		out = append(out, b)
	}
	return out, rows.Err()
}

func (a *App) loadBooking(id int64) (bookingRow, bool, error) {
	rows, err := queryBookings(a.db, bookingSelect+" WHERE b.id = ?", id)
	if err != nil {
		return bookingRow{}, false, err
	}
	if len(rows) == 0 {
		return bookingRow{}, false, nil
	}
	return rows[0], true, nil
}

// roomConflict reports whether another booking in the room overlaps [s, e).
func roomConflict(q querier, roomID int64, s, e string, exclude int64) (bool, error) {
	var n int
	err := q.QueryRow(
		"SELECT COUNT(*) FROM bookings WHERE room_id = ? AND id <> ? AND start < ? AND end > ?",
		roomID, exclude, e, s,
	).Scan(&n)
	return n > 0, err
}

// userMinutesOnDay sums the user's booked minutes on a day, ignoring one booking.
func userMinutesOnDay(q querier, uid int64, day string, exclude int64) (int, error) {
	rows, err := q.Query("SELECT start, end FROM bookings WHERE user_id = ? AND day = ? AND id <> ?", uid, day, exclude)
	if err != nil {
		return 0, err
	}
	defer rows.Close()
	total := 0
	for rows.Next() {
		var s, e string
		if err := rows.Scan(&s, &e); err != nil {
			return 0, err
		}
		st, err1 := parseDateTime(s)
		en, err2 := parseDateTime(e)
		if err1 != nil || err2 != nil {
			continue
		}
		total += minutesBetween(st, en)
	}
	return total, rows.Err()
}

type bookingInput struct {
	start, end, title *string
	private           *bool
	weeks             *int64
}

func parseBookingInput(f fields) (bookingInput, error) {
	var in bookingInput
	var err error
	if in.start, err = optString(f, "start"); err != nil {
		return in, err
	}
	if in.end, err = optString(f, "end"); err != nil {
		return in, err
	}
	if in.title, err = optString(f, "title"); err != nil {
		return in, err
	}
	if in.private, err = optBool(f, "private"); err != nil {
		return in, err
	}
	if in.weeks, err = optInt64(f, "weeks"); err != nil {
		return in, err
	}
	return in, nil
}

func (a *App) createBooking(w http.ResponseWriter, r *http.Request) {
	uid, username, ok := a.requireUser(w, r)
	if !ok {
		return
	}
	roomID, ok := pathID(r)
	if !ok {
		writeNotFound(w)
		return
	}
	f, err := readFields(r)
	if err != nil {
		badRequest(w, err)
		return
	}
	in, err := parseBookingInput(f)
	if err != nil {
		badRequest(w, err)
		return
	}
	if in.start == nil || in.end == nil || in.title == nil {
		writeErr(w, http.StatusBadRequest, "start, end and title are required")
		return
	}
	start, err := parseDateTime(*in.start)
	if err != nil {
		badRequest(w, err)
		return
	}
	end, err := parseDateTime(*in.end)
	if err != nil {
		badRequest(w, err)
		return
	}
	if err := validateSlot(start, end); err != nil {
		badRequest(w, err)
		return
	}
	title := *in.title
	if !lenBetween(title, 1, 100) {
		writeErr(w, http.StatusBadRequest, "title must be 1-100 characters")
		return
	}
	private := false
	if in.private != nil {
		private = *in.private
	}
	weeks := int64(1)
	if in.weeks != nil {
		if *in.weeks < 1 || *in.weeks > 12 {
			writeErr(w, http.StatusBadRequest, "weeks must be from 1 to 12")
			return
		}
		weeks = *in.weeks
	}

	tx, err := a.db.Begin()
	if err != nil {
		serverError(w, err)
		return
	}
	defer tx.Rollback()

	exists, err := roomExists(tx, roomID)
	if err != nil {
		serverError(w, err)
		return
	}
	if !exists {
		writeNotFound(w)
		return
	}

	type slot struct{ s, e time.Time }
	planned := make([]slot, 0, weeks)
	for i := 0; i < int(weeks); i++ {
		s := start.AddDate(0, 0, 7*i)
		e := end.AddDate(0, 0, 7*i)
		conflict, err := roomConflict(tx, roomID, fmtT(s), fmtT(e), 0)
		if err != nil {
			serverError(w, err)
			return
		}
		if conflict {
			writeErr(w, http.StatusConflict, "room is already booked at this time")
			return
		}
		used, err := userMinutesOnDay(tx, uid, s.Format(dayLayout), 0)
		if err != nil {
			serverError(w, err)
			return
		}
		if used+minutesBetween(s, e) > dayLimit {
			writeErr(w, http.StatusConflict, "more than 6 hours of bookings on one day")
			return
		}
		planned = append(planned, slot{s, e})
	}

	result := make([]bookingView, 0, len(planned))
	for _, p := range planned {
		res, err := tx.Exec(
			"INSERT INTO bookings (room_id, user_id, day, start, end, title, private) VALUES (?, ?, ?, ?, ?, ?, ?)",
			roomID, uid, p.s.Format(dayLayout), fmtT(p.s), fmtT(p.e), title, boolInt(private),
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
		result = append(result, bookingView{
			ID:       id,
			RoomID:   roomID,
			Start:    fmtT(p.s),
			End:      fmtT(p.e),
			Title:    title,
			Private:  private,
			BookedBy: username,
		})
	}
	if err := tx.Commit(); err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, result)
}

func (a *App) listRoomBookings(w http.ResponseWriter, r *http.Request) {
	uid, _, ok := a.requireUser(w, r)
	if !ok {
		return
	}
	roomID, ok := pathID(r)
	if !ok {
		writeNotFound(w)
		return
	}
	day, err := dateParam(r)
	if err != nil {
		badRequest(w, err)
		return
	}
	exists, err := roomExists(a.db, roomID)
	if err != nil {
		serverError(w, err)
		return
	}
	if !exists {
		writeNotFound(w)
		return
	}
	rows, err := queryBookings(a.db, bookingSelect+" WHERE b.room_id = ? AND b.day = ? ORDER BY b.start, b.id", roomID, day)
	if err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, toViews(rows, uid))
}

func (a *App) listMyBookings(w http.ResponseWriter, r *http.Request) {
	uid, _, ok := a.requireUser(w, r)
	if !ok {
		return
	}
	q := r.URL.Query()
	sortKey := "start"
	if q.Has("sort") {
		sortKey = q.Get("sort")
	}
	order, ok := sortOrders[sortKey]
	if !ok {
		writeErr(w, http.StatusBadRequest, "sort must be start, -start or title")
		return
	}
	search := strings.ToLower(q.Get("q"))

	rows, err := queryBookings(a.db, bookingSelect+" WHERE b.user_id = ? ORDER BY "+order, uid)
	if err != nil {
		serverError(w, err)
		return
	}
	filtered := make([]bookingRow, 0, len(rows))
	for _, row := range rows {
		if search != "" && !strings.Contains(strings.ToLower(row.Title), search) {
			continue
		}
		filtered = append(filtered, row)
	}
	writeJSON(w, http.StatusOK, toViews(filtered, uid))
}

func (a *App) updateBooking(w http.ResponseWriter, r *http.Request) {
	uid, _, ok := a.requireUser(w, r)
	if !ok {
		return
	}
	id, ok := pathID(r)
	if !ok {
		writeNotFound(w)
		return
	}
	cur, found, err := a.loadBooking(id)
	if err != nil {
		serverError(w, err)
		return
	}
	if !found {
		writeNotFound(w)
		return
	}
	if cur.UserID != uid {
		writeErr(w, http.StatusForbidden, "you may only change your own bookings")
		return
	}
	f, err := readFields(r)
	if err != nil {
		badRequest(w, err)
		return
	}
	in, err := parseBookingInput(f)
	if err != nil {
		badRequest(w, err)
		return
	}

	start, _ := parseDateTime(cur.Start)
	end, _ := parseDateTime(cur.End)
	title := cur.Title
	private := cur.Private

	if in.start != nil {
		t, perr := parseDateTime(*in.start)
		if perr != nil {
			badRequest(w, perr)
			return
		}
		start = t
	}
	if in.end != nil {
		t, perr := parseDateTime(*in.end)
		if perr != nil {
			badRequest(w, perr)
			return
		}
		end = t
	}
	if in.title != nil {
		if !lenBetween(*in.title, 1, 100) {
			writeErr(w, http.StatusBadRequest, "title must be 1-100 characters")
			return
		}
		title = *in.title
	}
	if in.private != nil {
		private = *in.private
	}
	if err := validateSlot(start, end); err != nil {
		badRequest(w, err)
		return
	}

	tx, err := a.db.Begin()
	if err != nil {
		serverError(w, err)
		return
	}
	defer tx.Rollback()

	conflict, err := roomConflict(tx, cur.RoomID, fmtT(start), fmtT(end), id)
	if err != nil {
		serverError(w, err)
		return
	}
	if conflict {
		writeErr(w, http.StatusConflict, "room is already booked at this time")
		return
	}
	used, err := userMinutesOnDay(tx, uid, start.Format(dayLayout), id)
	if err != nil {
		serverError(w, err)
		return
	}
	if used+minutesBetween(start, end) > dayLimit {
		writeErr(w, http.StatusConflict, "more than 6 hours of bookings on one day")
		return
	}
	_, err = tx.Exec(
		"UPDATE bookings SET day = ?, start = ?, end = ?, title = ?, private = ? WHERE id = ?",
		start.Format(dayLayout), fmtT(start), fmtT(end), title, boolInt(private), id,
	)
	if err != nil {
		serverError(w, err)
		return
	}
	if err := tx.Commit(); err != nil {
		serverError(w, err)
		return
	}
	updated := bookingRow{
		ID:       id,
		RoomID:   cur.RoomID,
		UserID:   uid,
		Start:    fmtT(start),
		End:      fmtT(end),
		Title:    title,
		Private:  private,
		Username: cur.Username,
	}
	writeJSON(w, http.StatusOK, updated.view(uid))
}

func (a *App) deleteBooking(w http.ResponseWriter, r *http.Request) {
	uid, _, ok := a.requireUser(w, r)
	if !ok {
		return
	}
	id, ok := pathID(r)
	if !ok {
		writeNotFound(w)
		return
	}
	cur, found, err := a.loadBooking(id)
	if err != nil {
		serverError(w, err)
		return
	}
	if !found {
		writeNotFound(w)
		return
	}
	if cur.UserID != uid {
		writeErr(w, http.StatusForbidden, "you may only delete your own bookings")
		return
	}
	if _, err := a.db.Exec("DELETE FROM bookings WHERE id = ?", id); err != nil {
		serverError(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

func (a *App) screen(w http.ResponseWriter, r *http.Request) {
	roomID, ok := pathID(r)
	if !ok {
		writeNotFound(w)
		return
	}
	day, err := dateParam(r)
	if err != nil {
		badRequest(w, err)
		return
	}
	var name string
	err = a.db.QueryRow("SELECT name FROM rooms WHERE id = ?", roomID).Scan(&name)
	if errors.Is(err, sql.ErrNoRows) {
		writeNotFound(w)
		return
	}
	if err != nil {
		serverError(w, err)
		return
	}
	rows, err := queryBookings(a.db, bookingSelect+" WHERE b.room_id = ? AND b.day = ? ORDER BY b.start, b.id", roomID, day)
	if err != nil {
		serverError(w, err)
		return
	}
	items := make([]screenItem, 0, len(rows))
	for _, row := range rows {
		v := row.view(0) // nobody is the viewer: private titles are masked
		items = append(items, screenItem{
			Start:    clock(row.Start),
			End:      clock(row.End),
			Title:    v.Title,
			BookedBy: row.Username,
		})
	}
	var buf bytes.Buffer
	if err := screenTmpl.Execute(&buf, screenData{RoomName: name, Date: day, Items: items}); err != nil {
		serverError(w, err)
		return
	}
	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	w.WriteHeader(http.StatusOK)
	_, _ = w.Write(buf.Bytes())
}

func health(w http.ResponseWriter, r *http.Request) {
	writeJSON(w, http.StatusOK, map[string]string{"status": "ok"})
}

// ---------- main ----------

func main() {
	if len(os.Args) != 3 {
		fmt.Fprintln(os.Stderr, "usage: service PORT DATADIR")
		os.Exit(2)
	}
	port, dataDir := os.Args[1], os.Args[2]

	if err := os.MkdirAll(dataDir, 0o755); err != nil {
		log.Fatalf("cannot create data dir: %v", err)
	}
	db, err := sql.Open("sqlite", filepath.Join(dataDir, "meetings.db"))
	if err != nil {
		log.Fatalf("cannot open database: %v", err)
	}
	// A single connection serializes all database work, which keeps
	// check-then-write sequences (bookings) free of races.
	db.SetMaxOpenConns(1)
	for _, stmt := range schemaStatements {
		if _, err := db.Exec(stmt); err != nil {
			log.Fatalf("schema: %v", err)
		}
	}

	app := &App{db: db, adminKey: os.Getenv("ADMIN_KEY")}

	mux := http.NewServeMux()
	mux.HandleFunc("GET /health", health)
	mux.HandleFunc("POST /register", app.handleRegister)
	mux.HandleFunc("POST /login", app.handleLogin)
	mux.HandleFunc("POST /logout", app.handleLogout)
	mux.HandleFunc("POST /rooms", app.createRoom)
	mux.HandleFunc("GET /rooms", app.listRooms)
	mux.HandleFunc("DELETE /rooms/{id}", app.deleteRoom)
	mux.HandleFunc("POST /rooms/{id}/bookings", app.createBooking)
	mux.HandleFunc("GET /rooms/{id}/bookings", app.listRoomBookings)
	mux.HandleFunc("GET /rooms/{id}/screen", app.screen)
	mux.HandleFunc("GET /bookings", app.listMyBookings)
	mux.HandleFunc("PATCH /bookings/{id}", app.updateBooking)
	mux.HandleFunc("DELETE /bookings/{id}", app.deleteBooking)
	mux.HandleFunc("/", func(w http.ResponseWriter, r *http.Request) {
		writeNotFound(w)
	})

	srv := &http.Server{
		Addr:              "127.0.0.1:" + port,
		Handler:           mux,
		ReadHeaderTimeout: 10 * time.Second,
	}
	log.Printf("listening on %s", srv.Addr)
	log.Fatal(srv.ListenAndServe())
}
```