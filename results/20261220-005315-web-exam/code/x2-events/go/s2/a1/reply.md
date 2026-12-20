```go
package main

import (
	"bytes"
	"crypto/rand"
	"crypto/sha256"
	"crypto/subtle"
	"database/sql"
	"encoding/base64"
	"encoding/csv"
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

	_ "modernc.org/sqlite"
)

// ---------- globals & errors ----------

var (
	db *sql.DB
	mu sync.Mutex
)

type apiError struct {
	code int
	msg  string
}

func (e *apiError) Error() string { return e.msg }

func badRequest(msg string) error { return &apiError{http.StatusBadRequest, msg} }
func forbidden() error            { return &apiError{http.StatusForbidden, "forbidden"} }
func notFound(msg string) error   { return &apiError{http.StatusNotFound, msg} }
func conflict(msg string) error   { return &apiError{http.StatusConflict, msg} }

type querier interface {
	Exec(query string, args ...any) (sql.Result, error)
	Query(query string, args ...any) (*sql.Rows, error)
	QueryRow(query string, args ...any) *sql.Row
}

type scanner interface {
	Scan(dest ...any) error
}

const schema = `
CREATE TABLE IF NOT EXISTS events (
  id TEXT PRIMARY KEY,
  title TEXT NOT NULL,
  description TEXT NOT NULL,
  website TEXT,
  starts_at TEXT NOT NULL,
  seats INTEGER NOT NULL,
  listed INTEGER NOT NULL,
  host_key_hash TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS guests (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  event_id TEXT NOT NULL,
  name TEXT NOT NULL,
  email TEXT NOT NULL,
  email_lower TEXT NOT NULL,
  seats INTEGER NOT NULL,
  note TEXT NOT NULL,
  status TEXT NOT NULL,
  key_hash TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS guests_by_event ON guests(event_id, id);
`

// ---------- main ----------

func main() {
	if len(os.Args) != 3 {
		fmt.Fprintln(os.Stderr, "usage: service PORT DATADIR")
		os.Exit(2)
	}
	port, dir := os.Args[1], os.Args[2]
	if err := os.MkdirAll(dir, 0o755); err != nil {
		log.Fatalf("datadir: %v", err)
	}
	var err error
	db, err = sql.Open("sqlite", filepath.Join(dir, "events.db"))
	if err != nil {
		log.Fatalf("open db: %v", err)
	}
	db.SetMaxOpenConns(1)
	db.SetMaxIdleConns(1)
	db.SetConnMaxLifetime(0)

	for _, p := range []string{
		"PRAGMA busy_timeout = 5000",
		"PRAGMA journal_mode = WAL",
		"PRAGMA synchronous = NORMAL",
		"PRAGMA foreign_keys = ON",
	} {
		if _, err := db.Exec(p); err != nil {
			log.Fatalf("pragma: %v", err)
		}
	}
	for _, stmt := range strings.Split(schema, ";") {
		if s := strings.TrimSpace(stmt); s != "" {
			if _, err := db.Exec(s); err != nil {
				log.Fatalf("schema: %v", err)
			}
		}
	}

	ln, err := net.Listen("tcp", "127.0.0.1:"+port)
	if err != nil {
		log.Fatalf("listen: %v", err)
	}
	srv := &http.Server{Handler: http.HandlerFunc(route), ReadHeaderTimeout: 10 * time.Second}
	log.Fatal(srv.Serve(ln))
}

// ---------- routing ----------

type routes map[string]func() error

func dispatch(r *http.Request, rs routes) error {
	f, ok := rs[r.Method]
	if !ok {
		return &apiError{http.StatusMethodNotAllowed, "method not allowed"}
	}
	return f()
}

func route(w http.ResponseWriter, r *http.Request) {
	mu.Lock()
	defer mu.Unlock()

	parts := []string{}
	if p := strings.Trim(r.URL.Path, "/"); p != "" {
		parts = strings.Split(p, "/")
	}
	n := len(parts)
	var err error
	switch {
	case n == 1 && parts[0] == "health":
		err = dispatch(r, routes{
			http.MethodGet: func() error { return writeJSON(w, 200, map[string]string{"status": "ok"}) },
		})
	case n == 1 && parts[0] == "events":
		err = dispatch(r, routes{
			http.MethodPost: func() error { return createEvent(w, r) },
			http.MethodGet:  func() error { return listEvents(w, r) },
		})
	case n == 2 && parts[0] == "events":
		id := parts[1]
		err = dispatch(r, routes{
			http.MethodGet:    func() error { return getEvent(w, id) },
			http.MethodPatch:  func() error { return patchEvent(w, r, id) },
			http.MethodDelete: func() error { return deleteEvent(w, r, id) },
		})
	case n == 3 && parts[0] == "events" && parts[2] == "guests":
		id := parts[1]
		err = dispatch(r, routes{
			http.MethodPost: func() error { return signUp(w, r, id) },
			http.MethodGet:  func() error { return listGuests(w, r, id) },
		})
	case n == 3 && parts[0] == "events" && parts[2] == "guests.csv":
		id := parts[1]
		err = dispatch(r, routes{
			http.MethodGet: func() error { return guestsCSV(w, r, id) },
		})
	case n == 4 && parts[0] == "events" && parts[2] == "guests":
		id := parts[1]
		gid, perr := strconv.ParseInt(parts[3], 10, 64)
		if perr != nil {
			err = notFound("guest not found")
			break
		}
		err = dispatch(r, routes{
			http.MethodGet:    func() error { return getGuest(w, r, id, gid) },
			http.MethodPatch:  func() error { return patchGuest(w, r, id, gid) },
			http.MethodDelete: func() error { return deleteGuest(w, r, id, gid) },
		})
	case n == 2 && parts[0] == "e":
		id := parts[1]
		err = dispatch(r, routes{
			http.MethodGet: func() error { return eventPage(w, id) },
		})
	default:
		err = notFound("not found")
	}
	if err != nil {
		sendErr(w, err)
	}
}

func sendErr(w http.ResponseWriter, err error) {
	var ae *apiError
	if errors.As(err, &ae) {
		_ = writeJSON(w, ae.code, map[string]string{"error": ae.msg})
		return
	}
	log.Printf("internal error: %v", err)
	_ = writeJSON(w, http.StatusInternalServerError, map[string]string{"error": "internal error"})
}

func writeJSON(w http.ResponseWriter, code int, v any) error {
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	w.WriteHeader(code)
	_ = json.NewEncoder(w).Encode(v)
	return nil
}

// ---------- keys & ids ----------

func randBytes(n int) []byte {
	b := make([]byte, n)
	if _, err := rand.Read(b); err != nil {
		panic(err)
	}
	return b
}

func newID() string  { return hex.EncodeToString(randBytes(8)) }
func newKey() string { return base64.RawURLEncoding.EncodeToString(randBytes(32)) }

func hashKey(k string) string {
	h := sha256.Sum256([]byte(k))
	return hex.EncodeToString(h[:])
}

func bearer(r *http.Request) string {
	h := r.Header.Get("Authorization")
	const p = "bearer "
	if len(h) < len(p) || !strings.EqualFold(h[:len(p)], p) {
		return ""
	}
	return strings.TrimSpace(h[len(p):])
}

func keyOK(key, hash string) bool {
	if key == "" {
		return false
	}
	return subtle.ConstantTimeCompare([]byte(hashKey(key)), []byte(hash)) == 1
}

// ---------- models ----------

type evRow struct {
	seq         int64
	id          string
	title       string
	description string
	website     sql.NullString
	starts      string
	seats       int
	listed      bool
	hostHash    string
}

const evCols = "rowid, id, title, description, website, starts_at, seats, listed, host_key_hash"

func scanEvent(s scanner) (*evRow, error) {
	var e evRow
	var listed int
	err := s.Scan(&e.seq, &e.id, &e.title, &e.description, &e.website, &e.starts, &e.seats, &listed, &e.hostHash)
	e.listed = listed != 0
	return &e, err
}

func findEvent(q querier, id string) (*evRow, error) {
	e, err := scanEvent(q.QueryRow("SELECT "+evCols+" FROM events WHERE id=?", id))
	if errors.Is(err, sql.ErrNoRows) {
		return nil, notFound("event not found")
	}
	if err != nil {
		return nil, err
	}
	return e, nil
}

type eventOut struct {
	ID          string  `json:"id"`
	Title       string  `json:"title"`
	Description string  `json:"description"`
	Website     *string `json:"website"`
	StartsAt    string  `json:"starts_at"`
	Seats       int     `json:"seats"`
	Listed      bool    `json:"listed"`
	SeatsLeft   int     `json:"seats_left"`
	Waiting     int     `json:"waiting"`
}

type createdEvent struct {
	eventOut
	HostKey string `json:"host_key"`
}

func nullPtr(ns sql.NullString) *string {
	if !ns.Valid {
		return nil
	}
	s := ns.String
	return &s
}

func counts(q querier, eventID string) (int, int, error) {
	var confirmed, waiting int
	err := q.QueryRow(`SELECT COALESCE(SUM(CASE WHEN status='confirmed' THEN seats END),0),
		COUNT(CASE WHEN status='waiting' THEN 1 END) FROM guests WHERE event_id=?`, eventID).Scan(&confirmed, &waiting)
	return confirmed, waiting, err
}

func (e *evRow) toOut(q querier) (eventOut, error) {
	confirmed, waiting, err := counts(q, e.id)
	if err != nil {
		return eventOut{}, err
	}
	return eventOut{
		ID:          e.id,
		Title:       e.title,
		Description: e.description,
		Website:     nullPtr(e.website),
		StartsAt:    e.starts,
		Seats:       e.seats,
		Listed:      e.listed,
		SeatsLeft:   e.seats - confirmed,
		Waiting:     waiting,
	}, nil
}

type gRow struct {
	id      int64
	eventID string
	name    string
	email   string
	note    string
	seats   int
	status  string
	keyHash string
}

const guestCols = "id, event_id, name, email, note, seats, status, key_hash"

func scanGuest(s scanner) (*gRow, error) {
	var g gRow
	err := s.Scan(&g.id, &g.eventID, &g.name, &g.email, &g.note, &g.seats, &g.status, &g.keyHash)
	return &g, err
}

func findGuestFor(q querier, eventID string, gid int64) (*gRow, error) {
	g, err := scanGuest(q.QueryRow("SELECT "+guestCols+" FROM guests WHERE id=? AND event_id=?", gid, eventID))
	if errors.Is(err, sql.ErrNoRows) {
		return nil, notFound("guest not found")
	}
	if err != nil {
		return nil, err
	}
	return g, nil
}

func loadGuests(q querier, eventID string) ([]*gRow, error) {
	rows, err := q.Query("SELECT "+guestCols+" FROM guests WHERE event_id=? ORDER BY id", eventID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []*gRow
	for rows.Next() {
		g, err := scanGuest(rows)
		if err != nil {
			return nil, err
		}
		out = append(out, g)
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	return out, nil
}

type guestOut struct {
	ID     int64  `json:"id"`
	Name   string `json:"name"`
	Email  string `json:"email"`
	Seats  int    `json:"seats"`
	Note   string `json:"note"`
	Status string `json:"status"`
}

type createdGuest struct {
	guestOut
	GuestKey string `json:"guest_key"`
}

func (g *gRow) out() guestOut {
	return guestOut{ID: g.id, Name: g.name, Email: g.email, Seats: g.seats, Note: g.note, Status: g.status}
}

// promote confirms waiting guests in sign-up order whenever they fit.
func promote(q querier, eventID string) error {
	var total int
	if err := q.QueryRow("SELECT seats FROM events WHERE id=?", eventID).Scan(&total); err != nil {
		return err
	}
	confirmed, _, err := counts(q, eventID)
	if err != nil {
		return err
	}
	left := total - confirmed

	rows, err := q.Query("SELECT id, seats FROM guests WHERE event_id=? AND status='waiting' ORDER BY id", eventID)
	if err != nil {
		return err
	}
	type cand struct {
		id    int64
		seats int
	}
	var cands []cand
	for rows.Next() {
		var c cand
		if err := rows.Scan(&c.id, &c.seats); err != nil {
			rows.Close()
			return err
		}
		cands = append(cands, c)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return err
	}
	rows.Close()

	for _, c := range cands {
		if c.seats <= left {
			if _, err := q.Exec("UPDATE guests SET status='confirmed' WHERE id=?", c.id); err != nil {
				return err
			}
			left -= c.seats
		}
	}
	return nil
}

// ---------- body parsing ----------

type fields map[string]json.RawMessage

func isNull(raw json.RawMessage) bool {
	return string(bytes.TrimSpace(raw)) == "null"
}

func readFields(w http.ResponseWriter, r *http.Request) (fields, error) {
	data, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 1<<20))
	if err != nil {
		return nil, badRequest("cannot read body")
	}
	var f fields
	if err := json.Unmarshal(data, &f); err != nil || f == nil {
		return nil, badRequest("body must be a JSON object")
	}
	return f, nil
}

func (f fields) str(key string) (string, bool, error) {
	raw, ok := f[key]
	if !ok {
		return "", false, nil
	}
	if isNull(raw) {
		return "", true, badRequest(key + " must not be null")
	}
	var s string
	if err := json.Unmarshal(raw, &s); err != nil {
		return "", true, badRequest(key + " must be a string")
	}
	return s, true, nil
}

func (f fields) reqStr(key string, valid func(string) bool, msg string) (string, error) {
	s, ok, err := f.str(key)
	if err != nil {
		return "", err
	}
	if !ok {
		return "", badRequest(key + " is required")
	}
	if !valid(s) {
		return "", badRequest(msg)
	}
	return s, nil
}

func (f fields) optStr(key, def string, valid func(string) bool, msg string) (string, error) {
	s, ok, err := f.str(key)
	if err != nil {
		return "", err
	}
	if !ok {
		return def, nil
	}
	if !valid(s) {
		return "", badRequest(msg)
	}
	return s, nil
}

func (f fields) intIn(key string, lo, hi int) (int, bool, error) {
	raw, ok := f[key]
	if !ok {
		return 0, false, nil
	}
	n, err := strconv.ParseInt(strings.TrimSpace(string(raw)), 10, 64)
	if err != nil {
		return 0, true, badRequest(key + " must be an integer")
	}
	if n < int64(lo) || n > int64(hi) {
		return 0, true, badRequest(fmt.Sprintf("%s must be between %d and %d", key, lo, hi))
	}
	return int(n), true, nil
}

func (f fields) boolean(key string) (bool, bool, error) {
	raw, ok := f[key]
	if !ok {
		return false, false, nil
	}
	switch strings.TrimSpace(string(raw)) {
	case "true":
		return true, true, nil
	case "false":
		return false, true, nil
	}
	return false, true, badRequest(key + " must be true or false")
}

func (f fields) website() (sql.NullString, bool, error) {
	raw, ok := f["website"]
	if !ok {
		return sql.NullString{}, false, nil
	}
	if isNull(raw) {
		return sql.NullString{}, true, nil
	}
	var s string
	if err := json.Unmarshal(raw, &s); err != nil {
		return sql.NullString{}, true, badRequest("website must be a string")
	}
	if !validWebsite(s) {
		return sql.NullString{}, true, badRequest("website must be an http or https address of at most 300 characters")
	}
	return sql.NullString{String: s, Valid: true}, true, nil
}

// ---------- validators ----------

func maxRunes(max int) func(string) bool {
	return func(s string) bool { return utf8.RuneCountInString(s) <= max }
}

func validTitle(s string) bool {
	n := utf8.RuneCountInString(s)
	return n >= 1 && n <= 100 && strings.TrimSpace(s) != ""
}

func validName(s string) bool {
	n := utf8.RuneCountInString(s)
	return n >= 1 && n <= 60 && strings.TrimSpace(s) != ""
}

func validEmail(s string) bool {
	if utf8.RuneCountInString(s) > 100 {
		return false
	}
	if strings.Count(s, "@") != 1 {
		return false
	}
	i := strings.Index(s, "@")
	return strings.TrimSpace(s[:i]) != "" && strings.TrimSpace(s[i+1:]) != ""
}

func validWebsite(s string) bool {
	if s == "" || utf8.RuneCountInString(s) > 300 {
		return false
	}
	l := strings.ToLower(s)
	if !strings.HasPrefix(l, "http://") && !strings.HasPrefix(l, "https://") {
		return false
	}
	u, err := url.Parse(s)
	if err != nil || u.Host == "" {
		return false
	}
	return true
}

func parseStarts(s string) (string, bool) {
	if t, err := time.Parse("2006-01-02T15:04", s); err == nil {
		return t.Format("2006-01-02T15:04"), true
	}
	if t, err := time.Parse("2006-01-02T15:04:05", s); err == nil {
		return t.Format("2006-01-02T15:04:05"), true
	}
	return "", false
}

func boolInt(b bool) int {
	if b {
		return 1
	}
	return 0
}

// ---------- event handlers ----------

func createEvent(w http.ResponseWriter, r *http.Request) error {
	f, err := readFields(w, r)
	if err != nil {
		return err
	}
	title, err := f.reqStr("title", validTitle, "title must be 1-100 characters")
	if err != nil {
		return err
	}
	description, err := f.optStr("description", "", maxRunes(2000), "description must be at most 2000 characters")
	if err != nil {
		return err
	}
	website, _, err := f.website()
	if err != nil {
		return err
	}
	startsRaw, err := f.reqStr("starts_at", func(s string) bool { _, ok := parseStarts(s); return ok },
		"starts_at must look like 2031-05-20T19:30")
	if err != nil {
		return err
	}
	startsAt, _ := parseStarts(startsRaw)
	seats, ok, err := f.intIn("seats", 1, 1000)
	if err != nil {
		return err
	}
	if !ok {
		return badRequest("seats is required")
	}
	listed, has, err := f.boolean("listed")
	if err != nil {
		return err
	}
	if !has {
		listed = true
	}

	id := newID()
	hostKey := newKey()
	if _, err := db.Exec(`INSERT INTO events(id, title, description, website, starts_at, seats, listed, host_key_hash)
		VALUES(?,?,?,?,?,?,?,?)`,
		id, title, description, website, startsAt, seats, boolInt(listed), hashKey(hostKey)); err != nil {
		return err
	}
	out := eventOut{
		ID:          id,
		Title:       title,
		Description: description,
		Website:     nullPtr(website),
		StartsAt:    startsAt,
		Seats:       seats,
		Listed:      listed,
		SeatsLeft:   seats,
		Waiting:     0,
	}
	return writeJSON(w, 201, createdEvent{eventOut: out, HostKey: hostKey})
}

func listEvents(w http.ResponseWriter, r *http.Request) error {
	q := r.URL.Query()
	sortBy := "starts_at"
	if q.Has("sort") {
		s := q.Get("sort")
		if s != "starts_at" && s != "title" {
			return badRequest("sort must be starts_at or title")
		}
		sortBy = s
	}
	needle := strings.ToLower(q.Get("q"))

	rows, err := db.Query("SELECT " + evCols + " FROM events WHERE listed=1 ORDER BY rowid")
	if err != nil {
		return err
	}
	var evs []*evRow
	for rows.Next() {
		e, err := scanEvent(rows)
		if err != nil {
			rows.Close()
			return err
		}
		evs = append(evs, e)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return err
	}
	rows.Close()

	out := make([]eventOut, 0, len(evs))
	for _, e := range evs {
		if needle != "" && !strings.Contains(strings.ToLower(e.title), needle) {
			continue
		}
		o, err := e.toOut(db)
		if err != nil {
			return err
		}
		out = append(out, o)
	}
	if sortBy == "title" {
		sort.SliceStable(out, func(i, j int) bool {
			return strings.ToLower(out[i].Title) < strings.ToLower(out[j].Title)
		})
	} else {
		sort.SliceStable(out, func(i, j int) bool {
			return out[i].StartsAt < out[j].StartsAt
		})
	}
	return writeJSON(w, 200, out)
}

func getEvent(w http.ResponseWriter, id string) error {
	ev, err := findEvent(db, id)
	if err != nil {
		return err
	}
	out, err := ev.toOut(db)
	if err != nil {
		return err
	}
	return writeJSON(w, 200, out)
}

func patchEvent(w http.ResponseWriter, r *http.Request, id string) error {
	ev, err := findEvent(db, id)
	if err != nil {
		return err
	}
	if !keyOK(bearer(r), ev.hostHash) {
		return forbidden()
	}
	f, err := readFields(w, r)
	if err != nil {
		return err
	}

	v, has, err := f.str("title")
	if err != nil {
		return err
	}
	if has {
		if !validTitle(v) {
			return badRequest("title must be 1-100 characters")
		}
		ev.title = v
	}

	v, has, err = f.str("description")
	if err != nil {
		return err
	}
	if has {
		if !maxRunes(2000)(v) {
			return badRequest("description must be at most 2000 characters")
		}
		ev.description = v
	}

	ws, has, err := f.website()
	if err != nil {
		return err
	}
	if has {
		ev.website = ws
	}

	v, has, err = f.str("starts_at")
	if err != nil {
		return err
	}
	if has {
		canon, ok := parseStarts(v)
		if !ok {
			return badRequest("starts_at must look like 2031-05-20T19:30")
		}
		ev.starts = canon
	}

	newSeats, seatsSet, err := f.intIn("seats", 1, 1000)
	if err != nil {
		return err
	}
	if seatsSet {
		ev.seats = newSeats
	}

	listed, has, err := f.boolean("listed")
	if err != nil {
		return err
	}
	if has {
		ev.listed = listed
	}

	tx, err := db.Begin()
	if err != nil {
		return err
	}
	defer tx.Rollback()

	if seatsSet {
		confirmed, _, err := counts(tx, id)
		if err != nil {
			return err
		}
		if ev.seats < confirmed {
			return conflict("seats are below the number of confirmed guests")
		}
	}
	if _, err := tx.Exec(`UPDATE events SET title=?, description=?, website=?, starts_at=?, seats=?, listed=? WHERE id=?`,
		ev.title, ev.description, ev.website, ev.starts, ev.seats, boolInt(ev.listed), id); err != nil {
		return err
	}
	if err := promote(tx, id); err != nil {
		return err
	}
	if err := tx.Commit(); err != nil {
		return err
	}
	out, err := ev.toOut(db)
	if err != nil {
		return err
	}
	return writeJSON(w, 200, out)
}

func deleteEvent(w http.ResponseWriter, r *http.Request, id string) error {
	ev, err := findEvent(db, id)
	if err != nil {
		return err
	}
	if !keyOK(bearer(r), ev.hostHash) {
		return forbidden()
	}
	tx, err := db.Begin()
	if err != nil {
		return err
	}
	defer tx.Rollback()
	if _, err := tx.Exec("DELETE FROM guests WHERE event_id=?", id); err != nil {
		return err
	}
	if _, err := tx.Exec("DELETE FROM events WHERE id=?", id); err != nil {
		return err
	}
	if err := tx.Commit(); err != nil {
		return err
	}
	w.WriteHeader(http.StatusNoContent)
	return nil
}

// ---------- guest handlers ----------

func signUp(w http.ResponseWriter, r *http.Request, eventID string) error {
	ev, err := findEvent(db, eventID)
	if err != nil {
		return err
	}
	f, err := readFields(w, r)
	if err != nil {
		return err
	}
	name, err := f.reqStr("name", validName, "name must be 1-60 characters")
	if err != nil {
		return err
	}
	email, err := f.reqStr("email", validEmail, "email must be text, an @, and text, at most 100 characters")
	if err != nil {
		return err
	}
	seats, has, err := f.intIn("seats", 1, 5)
	if err != nil {
		return err
	}
	if !has {
		seats = 1
	}
	note, err := f.optStr("note", "", maxRunes(300), "note must be at most 300 characters")
	if err != nil {
		return err
	}

	key := newKey()
	tx, err := db.Begin()
	if err != nil {
		return err
	}
	defer tx.Rollback()

	var dup int
	if err := tx.QueryRow("SELECT COUNT(*) FROM guests WHERE event_id=? AND email_lower=?",
		eventID, strings.ToLower(email)).Scan(&dup); err != nil {
		return err
	}
	if dup > 0 {
		return conflict("this email has already signed up")
	}
	confirmed, _, err := counts(tx, eventID)
	if err != nil {
		return err
	}
	status := "waiting"
	if seats <= ev.seats-confirmed {
		status = "confirmed"
	}
	res, err := tx.Exec(`INSERT INTO guests(event_id, name, email, email_lower, seats, note, status, key_hash)
		VALUES(?,?,?,?,?,?,?,?)`,
		eventID, name, email, strings.ToLower(email), seats, note, status, hashKey(key))
	if err != nil {
		return err
	}
	gid, err := res.LastInsertId()
	if err != nil {
		return err
	}
	if err := tx.Commit(); err != nil {
		return err
	}
	g := guestOut{ID: gid, Name: name, Email: email, Seats: seats, Note: note, Status: status}
	return writeJSON(w, 201, createdGuest{guestOut: g, GuestKey: key})
}

func listGuests(w http.ResponseWriter, r *http.Request, eventID string) error {
	ev, err := findEvent(db, eventID)
	if err != nil {
		return err
	}
	if !keyOK(bearer(r), ev.hostHash) {
		return forbidden()
	}
	gs, err := loadGuests(db, eventID)
	if err != nil {
		return err
	}
	out := make([]guestOut, 0, len(gs))
	for _, g := range gs {
		out = append(out, g.out())
	}
	return writeJSON(w, 200, out)
}

func guestsCSV(w http.ResponseWriter, r *http.Request, eventID string) error {
	ev, err := findEvent(db, eventID)
	if err != nil {
		return err
	}
	if !keyOK(bearer(r), ev.hostHash) {
		return forbidden()
	}
	gs, err := loadGuests(db, eventID)
	if err != nil {
		return err
	}
	w.Header().Set("Content-Type", "text/csv; charset=utf-8")
	w.Header().Set("Content-Disposition", `attachment; filename="guests.csv"`)
	w.WriteHeader(http.StatusOK)
	cw := csv.NewWriter(w)
	_ = cw.Write([]string{"name", "email", "seats", "note", "status"})
	for _, g := range gs {
		_ = cw.Write([]string{g.name, g.email, strconv.Itoa(g.seats), g.note, g.status})
	}
	cw.Flush()
	if err := cw.Error(); err != nil {
		log.Printf("csv: %v", err)
	}
	return nil
}

func loadGuestFor(eventID string, gid int64) (*evRow, *gRow, error) {
	ev, err := findEvent(db, eventID)
	if err != nil {
		return nil, nil, err
	}
	g, err := findGuestFor(db, eventID, gid)
	if err != nil {
		return nil, nil, err
	}
	return ev, g, nil
}

func authGuest(r *http.Request, ev *evRow, g *gRow) error {
	k := bearer(r)
	if keyOK(k, ev.hostHash) || keyOK(k, g.keyHash) {
		return nil
	}
	return forbidden()
}

func getGuest(w http.ResponseWriter, r *http.Request, eventID string, gid int64) error {
	ev, g, err := loadGuestFor(eventID, gid)
	if err != nil {
		return err
	}
	if err := authGuest(r, ev, g); err != nil {
		return err
	}
	return writeJSON(w, 200, g.out())
}

func patchGuest(w http.ResponseWriter, r *http.Request, eventID string, gid int64) error {
	ev, g, err := loadGuestFor(eventID, gid)
	if err != nil {
		return err
	}
	if err := authGuest(r, ev, g); err != nil {
		return err
	}
	f, err := readFields(w, r)
	if err != nil {
		return err
	}
	name := g.name
	v, has, err := f.str("name")
	if err != nil {
		return err
	}
	if has {
		if !validName(v) {
			return badRequest("name must be 1-60 characters")
		}
		name = v
	}
	newSeats, seatsSet, err := f.intIn("seats", 1, 5)
	if err != nil {
		return err
	}
	seats := g.seats
	if seatsSet {
		seats = newSeats
	}
	note := g.note
	v, has, err = f.str("note")
	if err != nil {
		return err
	}
	if has {
		if !maxRunes(300)(v) {
			return badRequest("note must be at most 300 characters")
		}
		note = v
	}

	tx, err := db.Begin()
	if err != nil {
		return err
	}
	defer tx.Rollback()

	if seatsSet && g.status == "confirmed" && seats > g.seats {
		confirmed, _, err := counts(tx, eventID)
		if err != nil {
			return err
		}
		left := ev.seats - confirmed
		if seats-g.seats > left {
			return conflict("not enough free seats for this change")
		}
	}
	if _, err := tx.Exec("UPDATE guests SET name=?, seats=?, note=? WHERE id=? AND event_id=?",
		name, seats, note, gid, eventID); err != nil {
		return err
	}
	if err := promote(tx, eventID); err != nil {
		return err
	}
	g2, err := findGuestFor(tx, eventID, gid)
	if err != nil {
		return err
	}
	if err := tx.Commit(); err != nil {
		return err
	}
	return writeJSON(w, 200, g2.out())
}

func deleteGuest(w http.ResponseWriter, r *http.Request, eventID string, gid int64) error {
	ev, g, err := loadGuestFor(eventID, gid)
	if err != nil {
		return err
	}
	if err := authGuest(r, ev, g); err != nil {
		return err
	}
	tx, err := db.Begin()
	if err != nil {
		return err
	}
	defer tx.Rollback()
	if _, err := tx.Exec("DELETE FROM guests WHERE id=? AND event_id=?", gid, eventID); err != nil {
		return err
	}
	if err := promote(tx, eventID); err != nil {
		return err
	}
	if err := tx.Commit(); err != nil {
		return err
	}
	w.WriteHeader(http.StatusNoContent)
	return nil
}

// ---------- public page ----------

type pageData struct {
	Title       string
	Description string
	Website     string
	HasWebsite  bool
	StartsAt    string
	SeatsLeft   int
	Names       []string
}

var pageTmpl = template.Must(template.New("page").Parse(`<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{{.Title}}</title>
</head>
<body>
<h1>{{.Title}}</h1>
{{if .Description}}<p style="white-space: pre-wrap">{{.Description}}</p>{{end}}
{{if .HasWebsite}}<p>Website: <a href="{{.Website}}">{{.Website}}</a></p>{{end}}
<p>Starts: {{.StartsAt}}</p>
<p>Seats left: {{.SeatsLeft}}</p>
<h2>Guests</h2>
<ul>
{{range .Names}}<li>{{.}}</li>
{{end}}</ul>
</body>
</html>
`))

func eventPage(w http.ResponseWriter, id string) error {
	ev, err := findEvent(db, id)
	if err != nil {
		return err
	}
	rows, err := db.Query("SELECT name FROM guests WHERE event_id=? AND status='confirmed' ORDER BY id", id)
	if err != nil {
		return err
	}
	var names []string
	for rows.Next() {
		var n string
		if err := rows.Scan(&n); err != nil {
			rows.Close()
			return err
		}
		names = append(names, n)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return err
	}
	rows.Close()

	confirmed, _, err := counts(db, id)
	if err != nil {
		return err
	}
	data := pageData{
		Title:       ev.title,
		Description: ev.description,
		HasWebsite:  ev.website.Valid,
		StartsAt:    ev.starts,
		SeatsLeft:   ev.seats - confirmed,
		Names:       names,
	}
	if ev.website.Valid {
		data.Website = ev.website.String
	}
	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	w.WriteHeader(http.StatusOK)
	if err := pageTmpl.Execute(w, data); err != nil {
		log.Printf("page: %v", err)
	}
	return nil
}
```