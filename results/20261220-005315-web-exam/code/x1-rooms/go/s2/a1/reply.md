```go
package main

import (
	"bytes"
	"crypto/rand"
	"crypto/subtle"
	"database/sql"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"html"
	"io"
	"log"
	"net"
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

	_ "modernc.org/sqlite"
	"golang.org/x/crypto/argon2"
)

const (
	tsLayout      = "2006-01-02T15:04"
	dateLayout    = "2006-01-02"
	maxBodyBytes  = 1 << 20
	maxDayMinutes = 6 * 60
	minDayStart   = 7 * 60
	maxDayEnd     = 20 * 60

	argonTime    = 2
	argonMemory  = 16 * 1024
	argonThreads = 1
	argonKeyLen  = 32
)

var (
	db         *sql.DB
	writeMu    sync.Mutex // serializes all write operations
	adminKey   string
	usernameRe = regexp.MustCompile(`^[A-Za-z0-9_-]{3,30}$`)
	tsRe       = regexp.MustCompile(`^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$`)
	dateRe     = regexp.MustCompile(`^\d{4}-\d{2}-\d{2}$`)
)

type querier interface {
	Query(query string, args ...any) (*sql.Rows, error)
	QueryRow(query string, args ...any) *sql.Row
	Exec(query string, args ...any) (sql.Result, error)
}

type handler func(w http.ResponseWriter, r *http.Request, id string)

type room struct {
	ID       int64  `json:"id"`
	Name     string `json:"name"`
	Capacity int64  `json:"capacity"`
}

type bookingRow struct {
	id       int64
	roomID   int64
	userID   int64
	start    string
	end      string
	title    string
	private  bool
	username string
}

type bookingDTO struct {
	ID       int64  `json:"id"`
	RoomID   int64  `json:"room_id"`
	Start    string `json:"start"`
	End      string `json:"end"`
	Title    string `json:"title"`
	Private  bool   `json:"private"`
	BookedBy string `json:"booked_by"`
}

type authUser struct {
	id       int64
	username string
	token    string
}

const bookingSelect = `SELECT b.id, b.room_id, b.user_id, b.start_at, b.end_at, b.title, b.private, u.username
FROM bookings b JOIN users u ON u.id = b.user_id`

func main() {
	if len(os.Args) != 3 {
		fmt.Fprintln(os.Stderr, "usage: service PORT DATADIR")
		os.Exit(2)
	}
	port, dataDir := os.Args[1], os.Args[2]
	adminKey = os.Getenv("ADMIN_KEY")

	if err := os.MkdirAll(dataDir, 0o755); err != nil {
		log.Fatalf("data dir: %v", err)
	}
	var err error
	db, err = sql.Open("sqlite", filepath.Join(dataDir, "meeting.db"))
	if err != nil {
		log.Fatalf("open db: %v", err)
	}
	db.SetMaxOpenConns(1)
	if err := initDB(); err != nil {
		log.Fatalf("init db: %v", err)
	}

	ln, err := net.Listen("tcp", "127.0.0.1:"+port)
	if err != nil {
		log.Fatalf("listen: %v", err)
	}
	srv := &http.Server{Handler: http.HandlerFunc(router), ReadHeaderTimeout: 10 * time.Second}
	log.Fatal(srv.Serve(ln))
}

func initDB() error {
	stmts := []string{
		"PRAGMA busy_timeout = 5000",
		"PRAGMA foreign_keys = ON",
		"PRAGMA journal_mode = WAL",
		`CREATE TABLE IF NOT EXISTS users (
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			username TEXT NOT NULL UNIQUE,
			pass_hash TEXT NOT NULL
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
			start_at TEXT NOT NULL,
			end_at TEXT NOT NULL,
			title TEXT NOT NULL,
			private INTEGER NOT NULL DEFAULT 0
		)`,
		`CREATE INDEX IF NOT EXISTS idx_bookings_room ON bookings(room_id, start_at)`,
		`CREATE INDEX IF NOT EXISTS idx_bookings_user ON bookings(user_id, start_at)`,
	}
	for _, s := range stmts {
		if _, err := db.Exec(s); err != nil {
			return fmt.Errorf("%s: %w", s, err)
		}
	}
	return nil
}

// ---------- routing ----------

func router(w http.ResponseWriter, r *http.Request) {
	p := strings.Split(strings.TrimPrefix(r.URL.Path, "/"), "/")
	var routes map[string]handler
	id := ""
	switch {
	case len(p) == 1 && p[0] == "health":
		routes = map[string]handler{http.MethodGet: handleHealth}
	case len(p) == 1 && p[0] == "register":
		routes = map[string]handler{http.MethodPost: handleRegister}
	case len(p) == 1 && p[0] == "login":
		routes = map[string]handler{http.MethodPost: handleLogin}
	case len(p) == 1 && p[0] == "logout":
		routes = map[string]handler{http.MethodPost: handleLogout}
	case len(p) == 1 && p[0] == "rooms":
		routes = map[string]handler{http.MethodGet: handleRoomsList, http.MethodPost: handleRoomCreate}
	case len(p) == 2 && p[0] == "rooms":
		id = p[1]
		routes = map[string]handler{http.MethodDelete: handleRoomDelete}
	case len(p) == 3 && p[0] == "rooms" && p[2] == "bookings":
		id = p[1]
		routes = map[string]handler{http.MethodGet: handleRoomBookings, http.MethodPost: handleBookingCreate}
	case len(p) == 3 && p[0] == "rooms" && p[2] == "screen":
		id = p[1]
		routes = map[string]handler{http.MethodGet: handleScreen}
	case len(p) == 1 && p[0] == "bookings":
		routes = map[string]handler{http.MethodGet: handleBookingsList}
	case len(p) == 2 && p[0] == "bookings":
		id = p[1]
		routes = map[string]handler{http.MethodPatch: handleBookingPatch, http.MethodDelete: handleBookingDelete}
	default:
		writeErr(w, http.StatusNotFound, "not found")
		return
	}
	h, ok := routes[r.Method]
	if !ok {
		writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
		return
	}
	h(w, r, id)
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

func readObject(w http.ResponseWriter, r *http.Request) (map[string]any, bool) {
	raw, err := io.ReadAll(http.MaxBytesReader(w, r.Body, maxBodyBytes))
	if err != nil {
		writeErr(w, http.StatusBadRequest, "cannot read body")
		return nil, false
	}
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.UseNumber()
	var v any
	if err := dec.Decode(&v); err != nil {
		writeErr(w, http.StatusBadRequest, "invalid JSON")
		return nil, false
	}
	if _, err := dec.Token(); err != io.EOF {
		writeErr(w, http.StatusBadRequest, "invalid JSON")
		return nil, false
	}
	m, ok := v.(map[string]any)
	if !ok {
		writeErr(w, http.StatusBadRequest, "body must be a JSON object")
		return nil, false
	}
	return m, true
}

// strField returns the value, whether it is present, and whether it is a valid string.
func strField(m map[string]any, key string) (string, bool, bool) {
	v, ok := m[key]
	if !ok {
		return "", false, true
	}
	s, ok := v.(string)
	return s, true, ok
}

// reqStr returns the string if it is present and valid.
func reqStr(m map[string]any, key string) (string, bool) {
	s, p, v := strField(m, key)
	return s, p && v
}

func boolField(m map[string]any, key string) (bool, bool, bool) {
	v, ok := m[key]
	if !ok {
		return false, false, true
	}
	b, ok := v.(bool)
	return b, true, ok
}

func intField(m map[string]any, key string) (int64, bool, bool) {
	v, ok := m[key]
	if !ok {
		return 0, false, true
	}
	n, ok := v.(json.Number)
	if !ok {
		return 0, true, false
	}
	i, err := strconv.ParseInt(n.String(), 10, 64)
	if err != nil {
		return 0, true, false
	}
	return i, true, true
}

func parseID(s string) (int64, bool) {
	id, err := strconv.ParseInt(s, 10, 64)
	return id, err == nil
}

func parseTS(s string) (time.Time, bool) {
	if !tsRe.MatchString(s) {
		return time.Time{}, false
	}
	t, err := time.Parse(tsLayout, s)
	return t, err == nil
}

func parseDate(s string) (time.Time, bool) {
	if !dateRe.MatchString(s) {
		return time.Time{}, false
	}
	t, err := time.Parse(dateLayout, s)
	return t, err == nil
}

func fmtTS(t time.Time) string {
	return t.Format(tsLayout)
}

func clock(s string) string {
	t, err := time.Parse(tsLayout, s)
	if err != nil {
		return s
	}
	return t.Format("15:04")
}

// parseSlot validates a booking slot and returns its start and end.
func parseSlot(startS, endS string) (time.Time, time.Time, bool) {
	s, ok := parseTS(startS)
	if !ok {
		return time.Time{}, time.Time{}, false
	}
	e, ok := parseTS(endS)
	if !ok {
		return time.Time{}, time.Time{}, false
	}
	if s.Format(dateLayout) != e.Format(dateLayout) {
		return time.Time{}, time.Time{}, false
	}
	if s.Minute()%15 != 0 || e.Minute()%15 != 0 {
		return time.Time{}, time.Time{}, false
	}
	sm := s.Hour()*60 + s.Minute()
	em := e.Hour()*60 + e.Minute()
	if sm < minDayStart || em > maxDayEnd {
		return time.Time{}, time.Time{}, false
	}
	d := e.Sub(s)
	if d < 15*time.Minute || d > 4*time.Hour {
		return time.Time{}, time.Time{}, false
	}
	return s, e, true
}

func validTitle(t string) bool {
	n := utf8.RuneCountInString(t)
	return n >= 1 && n <= 100
}

func boolToInt(b bool) int {
	if b {
		return 1
	}
	return 0
}

func newToken() (string, error) {
	b := make([]byte, 32)
	if _, err := rand.Read(b); err != nil {
		return "", err
	}
	return hex.EncodeToString(b), nil
}

func hashPassword(pw string) (string, error) {
	salt := make([]byte, 16)
	if _, err := rand.Read(salt); err != nil {
		return "", err
	}
	key := argon2.IDKey([]byte(pw), salt, argonTime, argonMemory, argonThreads, argonKeyLen)
	return hex.EncodeToString(salt) + "$" + hex.EncodeToString(key), nil
}

func verifyPassword(pw, enc string) bool {
	parts := strings.SplitN(enc, "$", 2)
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

func authenticate(r *http.Request) (authUser, bool) {
	h := r.Header.Get("Authorization")
	if len(h) <= 7 || !strings.EqualFold(h[:7], "Bearer ") {
		return authUser{}, false
	}
	tok := strings.TrimSpace(h[7:])
	if tok == "" {
		return authUser{}, false
	}
	var u authUser
	err := db.QueryRow(`SELECT u.id, u.username FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.token = ?`, tok).
		Scan(&u.id, &u.username)
	if err != nil {
		return authUser{}, false
	}
	u.token = tok
	return u, true
}

func requireUser(w http.ResponseWriter, r *http.Request) (authUser, bool) {
	u, ok := authenticate(r)
	if !ok {
		writeErr(w, http.StatusUnauthorized, "unauthorized")
		return authUser{}, false
	}
	return u, true
}

func requireManager(w http.ResponseWriter, r *http.Request) bool {
	k := r.Header.Get("X-Admin-Key")
	if adminKey == "" || k == "" || subtle.ConstantTimeCompare([]byte(k), []byte(adminKey)) != 1 {
		writeErr(w, http.StatusForbidden, "forbidden")
		return false
	}
	return true
}

func getRoomName(q querier, id int64) (string, bool, error) {
	var name string
	err := q.QueryRow(`SELECT name FROM rooms WHERE id = ?`, id).Scan(&name)
	if err == sql.ErrNoRows {
		return "", false, nil
	}
	if err != nil {
		return "", false, err
	}
	return name, true, nil
}

func getBooking(q querier, id int64) (bookingRow, bool, error) {
	var b bookingRow
	var priv int64
	err := q.QueryRow(bookingSelect+` WHERE b.id = ?`, id).
		Scan(&b.id, &b.roomID, &b.userID, &b.start, &b.end, &b.title, &priv, &b.username)
	if err == sql.ErrNoRows {
		return bookingRow{}, false, nil
	}
	if err != nil {
		return bookingRow{}, false, err
	}
	b.private = priv != 0
	return b, true, nil
}

func scanBookings(rows *sql.Rows) ([]bookingRow, error) {
	defer rows.Close()
	out := []bookingRow{}
	for rows.Next() {
		var b bookingRow
		var priv int64
		if err := rows.Scan(&b.id, &b.roomID, &b.userID, &b.start, &b.end, &b.title, &priv, &b.username); err != nil {
			return nil, err
		}
		b.private = priv != 0
		out = append(out, b)
	}
	return out, rows.Err()
}

func dayBookings(q querier, roomID int64, day time.Time) ([]bookingRow, error) {
	ds := fmtTS(day)
	de := fmtTS(day.AddDate(0, 0, 1))
	rows, err := q.Query(bookingSelect+` WHERE b.room_id = ? AND b.start_at >= ? AND b.start_at < ? ORDER BY b.start_at, b.id`,
		roomID, ds, de)
	if err != nil {
		return nil, err
	}
	return scanBookings(rows)
}

func toDTO(b bookingRow, viewer int64) bookingDTO {
	title := b.title
	if b.private && b.userID != viewer {
		title = "Private"
	}
	return bookingDTO{
		ID:       b.id,
		RoomID:   b.roomID,
		Start:    b.start,
		End:      b.end,
		Title:    title,
		Private:  b.private,
		BookedBy: b.username,
	}
}

func toDTOs(rows []bookingRow, viewer int64) []bookingDTO {
	out := make([]bookingDTO, 0, len(rows))
	for _, b := range rows {
		out = append(out, toDTO(b, viewer))
	}
	return out
}

// roomConflict reports whether another booking of the room overlaps the given slot.
func roomConflict(q querier, roomID, exceptID int64, start, end string) (bool, error) {
	var n int
	err := q.QueryRow(`SELECT COUNT(*) FROM bookings WHERE room_id = ? AND id <> ? AND start_at < ? AND end_at > ?`,
		roomID, exceptID, end, start).Scan(&n)
	return n > 0, err
}

// userMinutesOnDay sums the minutes of the user's bookings on the day of 'day', excluding exceptID.
func userMinutesOnDay(q querier, userID, exceptID int64, day time.Time) (int, error) {
	dayStart := time.Date(day.Year(), day.Month(), day.Day(), 0, 0, 0, 0, time.UTC)
	rows, err := q.Query(`SELECT start_at, end_at FROM bookings WHERE user_id = ? AND id <> ? AND start_at >= ? AND start_at < ?`,
		userID, exceptID, fmtTS(dayStart), fmtTS(dayStart.AddDate(0, 0, 1)))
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
		st, err1 := time.Parse(tsLayout, s)
		et, err2 := time.Parse(tsLayout, e)
		if err1 != nil || err2 != nil {
			continue
		}
		total += int(et.Sub(st) / time.Minute)
	}
	return total, rows.Err()
}

// ---------- handlers: health, access ----------

func handleHealth(w http.ResponseWriter, r *http.Request, _ string) {
	writeJSON(w, http.StatusOK, map[string]string{"status": "ok"})
}

func handleRegister(w http.ResponseWriter, r *http.Request, _ string) {
	m, ok := readObject(w, r)
	if !ok {
		return
	}
	username, ok1 := reqStr(m, "username")
	password, ok2 := reqStr(m, "password")
	if !ok1 || !ok2 {
		writeErr(w, http.StatusBadRequest, "username and password are required")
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
		serverError(w, err)
		return
	}

	writeMu.Lock()
	defer writeMu.Unlock()
	var n int
	if err := db.QueryRow(`SELECT COUNT(*) FROM users WHERE username = ?`, username).Scan(&n); err != nil {
		serverError(w, err)
		return
	}
	if n > 0 {
		writeErr(w, http.StatusConflict, "username taken")
		return
	}
	res, err := db.Exec(`INSERT INTO users(username, pass_hash) VALUES(?, ?)`, username, hash)
	if err != nil {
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

func handleLogin(w http.ResponseWriter, r *http.Request, _ string) {
	m, ok := readObject(w, r)
	if !ok {
		return
	}
	username, ok1 := reqStr(m, "username")
	password, ok2 := reqStr(m, "password")
	if !ok1 || !ok2 {
		writeErr(w, http.StatusBadRequest, "username and password are required")
		return
	}
	var id int64
	var hash string
	err := db.QueryRow(`SELECT id, pass_hash FROM users WHERE username = ?`, username).Scan(&id, &hash)
	if err == sql.ErrNoRows {
		writeErr(w, http.StatusUnauthorized, "wrong username or password")
		return
	}
	if err != nil {
		serverError(w, err)
		return
	}
	if !verifyPassword(password, hash) {
		writeErr(w, http.StatusUnauthorized, "wrong username or password")
		return
	}
	tok, err := newToken()
	if err != nil {
		serverError(w, err)
		return
	}
	if _, err := db.Exec(`INSERT INTO sessions(token, user_id) VALUES(?, ?)`, tok, id); err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]string{"token": tok})
}

func handleLogout(w http.ResponseWriter, r *http.Request, _ string) {
	u, ok := requireUser(w, r)
	if !ok {
		return
	}
	if _, err := db.Exec(`DELETE FROM sessions WHERE token = ?`, u.token); err != nil {
		serverError(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

// ---------- handlers: rooms ----------

func handleRoomsList(w http.ResponseWriter, r *http.Request, _ string) {
	if _, ok := requireUser(w, r); !ok {
		return
	}
	q := r.URL.Query()
	var conds []string
	var args []any

	if q.Has("people") {
		n, err := strconv.Atoi(q.Get("people"))
		if err != nil || n < 1 || n > 500 {
			writeErr(w, http.StatusBadRequest, "people must be 1-500")
			return
		}
		conds = append(conds, "capacity >= ?")
		args = append(args, n)
	}

	hasFrom, hasTo := q.Has("free_from"), q.Has("free_to")
	if hasFrom != hasTo {
		writeErr(w, http.StatusBadRequest, "free_from and free_to are needed together")
		return
	}
	if hasFrom {
		from, ok1 := parseTS(q.Get("free_from"))
		to, ok2 := parseTS(q.Get("free_to"))
		if !ok1 || !ok2 || !from.Before(to) {
			writeErr(w, http.StatusBadRequest, "invalid free_from/free_to")
			return
		}
		conds = append(conds, `NOT EXISTS (SELECT 1 FROM bookings b WHERE b.room_id = rooms.id AND b.start_at < ? AND b.end_at > ?)`)
		args = append(args, fmtTS(to), fmtTS(from))
	}

	query := `SELECT id, name, capacity FROM rooms`
	if len(conds) > 0 {
		query += ` WHERE ` + strings.Join(conds, " AND ")
	}
	query += ` ORDER BY name, id`

	rows, err := db.Query(query, args...)
	if err != nil {
		serverError(w, err)
		return
	}
	defer rows.Close()
	rooms := []room{}
	for rows.Next() {
		var rm room
		if err := rows.Scan(&rm.ID, &rm.Name, &rm.Capacity); err != nil {
			serverError(w, err)
			return
		}
		rooms = append(rooms, rm)
	}
	if err := rows.Err(); err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, rooms)
}

func handleRoomCreate(w http.ResponseWriter, r *http.Request, _ string) {
	if !requireManager(w, r) {
		return
	}
	m, ok := readObject(w, r)
	if !ok {
		return
	}
	name, ok1 := reqStr(m, "name")
	if !ok1 {
		writeErr(w, http.StatusBadRequest, "name is required")
		return
	}
	if n := utf8.RuneCountInString(name); n < 1 || n > 60 {
		writeErr(w, http.StatusBadRequest, "name must be 1-60 characters")
		return
	}
	capacity, cPresent, cValid := intField(m, "capacity")
	if !cPresent || !cValid || capacity < 1 || capacity > 500 {
		writeErr(w, http.StatusBadRequest, "capacity must be an integer 1-500")
		return
	}

	writeMu.Lock()
	defer writeMu.Unlock()
	var n int
	if err := db.QueryRow(`SELECT COUNT(*) FROM rooms WHERE name = ?`, name).Scan(&n); err != nil {
		serverError(w, err)
		return
	}
	if n > 0 {
		writeErr(w, http.StatusConflict, "room name taken")
		return
	}
	res, err := db.Exec(`INSERT INTO rooms(name, capacity) VALUES(?, ?)`, name, capacity)
	if err != nil {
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

func handleRoomDelete(w http.ResponseWriter, r *http.Request, id string) {
	if !requireManager(w, r) {
		return
	}
	rid, ok := parseID(id)
	if !ok {
		writeErr(w, http.StatusNotFound, "not found")
		return
	}

	writeMu.Lock()
	defer writeMu.Unlock()
	tx, err := db.Begin()
	if err != nil {
		serverError(w, err)
		return
	}
	defer tx.Rollback()

	_, found, err := getRoomName(tx, rid)
	if err != nil {
		serverError(w, err)
		return
	}
	if !found {
		writeErr(w, http.StatusNotFound, "not found")
		return
	}
	if _, err := tx.Exec(`DELETE FROM bookings WHERE room_id = ?`, rid); err != nil {
		serverError(w, err)
		return
	}
	if _, err := tx.Exec(`DELETE FROM rooms WHERE id = ?`, rid); err != nil {
		serverError(w, err)
		return
	}
	if err := tx.Commit(); err != nil {
		serverError(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

// ---------- handlers: bookings ----------

func handleRoomBookings(w http.ResponseWriter, r *http.Request, id string) {
	u, ok := requireUser(w, r)
	if !ok {
		return
	}
	day, ok := parseDate(r.URL.Query().Get("date"))
	if !ok {
		writeErr(w, http.StatusBadRequest, "date is required (YYYY-MM-DD)")
		return
	}
	rid, ok := parseID(id)
	if !ok {
		writeErr(w, http.StatusNotFound, "not found")
		return
	}
	_, found, err := getRoomName(db, rid)
	if err != nil {
		serverError(w, err)
		return
	}
	if !found {
		writeErr(w, http.StatusNotFound, "not found")
		return
	}
	list, err := dayBookings(db, rid, day)
	if err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, toDTOs(list, u.id))
}

func handleBookingCreate(w http.ResponseWriter, r *http.Request, id string) {
	u, ok := requireUser(w, r)
	if !ok {
		return
	}
	m, ok := readObject(w, r)
	if !ok {
		return
	}
	startS, ok1 := reqStr(m, "start")
	endS, ok2 := reqStr(m, "end")
	title, ok3 := reqStr(m, "title")
	if !ok1 || !ok2 || !ok3 {
		writeErr(w, http.StatusBadRequest, "start, end and title are required")
		return
	}
	private, pPresent, pValid := boolField(m, "private")
	if pPresent && !pValid {
		writeErr(w, http.StatusBadRequest, "private must be a boolean")
		return
	}
	weeks, wPresent, wValid := intField(m, "weeks")
	if wPresent && (!wValid || weeks < 1 || weeks > 12) {
		writeErr(w, http.StatusBadRequest, "weeks must be an integer 1-12")
		return
	}
	if !wPresent {
		weeks = 1
	}
	start, end, ok := parseSlot(startS, endS)
	if !ok {
		writeErr(w, http.StatusBadRequest, "invalid booking time")
		return
	}
	if !validTitle(title) {
		writeErr(w, http.StatusBadRequest, "title must be 1-100 characters")
		return
	}
	rid, ok := parseID(id)
	if !ok {
		writeErr(w, http.StatusNotFound, "not found")
		return
	}

	writeMu.Lock()
	defer writeMu.Unlock()
	tx, err := db.Begin()
	if err != nil {
		serverError(w, err)
		return
	}
	defer tx.Rollback()

	_, found, err := getRoomName(tx, rid)
	if err != nil {
		serverError(w, err)
		return
	}
	if !found {
		writeErr(w, http.StatusNotFound, "not found")
		return
	}

	created := []bookingRow{}
	for i := 0; i < int(weeks); i++ {
		s := start.AddDate(0, 0, 7*i)
		e := end.AddDate(0, 0, 7*i)
		conflict, err := roomConflict(tx, rid, 0, fmtTS(s), fmtTS(e))
		if err != nil {
			serverError(w, err)
			return
		}
		if conflict {
			writeErr(w, http.StatusConflict, "room already booked at this time")
			return
		}
		minutes, err := userMinutesOnDay(tx, u.id, 0, s)
		if err != nil {
			serverError(w, err)
			return
		}
		dur := int(e.Sub(s) / time.Minute)
		if minutes+dur > maxDayMinutes {
			writeErr(w, http.StatusConflict, "more than 6 hours of bookings on one day")
			return
		}
		res, err := tx.Exec(`INSERT INTO bookings(room_id, user_id, start_at, end_at, title, private) VALUES(?, ?, ?, ?, ?, ?)`,
			rid, u.id, fmtTS(s), fmtTS(e), title, boolToInt(private))
		if err != nil {
			serverError(w, err)
			return
		}
		bid, err := res.LastInsertId()
		if err != nil {
			serverError(w, err)
			return
		}
		created = append(created, bookingRow{
			id:       bid,
			roomID:   rid,
			userID:   u.id,
			start:    fmtTS(s),
			end:      fmtTS(e),
			title:    title,
			private:  private,
			username: u.username,
		})
	}
	if err := tx.Commit(); err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, toDTOs(created, u.id))
}

func handleBookingsList(w http.ResponseWriter, r *http.Request, _ string) {
	u, ok := requireUser(w, r)
	if !ok {
		return
	}
	q := r.URL.Query()
	sortBy := "start"
	if q.Has("sort") {
		sortBy = q.Get("sort")
		if sortBy != "start" && sortBy != "-start" && sortBy != "title" {
			writeErr(w, http.StatusBadRequest, "sort must be start, -start or title")
			return
		}
	}
	needle := strings.ToLower(q.Get("q"))

	rows, err := db.Query(bookingSelect+` WHERE b.user_id = ? ORDER BY b.start_at, b.id`, u.id)
	if err != nil {
		serverError(w, err)
		return
	}
	list, err := scanBookings(rows)
	if err != nil {
		serverError(w, err)
		return
	}

	filtered := make([]bookingRow, 0, len(list))
	for _, b := range list {
		if strings.Contains(strings.ToLower(b.title), needle) {
			filtered = append(filtered, b)
		}
	}

	switch sortBy {
	case "-start":
		sort.SliceStable(filtered, func(i, j int) bool {
			if filtered[i].start != filtered[j].start {
				return filtered[i].start > filtered[j].start
			}
			return filtered[i].id > filtered[j].id
		})
	case "title":
		sort.SliceStable(filtered, func(i, j int) bool {
			li := strings.ToLower(filtered[i].title)
			lj := strings.ToLower(filtered[j].title)
			if li != lj {
				return li < lj
			}
			if filtered[i].start != filtered[j].start {
				return filtered[i].start < filtered[j].start
			}
			return filtered[i].id < filtered[j].id
		})
	default:
		sort.SliceStable(filtered, func(i, j int) bool {
			if filtered[i].start != filtered[j].start {
				return filtered[i].start < filtered[j].start
			}
			return filtered[i].id < filtered[j].id
		})
	}
	writeJSON(w, http.StatusOK, toDTOs(filtered, u.id))
}

func handleBookingPatch(w http.ResponseWriter, r *http.Request, id string) {
	u, ok := requireUser(w, r)
	if !ok {
		return
	}
	bid, ok := parseID(id)
	if !ok {
		writeErr(w, http.StatusNotFound, "not found")
		return
	}

	writeMu.Lock()
	defer writeMu.Unlock()
	tx, err := db.Begin()
	if err != nil {
		serverError(w, err)
		return
	}
	defer tx.Rollback()

	b, found, err := getBooking(tx, bid)
	if err != nil {
		serverError(w, err)
		return
	}
	if !found {
		writeErr(w, http.StatusNotFound, "not found")
		return
	}
	if b.userID != u.id {
		writeErr(w, http.StatusForbidden, "not your booking")
		return
	}

	m, ok := readObject(w, r)
	if !ok {
		return
	}
	bStart, sPresent, sValid := strField(m, "start")
	bEnd, ePresent, eValid := strField(m, "end")
	bTitle, tPresent, tValid := strField(m, "title")
	bPrivate, pPresent, pValid := boolField(m, "private")
	if (sPresent && !sValid) || (ePresent && !eValid) || (tPresent && !tValid) || (pPresent && !pValid) {
		writeErr(w, http.StatusBadRequest, "invalid field type")
		return
	}

	startS := b.start
	if sPresent {
		startS = bStart
	}
	endS := b.end
	if ePresent {
		endS = bEnd
	}
	title := b.title
	if tPresent {
		title = bTitle
	}
	private := b.private
	if pPresent {
		private = bPrivate
	}

	start, end, ok := parseSlot(startS, endS)
	if !ok {
		writeErr(w, http.StatusBadRequest, "invalid booking time")
		return
	}
	if !validTitle(title) {
		writeErr(w, http.StatusBadRequest, "title must be 1-100 characters")
		return
	}

	conflict, err := roomConflict(tx, b.roomID, bid, fmtTS(start), fmtTS(end))
	if err != nil {
		serverError(w, err)
		return
	}
	if conflict {
		writeErr(w, http.StatusConflict, "room already booked at this time")
		return
	}
	minutes, err := userMinutesOnDay(tx, u.id, bid, start)
	if err != nil {
		serverError(w, err)
		return
	}
	dur := int(end.Sub(start) / time.Minute)
	if minutes+dur > maxDayMinutes {
		writeErr(w, http.StatusConflict, "more than 6 hours of bookings on one day")
		return
	}

	if _, err := tx.Exec(`UPDATE bookings SET start_at = ?, end_at = ?, title = ?, private = ? WHERE id = ?`,
		fmtTS(start), fmtTS(end), title, boolToInt(private), bid); err != nil {
		serverError(w, err)
		return
	}
	if err := tx.Commit(); err != nil {
		serverError(w, err)
		return
	}

	b.start = fmtTS(start)
	b.end = fmtTS(end)
	b.title = title
	b.private = private
	writeJSON(w, http.StatusOK, toDTO(b, u.id))
}

func handleBookingDelete(w http.ResponseWriter, r *http.Request, id string) {
	u, ok := requireUser(w, r)
	if !ok {
		return
	}
	bid, ok := parseID(id)
	if !ok {
		writeErr(w, http.StatusNotFound, "not found")
		return
	}

	writeMu.Lock()
	defer writeMu.Unlock()
	b, found, err := getBooking(db, bid)
	if err != nil {
		serverError(w, err)
		return
	}
	if !found {
		writeErr(w, http.StatusNotFound, "not found")
		return
	}
	if b.userID != u.id {
		writeErr(w, http.StatusForbidden, "not your booking")
		return
	}
	if _, err := db.Exec(`DELETE FROM bookings WHERE id = ?`, bid); err != nil {
		serverError(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

// ---------- handler: screen ----------

func handleScreen(w http.ResponseWriter, r *http.Request, id string) {
	day, ok := parseDate(r.URL.Query().Get("date"))
	if !ok {
		writeErr(w, http.StatusBadRequest, "date is required (YYYY-MM-DD)")
		return
	}
	rid, ok := parseID(id)
	if !ok {
		writeErr(w, http.StatusNotFound, "not found")
		return
	}
	name, found, err := getRoomName(db, rid)
	if err != nil {
		serverError(w, err)
		return
	}
	if !found {
		writeErr(w, http.StatusNotFound, "not found")
		return
	}
	list, err := dayBookings(db, rid, day)
	if err != nil {
		serverError(w, err)
		return
	}

	var sb strings.Builder
	sb.WriteString("<!DOCTYPE html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n")
	sb.WriteString("<meta http-equiv=\"refresh\" content=\"60\">\n<title>")
	sb.WriteString(html.EscapeString(name))
	sb.WriteString("</title>\n<style>body{font-family:sans-serif;font-size:1.4em;margin:2em}table{border-collapse:collapse;width:100%}th,td{border-bottom:1px solid #ccc;padding:0.4em;text-align:left}</style>\n")
	sb.WriteString("</head>\n<body>\n<h1>")
	sb.WriteString(html.EscapeString(name))
	sb.WriteString("</h1>\n<p>")
	sb.WriteString(day.Format(dateLayout))
	sb.WriteString("</p>\n<table>\n<tr><th>Start</th><th>End</th><th>Title</th><th>Booked by</th></tr>\n")
	if len(list) == 0 {
		sb.WriteString("<tr><td colspan=\"4\">No bookings</td></tr>\n")
	}
	for _, b := range list {
		title := b.title
		if b.private {
			title = "Private"
		}
		fmt.Fprintf(&sb, "<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>\n",
			clock(b.start), clock(b.end), html.EscapeString(title), html.EscapeString(b.username))
	}
	sb.WriteString("</table>\n</body>\n</html>\n")

	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	w.WriteHeader(http.StatusOK)
	_, _ = io.WriteString(w, sb.String())
}
```