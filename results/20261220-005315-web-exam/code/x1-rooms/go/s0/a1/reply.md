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
	"html/template"
	"io"
	"log"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"
	"unicode/utf8"

	"golang.org/x/crypto/argon2"
	_ "modernc.org/sqlite"
)

const (
	layoutDateTime = "2006-01-02T15:04"
	layoutDate     = "2006-01-02"
	dayStartMin    = 7 * 60
	dayEndMin      = 20 * 60
	maxDayMinutes  = 6 * 60
	minDuration    = 15
	maxDuration    = 4 * 60
)

var (
	usernameRe = regexp.MustCompile(`^[A-Za-z0-9_-]{3,30}$`)
	dateTimeRe = regexp.MustCompile(`^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$`)
	dateRe     = regexp.MustCompile(`^\d{4}-\d{2}-\d{2}$`)
	intRe      = regexp.MustCompile(`^[0-9]{1,9}$`)
)

const (
	argonTime    uint32 = 2
	argonMemory  uint32 = 19 * 1024
	argonThreads uint8  = 1
	argonKeyLen  uint32 = 32
)

const bookingSelect = `SELECT b.id, b.room_id, b.user_id, b.start_at, b.end_at, b.title, b.is_private, u.username
FROM bookings b JOIN users u ON u.id = b.user_id`

type server struct {
	db       *sql.DB
	adminKey string
	mu       sync.Mutex
}

type authUser struct {
	id       int64
	username string
}

type room struct {
	ID       int64  `json:"id"`
	Name     string `json:"name"`
	Capacity int64  `json:"capacity"`
}

type bookingRec struct {
	ID       int64
	RoomID   int64
	UserID   int64
	Start    string
	End      string
	Title    string
	Private  bool
	BookedBy string
}

type bookingOut struct {
	ID       int64  `json:"id"`
	RoomID   int64  `json:"room_id"`
	Start    string `json:"start"`
	End      string `json:"end"`
	Title    string `json:"title"`
	Private  bool   `json:"private"`
	BookedBy string `json:"booked_by"`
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

type querier interface {
	Exec(query string, args ...any) (sql.Result, error)
	Query(query string, args ...any) (*sql.Rows, error)
	QueryRow(query string, args ...any) *sql.Row
}

type scanner interface {
	Scan(dest ...any) error
}

var screenTmpl = template.Must(template.New("screen").Parse(`<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>{{.RoomName}} {{.Date}}</title>
</head>
<body>
<h1>{{.RoomName}}</h1>
<h2>{{.Date}}</h2>
{{if .Items}}<table>
<tr><th>Start</th><th>End</th><th>Title</th><th>Booked by</th></tr>
{{range .Items}}<tr><td>{{.Start}}</td><td>{{.End}}</td><td>{{.Title}}</td><td>{{.BookedBy}}</td></tr>
{{end}}</table>
{{else}}<p>No bookings.</p>
{{end}}</body>
</html>
`))

// ---------- generic helpers ----------

func writeJSON(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(v)
}

func writeError(w http.ResponseWriter, status int, msg string) {
	writeJSON(w, status, map[string]string{"error": msg})
}

func isNull(raw json.RawMessage) bool {
	return strings.TrimSpace(string(raw)) == "null"
}

func isUnique(err error) bool {
	return err != nil && strings.Contains(err.Error(), "UNIQUE constraint")
}

func boolInt(b bool) int64 {
	if b {
		return 1
	}
	return 0
}

func readObject(w http.ResponseWriter, r *http.Request) (map[string]json.RawMessage, error) {
	dec := json.NewDecoder(http.MaxBytesReader(w, r.Body, 1<<20))
	var m map[string]json.RawMessage
	if err := dec.Decode(&m); err != nil {
		return nil, errors.New("invalid JSON object")
	}
	if m == nil {
		return nil, errors.New("invalid JSON object")
	}
	var extra json.RawMessage
	if err := dec.Decode(&extra); err != io.EOF {
		return nil, errors.New("invalid JSON object")
	}
	return m, nil
}

func fieldString(m map[string]json.RawMessage, key string, required bool) (string, bool, error) {
	raw, ok := m[key]
	if !ok {
		if required {
			return "", false, fmt.Errorf("missing field %q", key)
		}
		return "", false, nil
	}
	var s string
	if isNull(raw) || json.Unmarshal(raw, &s) != nil {
		return "", false, fmt.Errorf("field %q must be a string", key)
	}
	return s, true, nil
}

func fieldBool(m map[string]json.RawMessage, key string, required bool) (bool, bool, error) {
	raw, ok := m[key]
	if !ok {
		if required {
			return false, false, fmt.Errorf("missing field %q", key)
		}
		return false, false, nil
	}
	var b bool
	if isNull(raw) || json.Unmarshal(raw, &b) != nil {
		return false, false, fmt.Errorf("field %q must be a boolean", key)
	}
	return b, true, nil
}

func fieldInt(m map[string]json.RawMessage, key string, required bool) (int64, bool, error) {
	raw, ok := m[key]
	if !ok {
		if required {
			return 0, false, fmt.Errorf("missing field %q", key)
		}
		return 0, false, nil
	}
	var v int64
	if isNull(raw) || json.Unmarshal(raw, &v) != nil {
		return 0, false, fmt.Errorf("field %q must be an integer", key)
	}
	return v, true, nil
}

func validText(s string, max int) bool {
	n := utf8.RuneCountInString(s)
	return n >= 1 && n <= max
}

func parseIntParam(s string, min, max int64) (int64, bool) {
	if !intRe.MatchString(s) {
		return 0, false
	}
	v, err := strconv.ParseInt(s, 10, 64)
	if err != nil || v < min || v > max {
		return 0, false
	}
	return v, true
}

func parseDateTime(s string) (time.Time, bool) {
	if !dateTimeRe.MatchString(s) {
		return time.Time{}, false
	}
	t, err := time.Parse(layoutDateTime, s)
	return t, err == nil
}

func dateParam(r *http.Request) (time.Time, error) {
	q := r.URL.Query()
	if !q.Has("date") {
		return time.Time{}, errors.New("date is required")
	}
	s := q.Get("date")
	if !dateRe.MatchString(s) {
		return time.Time{}, errors.New("invalid date")
	}
	t, err := time.Parse(layoutDate, s)
	if err != nil {
		return time.Time{}, errors.New("invalid date")
	}
	return t, nil
}

func dayRange(day time.Time) (string, string) {
	from := day.Format(layoutDate) + "T00:00"
	to := day.AddDate(0, 0, 1).Format(layoutDate) + "T00:00"
	return from, to
}

func pathID(r *http.Request) (int64, bool) {
	v, err := strconv.ParseInt(r.PathValue("id"), 10, 64)
	if err != nil || v < 1 {
		return 0, false
	}
	return v, true
}

func validateSlot(start, end time.Time) error {
	if start.Format(layoutDate) != end.Format(layoutDate) {
		return errors.New("booking must start and end on the same day")
	}
	if start.Minute()%15 != 0 || end.Minute()%15 != 0 {
		return errors.New("times must be full quarter hours")
	}
	sm := start.Hour()*60 + start.Minute()
	em := end.Hour()*60 + end.Minute()
	if sm < dayStartMin || em > dayEndMin {
		return errors.New("bookings must lie between 07:00 and 20:00")
	}
	d := int(end.Sub(start) / time.Minute)
	if d < minDuration || d > maxDuration {
		return errors.New("booking must last between 15 minutes and 4 hours")
	}
	return nil
}

func roomExists(q querier, id int64) (bool, error) {
	var n int
	err := q.QueryRow(`SELECT COUNT(*) FROM rooms WHERE id = ?`, id).Scan(&n)
	return n > 0, err
}

// userMinutes returns the total minutes of the user's bookings within [from, to), excluding one booking.
func userMinutes(q querier, userID int64, from, to string, exclude int64) (int, error) {
	rows, err := q.Query(`SELECT start_at, end_at FROM bookings
		WHERE user_id = ? AND start_at >= ? AND start_at < ? AND id <> ?`, userID, from, to, exclude)
	if err != nil {
		return 0, err
	}
	defer rows.Close()
	total := 0
	for rows.Next() {
		var st, en string
		if err := rows.Scan(&st, &en); err != nil {
			return 0, err
		}
		s, err1 := time.Parse(layoutDateTime, st)
		e, err2 := time.Parse(layoutDateTime, en)
		if err1 != nil || err2 != nil {
			return 0, errors.New("corrupt booking time")
		}
		total += int(e.Sub(s) / time.Minute)
	}
	return total, rows.Err()
}

// roomBusy reports whether another booking of the room overlaps [start, end).
func roomBusy(q querier, roomID, exclude int64, start, end string) (bool, error) {
	var n int
	err := q.QueryRow(`SELECT COUNT(*) FROM bookings
		WHERE room_id = ? AND id <> ? AND start_at < ? AND end_at > ?`,
		roomID, exclude, end, start).Scan(&n)
	return n > 0, err
}

func scanBooking(sc scanner) (bookingRec, error) {
	var b bookingRec
	var priv int64
	err := sc.Scan(&b.ID, &b.RoomID, &b.UserID, &b.Start, &b.End, &b.Title, &priv, &b.BookedBy)
	b.Private = priv != 0
	return b, err
}

func loadBooking(q querier, id int64) (bookingRec, bool, error) {
	b, err := scanBooking(q.QueryRow(bookingSelect+` WHERE b.id = ?`, id))
	if errors.Is(err, sql.ErrNoRows) {
		return bookingRec{}, false, nil
	}
	if err != nil {
		return bookingRec{}, false, err
	}
	return b, true, nil
}

func queryBookings(q querier, query string, args ...any) ([]bookingRec, error) {
	rows, err := q.Query(query, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	list := []bookingRec{}
	for rows.Next() {
		b, err := scanBooking(rows)
		if err != nil {
			return nil, err
		}
		list = append(list, b)
	}
	return list, rows.Err()
}

func toOut(b bookingRec, viewer int64) bookingOut {
	title := b.Title
	if b.Private && b.UserID != viewer {
		title = "Private"
	}
	return bookingOut{
		ID:       b.ID,
		RoomID:   b.RoomID,
		Start:    b.Start,
		End:      b.End,
		Title:    title,
		Private:  b.Private,
		BookedBy: b.BookedBy,
	}
}

// ---------- passwords and tokens ----------

func hashPassword(pw string) (string, error) {
	salt := make([]byte, 16)
	if _, err := rand.Read(salt); err != nil {
		return "", err
	}
	key := argon2.IDKey([]byte(pw), salt, argonTime, argonMemory, argonThreads, argonKeyLen)
	return "argon2id$" + base64.RawStdEncoding.EncodeToString(salt) + "$" +
		base64.RawStdEncoding.EncodeToString(key), nil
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

func newToken() (string, error) {
	b := make([]byte, 32)
	if _, err := rand.Read(b); err != nil {
		return "", err
	}
	return base64.RawURLEncoding.EncodeToString(b), nil
}

func bearerToken(r *http.Request) string {
	h := r.Header.Get("Authorization")
	if len(h) < 8 || !strings.EqualFold(h[:7], "Bearer ") {
		return ""
	}
	return strings.TrimSpace(h[7:])
}

func (s *server) authenticate(r *http.Request) (*authUser, bool) {
	token := bearerToken(r)
	if token == "" {
		return nil, false
	}
	var u authUser
	err := s.db.QueryRow(`SELECT u.id, u.username FROM sessions s
		JOIN users u ON u.id = s.user_id WHERE s.token = ?`, token).Scan(&u.id, &u.username)
	if err != nil {
		return nil, false
	}
	return &u, true
}

type userHandler func(http.ResponseWriter, *http.Request, *authUser)

func (s *server) user(h userHandler) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		u, ok := s.authenticate(r)
		if !ok {
			writeError(w, http.StatusUnauthorized, "login required")
			return
		}
		h(w, r, u)
	}
}

func (s *server) manager(h http.HandlerFunc) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		key := r.Header.Get("X-Admin-Key")
		if s.adminKey == "" || subtle.ConstantTimeCompare([]byte(key), []byte(s.adminKey)) != 1 {
			writeError(w, http.StatusForbidden, "forbidden")
			return
		}
		h(w, r)
	}
}

// ---------- access handlers ----------

func (s *server) register(w http.ResponseWriter, r *http.Request) {
	m, err := readObject(w, r)
	if err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	username, _, err := fieldString(m, "username", true)
	if err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	password, _, err := fieldString(m, "password", true)
	if err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	if !usernameRe.MatchString(username) {
		writeError(w, http.StatusBadRequest, "invalid username")
		return
	}
	pl := utf8.RuneCountInString(password)
	if pl < 8 || pl > 100 {
		writeError(w, http.StatusBadRequest, "password must be 8-100 characters")
		return
	}
	hash, err := hashPassword(password)
	if err != nil {
		writeError(w, http.StatusInternalServerError, "internal error")
		return
	}
	res, err := s.db.Exec(`INSERT INTO users (username, password_hash) VALUES (?, ?)`, username, hash)
	if err != nil {
		if isUnique(err) {
			writeError(w, http.StatusConflict, "username taken")
			return
		}
		writeError(w, http.StatusInternalServerError, "internal error")
		return
	}
	id, _ := res.LastInsertId()
	writeJSON(w, http.StatusCreated, map[string]any{"id": id, "username": username})
}

func (s *server) login(w http.ResponseWriter, r *http.Request) {
	m, err := readObject(w, r)
	if err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	username, _, err := fieldString(m, "username", true)
	if err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	password, _, err := fieldString(m, "password", true)
	if err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	var id int64
	var hash string
	err = s.db.QueryRow(`SELECT id, password_hash FROM users WHERE username = ?`, username).Scan(&id, &hash)
	if errors.Is(err, sql.ErrNoRows) {
		writeError(w, http.StatusUnauthorized, "wrong username or password")
		return
	}
	if err != nil {
		writeError(w, http.StatusInternalServerError, "internal error")
		return
	}
	if !verifyPassword(password, hash) {
		writeError(w, http.StatusUnauthorized, "wrong username or password")
		return
	}
	token, err := newToken()
	if err != nil {
		writeError(w, http.StatusInternalServerError, "internal error")
		return
	}
	if _, err := s.db.Exec(`INSERT INTO sessions (token, user_id) VALUES (?, ?)`, token, id); err != nil {
		writeError(w, http.StatusInternalServerError, "internal error")
		return
	}
	writeJSON(w, http.StatusOK, map[string]string{"token": token})
}

func (s *server) logout(w http.ResponseWriter, r *http.Request, _ *authUser) {
	if _, err := s.db.Exec(`DELETE FROM sessions WHERE token = ?`, bearerToken(r)); err != nil {
		writeError(w, http.StatusInternalServerError, "internal error")
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

// ---------- room handlers ----------

func (s *server) createRoom(w http.ResponseWriter, r *http.Request) {
	m, err := readObject(w, r)
	if err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	name, _, err := fieldString(m, "name", true)
	if err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	capacity, _, err := fieldInt(m, "capacity", true)
	if err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	if !validText(name, 60) {
		writeError(w, http.StatusBadRequest, "name must be 1-60 characters")
		return
	}
	if capacity < 1 || capacity > 500 {
		writeError(w, http.StatusBadRequest, "capacity must be between 1 and 500")
		return
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	res, err := s.db.Exec(`INSERT INTO rooms (name, capacity) VALUES (?, ?)`, name, capacity)
	if err != nil {
		if isUnique(err) {
			writeError(w, http.StatusConflict, "room name already exists")
			return
		}
		writeError(w, http.StatusInternalServerError, "internal error")
		return
	}
	id, _ := res.LastInsertId()
	writeJSON(w, http.StatusCreated, room{ID: id, Name: name, Capacity: capacity})
}

func (s *server) listRooms(w http.ResponseWriter, r *http.Request, _ *authUser) {
	q := r.URL.Query()
	var where []string
	var args []any
	if q.Has("people") {
		p, ok := parseIntParam(q.Get("people"), 1, 500)
		if !ok {
			writeError(w, http.StatusBadRequest, "people must be between 1 and 500")
			return
		}
		where = append(where, "capacity >= ?")
		args = append(args, p)
	}
	hasFrom, hasTo := q.Has("free_from"), q.Has("free_to")
	if hasFrom != hasTo {
		writeError(w, http.StatusBadRequest, "free_from and free_to must be given together")
		return
	}
	if hasFrom {
		from, ok1 := parseDateTime(q.Get("free_from"))
		to, ok2 := parseDateTime(q.Get("free_to"))
		if !ok1 || !ok2 {
			writeError(w, http.StatusBadRequest, "invalid free_from or free_to")
			return
		}
		if !from.Before(to) {
			writeError(w, http.StatusBadRequest, "free_from must be before free_to")
			return
		}
		where = append(where, "NOT EXISTS (SELECT 1 FROM bookings b WHERE b.room_id = rooms.id AND b.start_at < ? AND b.end_at > ?)")
		args = append(args, to.Format(layoutDateTime), from.Format(layoutDateTime))
	}
	query := "SELECT id, name, capacity FROM rooms"
	if len(where) > 0 {
		query += " WHERE " + strings.Join(where, " AND ")
	}
	query += " ORDER BY name"
	rows, err := s.db.Query(query, args...)
	if err != nil {
		writeError(w, http.StatusInternalServerError, "internal error")
		return
	}
	defer rows.Close()
	rooms := []room{}
	for rows.Next() {
		var rm room
		if err := rows.Scan(&rm.ID, &rm.Name, &rm.Capacity); err != nil {
			writeError(w, http.StatusInternalServerError, "internal error")
			return
		}
		rooms = append(rooms, rm)
	}
	if err := rows.Err(); err != nil {
		writeError(w, http.StatusInternalServerError, "internal error")
		return
	}
	writeJSON(w, http.StatusOK, rooms)
}

func (s *server) deleteRoom(w http.ResponseWriter, r *http.Request) {
	id, ok := pathID(r)
	if !ok {
		writeError(w, http.StatusNotFound, "room not found")
		return
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	tx, err := s.db.Begin()
	if err != nil {
		writeError(w, http.StatusInternalServerError, "internal error")
		return
	}
	defer tx.Rollback()
	res, err := tx.Exec(`DELETE FROM rooms WHERE id = ?`, id)
	if err != nil {
		writeError(w, http.StatusInternalServerError, "internal error")
		return
	}
	n, _ := res.RowsAffected()
	if n == 0 {
		writeError(w, http.StatusNotFound, "room not found")
		return
	}
	if _, err := tx.Exec(`DELETE FROM bookings WHERE room_id = ?`, id); err != nil {
		writeError(w, http.StatusInternalServerError, "internal error")
		return
	}
	if err := tx.Commit(); err != nil {
		writeError(w, http.StatusInternalServerError, "internal error")
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

// ---------- booking handlers ----------

func (s *server) createBooking(w http.ResponseWriter, r *http.Request, u *authUser) {
	roomID, ok := pathID(r)
	if !ok {
		writeError(w, http.StatusNotFound, "room not found")
		return
	}
	m, err := readObject(w, r)
	if err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	startS, _, err := fieldString(m, "start", true)
	if err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	endS, _, err := fieldString(m, "end", true)
	if err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	title, _, err := fieldString(m, "title", true)
	if err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	private, _, err := fieldBool(m, "private", false)
	if err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	weeks, hasWeeks, err := fieldInt(m, "weeks", false)
	if err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	if !hasWeeks {
		weeks = 1
	}
	if weeks < 1 || weeks > 12 {
		writeError(w, http.StatusBadRequest, "weeks must be between 1 and 12")
		return
	}
	if !validText(title, 100) {
		writeError(w, http.StatusBadRequest, "title must be 1-100 characters")
		return
	}
	start, ok := parseDateTime(startS)
	if !ok {
		writeError(w, http.StatusBadRequest, "invalid start")
		return
	}
	end, ok := parseDateTime(endS)
	if !ok {
		writeError(w, http.StatusBadRequest, "invalid end")
		return
	}
	if err := validateSlot(start, end); err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	dur := int(end.Sub(start) / time.Minute)

	s.mu.Lock()
	defer s.mu.Unlock()
	tx, err := s.db.Begin()
	if err != nil {
		writeError(w, http.StatusInternalServerError, "internal error")
		return
	}
	defer tx.Rollback()

	exists, err := roomExists(tx, roomID)
	if err != nil {
		writeError(w, http.StatusInternalServerError, "internal error")
		return
	}
	if !exists {
		writeError(w, http.StatusNotFound, "room not found")
		return
	}

	out := []bookingOut{}
	for i := int64(0); i < weeks; i++ {
		st := start.AddDate(0, 0, int(7*i))
		en := end.AddDate(0, 0, int(7*i))
		stS := st.Format(layoutDateTime)
		enS := en.Format(layoutDateTime)

		from, to := dayRange(st)
		used, err := userMinutes(tx, u.id, from, to, 0)
		if err != nil {
			writeError(w, http.StatusInternalServerError, "internal error")
			return
		}
		if used+dur > maxDayMinutes {
			writeError(w, http.StatusConflict, "more than 6 hours of bookings on one day")
			return
		}
		busy, err := roomBusy(tx, roomID, 0, stS, enS)
		if err != nil {
			writeError(w, http.StatusInternalServerError, "internal error")
			return
		}
		if busy {
			writeError(w, http.StatusConflict, "room already booked at this time")
			return
		}
		res, err := tx.Exec(`INSERT INTO bookings (room_id, user_id, start_at, end_at, title, is_private)
			VALUES (?, ?, ?, ?, ?, ?)`, roomID, u.id, stS, enS, title, boolInt(private))
		if err != nil {
			writeError(w, http.StatusInternalServerError, "internal error")
			return
		}
		id, _ := res.LastInsertId()
		out = append(out, bookingOut{
			ID:       id,
			RoomID:   roomID,
			Start:    stS,
			End:      enS,
			Title:    title,
			Private:  private,
			BookedBy: u.username,
		})
	}
	if err := tx.Commit(); err != nil {
		writeError(w, http.StatusInternalServerError, "internal error")
		return
	}
	writeJSON(w, http.StatusCreated, out)
}

func (s *server) roomBookings(w http.ResponseWriter, r *http.Request, u *authUser) {
	day, err := dateParam(r)
	if err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	id, ok := pathID(r)
	if !ok {
		writeError(w, http.StatusNotFound, "room not found")
		return
	}
	exists, err := roomExists(s.db, id)
	if err != nil {
		writeError(w, http.StatusInternalServerError, "internal error")
		return
	}
	if !exists {
		writeError(w, http.StatusNotFound, "room not found")
		return
	}
	from, to := dayRange(day)
	list, err := queryBookings(s.db, bookingSelect+` WHERE b.room_id = ? AND b.start_at >= ? AND b.start_at < ?
		ORDER BY b.start_at, b.id`, id, from, to)
	if err != nil {
		writeError(w, http.StatusInternalServerError, "internal error")
		return
	}
	out := make([]bookingOut, 0, len(list))
	for _, b := range list {
		out = append(out, toOut(b, u.id))
	}
	writeJSON(w, http.StatusOK, out)
}

func (s *server) myBookings(w http.ResponseWriter, r *http.Request, u *authUser) {
	q := r.URL.Query()
	mode := "start"
	if q.Has("sort") {
		mode = q.Get("sort")
		if mode != "start" && mode != "-start" && mode != "title" {
			writeError(w, http.StatusBadRequest, "sort must be start, -start or title")
			return
		}
	}
	needle := strings.ToLower(q.Get("q"))
	list, err := queryBookings(s.db, bookingSelect+` WHERE b.user_id = ?`, u.id)
	if err != nil {
		writeError(w, http.StatusInternalServerError, "internal error")
		return
	}
	filtered := make([]bookingRec, 0, len(list))
	for _, b := range list {
		if needle != "" && !strings.Contains(strings.ToLower(b.Title), needle) {
			continue
		}
		filtered = append(filtered, b)
	}
	sort.Slice(filtered, func(i, j int) bool {
		a, b := filtered[i], filtered[j]
		switch mode {
		case "title":
			if a.Title != b.Title {
				return a.Title < b.Title
			}
			if a.Start != b.Start {
				return a.Start < b.Start
			}
		case "-start":
			if a.Start != b.Start {
				return a.Start > b.Start
			}
		default:
			if a.Start != b.Start {
				return a.Start < b.Start
			}
		}
		return a.ID < b.ID
	})
	out := make([]bookingOut, 0, len(filtered))
	for _, b := range filtered {
		out = append(out, toOut(b, u.id))
	}
	writeJSON(w, http.StatusOK, out)
}

func (s *server) updateBooking(w http.ResponseWriter, r *http.Request, u *authUser) {
	id, ok := pathID(r)
	if !ok {
		writeError(w, http.StatusNotFound, "booking not found")
		return
	}
	m, err := readObject(w, r)
	if err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	startS, hasStart, err := fieldString(m, "start", false)
	if err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	endS, hasEnd, err := fieldString(m, "end", false)
	if err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	title, hasTitle, err := fieldString(m, "title", false)
	if err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	private, hasPrivate, err := fieldBool(m, "private", false)
	if err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	if hasTitle && !validText(title, 100) {
		writeError(w, http.StatusBadRequest, "title must be 1-100 characters")
		return
	}
	var newStart, newEnd time.Time
	if hasStart {
		t, ok := parseDateTime(startS)
		if !ok {
			writeError(w, http.StatusBadRequest, "invalid start")
			return
		}
		newStart = t
	}
	if hasEnd {
		t, ok := parseDateTime(endS)
		if !ok {
			writeError(w, http.StatusBadRequest, "invalid end")
			return
		}
		newEnd = t
	}

	s.mu.Lock()
	defer s.mu.Unlock()
	tx, err := s.db.Begin()
	if err != nil {
		writeError(w, http.StatusInternalServerError, "internal error")
		return
	}
	defer tx.Rollback()

	b, found, err := loadBooking(tx, id)
	if err != nil {
		writeError(w, http.StatusInternalServerError, "internal error")
		return
	}
	if !found {
		writeError(w, http.StatusNotFound, "booking not found")
		return
	}
	if b.UserID != u.id {
		writeError(w, http.StatusForbidden, "not your booking")
		return
	}

	st, _ := time.Parse(layoutDateTime, b.Start)
	en, _ := time.Parse(layoutDateTime, b.End)
	if hasStart {
		st = newStart
	}
	if hasEnd {
		en = newEnd
	}
	if hasTitle {
		b.Title = title
	}
	if hasPrivate {
		b.Private = private
	}
	if err := validateSlot(st, en); err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	stS := st.Format(layoutDateTime)
	enS := en.Format(layoutDateTime)
	dur := int(en.Sub(st) / time.Minute)

	from, to := dayRange(st)
	used, err := userMinutes(tx, u.id, from, to, id)
	if err != nil {
		writeError(w, http.StatusInternalServerError, "internal error")
		return
	}
	if used+dur > maxDayMinutes {
		writeError(w, http.StatusConflict, "more than 6 hours of bookings on one day")
		return
	}
	busy, err := roomBusy(tx, b.RoomID, id, stS, enS)
	if err != nil {
		writeError(w, http.StatusInternalServerError, "internal error")
		return
	}
	if busy {
		writeError(w, http.StatusConflict, "room already booked at this time")
		return
	}
	if _, err := tx.Exec(`UPDATE bookings SET start_at = ?, end_at = ?, title = ?, is_private = ? WHERE id = ?`,
		stS, enS, b.Title, boolInt(b.Private), id); err != nil {
		writeError(w, http.StatusInternalServerError, "internal error")
		return
	}
	if err := tx.Commit(); err != nil {
		writeError(w, http.StatusInternalServerError, "internal error")
		return
	}
	b.Start = stS
	b.End = enS
	writeJSON(w, http.StatusOK, toOut(b, u.id))
}

func (s *server) deleteBooking(w http.ResponseWriter, r *http.Request, u *authUser) {
	id, ok := pathID(r)
	if !ok {
		writeError(w, http.StatusNotFound, "booking not found")
		return
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	b, found, err := loadBooking(s.db, id)
	if err != nil {
		writeError(w, http.StatusInternalServerError, "internal error")
		return
	}
	if !found {
		writeError(w, http.StatusNotFound, "booking not found")
		return
	}
	if b.UserID != u.id {
		writeError(w, http.StatusForbidden, "not your booking")
		return
	}
	if _, err := s.db.Exec(`DELETE FROM bookings WHERE id = ?`, id); err != nil {
		writeError(w, http.StatusInternalServerError, "internal error")
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

// ---------- screen ----------

func (s *server) screen(w http.ResponseWriter, r *http.Request) {
	id, ok := pathID(r)
	if !ok {
		writeError(w, http.StatusNotFound, "room not found")
		return
	}
	day, err := dateParam(r)
	if err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	var name string
	err = s.db.QueryRow(`SELECT name FROM rooms WHERE id = ?`, id).Scan(&name)
	if errors.Is(err, sql.ErrNoRows) {
		writeError(w, http.StatusNotFound, "room not found")
		return
	}
	if err != nil {
		writeError(w, http.StatusInternalServerError, "internal error")
		return
	}
	from, to := dayRange(day)
	list, err := queryBookings(s.db, bookingSelect+` WHERE b.room_id = ? AND b.start_at >= ? AND b.start_at < ?
		ORDER BY b.start_at, b.id`, id, from, to)
	if err != nil {
		writeError(w, http.StatusInternalServerError, "internal error")
		return
	}
	items := []screenItem{}
	for _, b := range list {
		title := b.Title
		if b.Private {
			title = "Private"
		}
		items = append(items, screenItem{
			Start:    b.Start[11:],
			End:      b.End[11:],
			Title:    title,
			BookedBy: b.BookedBy,
		})
	}
	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	w.WriteHeader(http.StatusOK)
	_ = screenTmpl.Execute(w, screenData{
		RoomName: name,
		Date:     day.Format(layoutDate),
		Items:    items,
	})
}

// ---------- setup ----------

func initSchema(db *sql.DB) error {
	stmts := []string{
		`CREATE TABLE IF NOT EXISTS users (
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			username TEXT NOT NULL UNIQUE,
			password_hash TEXT NOT NULL)`,
		`CREATE TABLE IF NOT EXISTS sessions (
			token TEXT PRIMARY KEY,
			user_id INTEGER NOT NULL REFERENCES users(id))`,
		`CREATE TABLE IF NOT EXISTS rooms (
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			name TEXT NOT NULL UNIQUE,
			capacity INTEGER NOT NULL)`,
		`CREATE TABLE IF NOT EXISTS bookings (
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			room_id INTEGER NOT NULL,
			user_id INTEGER NOT NULL,
			start_at TEXT NOT NULL,
			end_at TEXT NOT NULL,
			title TEXT NOT NULL,
			is_private INTEGER NOT NULL DEFAULT 0)`,
		`CREATE INDEX IF NOT EXISTS bookings_room_idx ON bookings(room_id, start_at)`,
		`CREATE INDEX IF NOT EXISTS bookings_user_idx ON bookings(user_id, start_at)`,
	}
	for _, st := range stmts {
		if _, err := db.Exec(st); err != nil {
			return err
		}
	}
	return nil
}

func main() {
	if len(os.Args) < 3 {
		log.Fatal("usage: service PORT DATADIR")
	}
	port := os.Args[1]
	dataDir := os.Args[2]

	if err := os.MkdirAll(dataDir, 0o755); err != nil {
		log.Fatal(err)
	}
	db, err := sql.Open("sqlite", filepath.Join(dataDir, "meetings.db"))
	if err != nil {
		log.Fatal(err)
	}
	db.SetMaxOpenConns(1)
	db.SetMaxIdleConns(1)
	db.SetConnMaxLifetime(0)

	for _, p := range []string{
		"PRAGMA busy_timeout = 5000",
		"PRAGMA journal_mode = WAL",
		"PRAGMA foreign_keys = ON",
		"PRAGMA synchronous = NORMAL",
	} {
		if _, err := db.Exec(p); err != nil {
			log.Fatal(err)
		}
	}
	if err := initSchema(db); err != nil {
		log.Fatal(err)
	}

	srv := &server{db: db, adminKey: os.Getenv("ADMIN_KEY")}

	mux := http.NewServeMux()
	mux.HandleFunc("GET /health", func(w http.ResponseWriter, r *http.Request) {
		writeJSON(w, http.StatusOK, map[string]string{"status": "ok"})
	})
	mux.HandleFunc("POST /register", srv.register)
	mux.HandleFunc("POST /login", srv.login)
	mux.HandleFunc("POST /logout", srv.user(srv.logout))

	mux.HandleFunc("POST /rooms", srv.manager(srv.createRoom))
	mux.HandleFunc("GET /rooms", srv.user(srv.listRooms))
	mux.HandleFunc("DELETE /rooms/{id}", srv.manager(srv.deleteRoom))

	mux.HandleFunc("POST /rooms/{id}/bookings", srv.user(srv.createBooking))
	mux.HandleFunc("GET /rooms/{id}/bookings", srv.user(srv.roomBookings))
	mux.HandleFunc("GET /rooms/{id}/screen", srv.screen)

	mux.HandleFunc("GET /bookings", srv.user(srv.myBookings))
	mux.HandleFunc("PATCH /bookings/{id}", srv.user(srv.updateBooking))
	mux.HandleFunc("DELETE /bookings/{id}", srv.user(srv.deleteBooking))

	httpSrv := &http.Server{
		Addr:              "127.0.0.1:" + port,
		Handler:           mux,
		ReadHeaderTimeout: 10 * time.Second,
	}
	log.Fatal(httpSrv.ListenAndServe())
}
```