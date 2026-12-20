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

var (
	db *sql.DB
	mu sync.Mutex
)

const (
	statusConfirmed = "confirmed"
	statusWaiting   = "waiting"
	maxBody         = 1 << 20
)

// ---------- errors ----------

type httpErr struct {
	code int
	msg  string
}

func (e *httpErr) Error() string { return e.msg }

func bad(msg string) error      { return &httpErr{http.StatusBadRequest, msg} }
func notFound(msg string) error { return &httpErr{http.StatusNotFound, msg} }
func forbidden() error          { return &httpErr{http.StatusForbidden, "forbidden"} }
func conflict(msg string) error { return &httpErr{http.StatusConflict, msg} }

func errBody(msg string) map[string]string { return map[string]string{"error": msg} }

func writeJSON(w http.ResponseWriter, code int, v any) {
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	w.WriteHeader(code)
	_ = json.NewEncoder(w).Encode(v)
}

func writeError(w http.ResponseWriter, err error) {
	var he *httpErr
	if errors.As(err, &he) {
		writeJSON(w, he.code, errBody(he.msg))
		return
	}
	log.Printf("internal error: %v", err)
	writeJSON(w, http.StatusInternalServerError, errBody("internal error"))
}

// ---------- models ----------

type Event struct {
	ID          string
	Title       string
	Description string
	Website     *string
	StartsAt    string
	Seats       int
	Listed      bool
	HostHash    string
}

type Guest struct {
	ID      int64
	EventID string
	Name    string
	Email   string
	Seats   int
	Note    string
	Status  string
	KeyHash string
}

// ---------- setup ----------

func initSchema() error {
	stmts := []string{
		`CREATE TABLE IF NOT EXISTS events (
			id TEXT PRIMARY KEY,
			title TEXT NOT NULL,
			description TEXT NOT NULL,
			website TEXT,
			starts_at TEXT NOT NULL,
			seats INTEGER NOT NULL,
			listed INTEGER NOT NULL,
			host_hash TEXT NOT NULL
		)`,
		`CREATE TABLE IF NOT EXISTS guests (
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			event_id TEXT NOT NULL,
			name TEXT NOT NULL,
			email TEXT NOT NULL,
			seats INTEGER NOT NULL,
			note TEXT NOT NULL,
			status TEXT NOT NULL,
			key_hash TEXT NOT NULL
		)`,
		`CREATE INDEX IF NOT EXISTS guests_by_event ON guests(event_id, id)`,
	}
	for _, s := range stmts {
		if _, err := db.Exec(s); err != nil {
			return err
		}
	}
	return nil
}

func main() {
	if len(os.Args) != 3 {
		fmt.Fprintln(os.Stderr, "usage: service PORT DATADIR")
		os.Exit(2)
	}
	port, dataDir := os.Args[1], os.Args[2]
	if err := os.MkdirAll(dataDir, 0o755); err != nil {
		log.Fatalf("data dir: %v", err)
	}
	abs, err := filepath.Abs(filepath.Join(dataDir, "events.db"))
	if err != nil {
		log.Fatal(err)
	}
	dsn := "file:" + abs + "?_pragma=busy_timeout(5000)&_pragma=journal_mode(WAL)&_pragma=foreign_keys(ON)"
	db, err = sql.Open("sqlite", dsn)
	if err != nil {
		log.Fatal(err)
	}
	db.SetMaxOpenConns(1)
	db.SetMaxIdleConns(1)
	db.SetConnMaxLifetime(0)
	if err := initSchema(); err != nil {
		log.Fatalf("schema: %v", err)
	}

	mux := http.NewServeMux()
	mux.HandleFunc("GET /health", func(w http.ResponseWriter, r *http.Request) {
		writeJSON(w, http.StatusOK, map[string]string{"status": "ok"})
	})
	mux.HandleFunc("POST /events", serve(createEvent))
	mux.HandleFunc("GET /events", serve(listEvents))
	mux.HandleFunc("GET /events/{id}", serve(getEvent))
	mux.HandleFunc("PATCH /events/{id}", serve(patchEvent))
	mux.HandleFunc("DELETE /events/{id}", serve(deleteEvent))
	mux.HandleFunc("POST /events/{id}/guests", serve(createGuest))
	mux.HandleFunc("GET /events/{id}/guests", serve(listGuests))
	mux.HandleFunc("GET /events/{id}/guests.csv", serve(guestsCSV))
	mux.HandleFunc("GET /events/{id}/guests/{gid}", serve(getGuest))
	mux.HandleFunc("PATCH /events/{id}/guests/{gid}", serve(patchGuest))
	mux.HandleFunc("DELETE /events/{id}/guests/{gid}", serve(deleteGuest))
	mux.HandleFunc("GET /e/{id}", serve(eventPage))

	top := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if _, pattern := mux.Handler(r); pattern != "" {
			mux.ServeHTTP(w, r)
			return
		}
		for _, m := range []string{"GET", "POST", "PUT", "PATCH", "DELETE"} {
			r2 := r.Clone(r.Context())
			r2.Method = m
			if _, p := mux.Handler(r2); p != "" {
				writeJSON(w, http.StatusMethodNotAllowed, errBody("method not allowed"))
				return
			}
		}
		writeJSON(w, http.StatusNotFound, errBody("not found"))
	})

	ln, err := net.Listen("tcp", net.JoinHostPort("127.0.0.1", port))
	if err != nil {
		log.Fatal(err)
	}
	srv := &http.Server{Handler: top, ReadHeaderTimeout: 10 * time.Second}
	log.Fatal(srv.Serve(ln))
}

type handler func(w http.ResponseWriter, r *http.Request, tx *sql.Tx) error

// serve runs every request under a global lock inside one transaction.
func serve(h handler) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		mu.Lock()
		defer mu.Unlock()
		defer func() {
			if rec := recover(); rec != nil {
				log.Printf("panic: %v", rec)
				writeJSON(w, http.StatusInternalServerError, errBody("internal error"))
			}
		}()
		tx, err := db.Begin()
		if err != nil {
			log.Printf("begin: %v", err)
			writeJSON(w, http.StatusInternalServerError, errBody("internal error"))
			return
		}
		defer tx.Rollback()
		if err := h(w, r, tx); err != nil {
			writeError(w, err)
			return
		}
		if err := tx.Commit(); err != nil {
			log.Printf("commit: %v", err)
		}
	}
}

// ---------- helpers: input ----------

func readBody(r *http.Request) (map[string]any, error) {
	data, err := io.ReadAll(io.LimitReader(r.Body, maxBody+1))
	if err != nil {
		return nil, bad("cannot read body")
	}
	if len(data) > maxBody {
		return nil, bad("body too large")
	}
	dec := json.NewDecoder(bytes.NewReader(data))
	dec.UseNumber()
	var v any
	if err := dec.Decode(&v); err != nil {
		return nil, bad("invalid JSON")
	}
	if _, err := dec.Token(); err != io.EOF {
		return nil, bad("invalid JSON")
	}
	m, ok := v.(map[string]any)
	if !ok {
		return nil, bad("body must be a JSON object")
	}
	return m, nil
}

func getString(m map[string]any, key string) (string, bool, error) {
	v, ok := m[key]
	if !ok {
		return "", false, nil
	}
	if v == nil {
		return "", true, bad(key + " must not be null")
	}
	s, isStr := v.(string)
	if !isStr {
		return "", true, bad(key + " must be a string")
	}
	return s, true, nil
}

func getInt(m map[string]any, key string) (int, bool, error) {
	v, ok := m[key]
	if !ok {
		return 0, false, nil
	}
	n, isNum := v.(json.Number)
	if !isNum {
		return 0, true, bad(key + " must be an integer")
	}
	i, err := strconv.Atoi(n.String())
	if err != nil {
		return 0, true, bad(key + " must be an integer")
	}
	return i, true, nil
}

func getBool(m map[string]any, key string) (bool, bool, error) {
	v, ok := m[key]
	if !ok {
		return false, false, nil
	}
	b, isBool := v.(bool)
	if !isBool {
		return false, true, bad(key + " must be a boolean")
	}
	return b, true, nil
}

// getWebsite: absent or null gives nil; present string is validated.
func getWebsite(m map[string]any) (*string, bool, error) {
	v, ok := m["website"]
	if !ok {
		return nil, false, nil
	}
	if v == nil {
		return nil, true, nil
	}
	s, isStr := v.(string)
	if !isStr {
		return nil, true, bad("website must be a string")
	}
	if err := checkWebsite(s); err != nil {
		return nil, true, err
	}
	return &s, true, nil
}

// ---------- validation ----------

func checkTitle(s string) error {
	n := utf8.RuneCountInString(s)
	if n < 1 || n > 100 || strings.TrimSpace(s) == "" {
		return bad("title must be 1-100 characters")
	}
	return nil
}

func checkDescription(s string) error {
	if utf8.RuneCountInString(s) > 2000 {
		return bad("description must be at most 2000 characters")
	}
	return nil
}

func checkWebsite(s string) error {
	n := utf8.RuneCountInString(s)
	if n < 1 || n > 300 {
		return bad("website must be 1-300 characters")
	}
	if strings.ContainsAny(s, " \t\r\n") {
		return bad("website must not contain spaces")
	}
	lower := strings.ToLower(s)
	if !strings.HasPrefix(lower, "http://") && !strings.HasPrefix(lower, "https://") {
		return bad("website must start with http:// or https://")
	}
	u, err := url.Parse(s)
	if err != nil || u.Host == "" || (u.Scheme != "http" && u.Scheme != "https") {
		return bad("website must be a valid http or https address")
	}
	return nil
}

func parseStartsAt(s string) (time.Time, bool) {
	if t, err := time.Parse("2006-01-02T15:04", s); err == nil {
		return t, true
	}
	if t, err := time.Parse("2006-01-02T15:04:05", s); err == nil {
		return t, true
	}
	return time.Time{}, false
}

func checkStartsAt(s string) error {
	if _, ok := parseStartsAt(s); !ok {
		return bad("starts_at must look like 2031-05-20T19:30")
	}
	return nil
}

func checkSeats(n int) error {
	if n < 1 || n > 1000 {
		return bad("seats must be between 1 and 1000")
	}
	return nil
}

func checkGuestName(s string) error {
	n := utf8.RuneCountInString(s)
	if n < 1 || n > 60 || strings.TrimSpace(s) == "" {
		return bad("name must be 1-60 characters")
	}
	return nil
}

func checkEmail(s string) error {
	if utf8.RuneCountInString(s) < 1 || utf8.RuneCountInString(s) > 100 {
		return bad("email must be 1-100 characters")
	}
	if strings.ContainsAny(s, " \t\r\n") {
		return bad("email must not contain spaces")
	}
	if strings.Count(s, "@") != 1 {
		return bad("email must contain exactly one @")
	}
	idx := strings.Index(s, "@")
	before, after := s[:idx], s[idx+1:]
	if before == "" || after == "" {
		return bad("email must have text before and after @")
	}
	return nil
}

func checkNote(s string) error {
	if utf8.RuneCountInString(s) > 300 {
		return bad("note must be at most 300 characters")
	}
	return nil
}

func checkGuestSeats(n int) error {
	if n < 1 || n > 5 {
		return bad("seats must be between 1 and 5")
	}
	return nil
}

// ---------- helpers: keys and ids ----------

func randBytes(n int) []byte {
	b := make([]byte, n)
	if _, err := rand.Read(b); err != nil {
		panic(err)
	}
	return b
}

func newID() string  { return hex.EncodeToString(randBytes(8)) }
func newKey() string { return base64.RawURLEncoding.EncodeToString(randBytes(24)) }

func hashKey(k string) string {
	sum := sha256.Sum256([]byte(k))
	return hex.EncodeToString(sum[:])
}

func keyMatches(storedHash, presented string) bool {
	if presented == "" {
		return false
	}
	return subtle.ConstantTimeCompare([]byte(storedHash), []byte(hashKey(presented))) == 1
}

func bearerToken(r *http.Request) string {
	h := strings.TrimSpace(r.Header.Get("Authorization"))
	if len(h) <= 7 || !strings.EqualFold(h[:7], "Bearer ") {
		return ""
	}
	return strings.TrimSpace(h[7:])
}

func hostKeyOK(r *http.Request, ev *Event) bool {
	return keyMatches(ev.HostHash, bearerToken(r))
}

func guestKeyOK(r *http.Request, ev *Event, g *Guest) bool {
	k := bearerToken(r)
	return keyMatches(g.KeyHash, k) || keyMatches(ev.HostHash, k)
}

// ---------- helpers: storage ----------

type rowScanner interface {
	Scan(dest ...any) error
}

func scanEvent(s rowScanner) (*Event, error) {
	var e Event
	var web sql.NullString
	var listed int
	if err := s.Scan(&e.ID, &e.Title, &e.Description, &web, &e.StartsAt, &e.Seats, &listed, &e.HostHash); err != nil {
		return nil, err
	}
	if web.Valid {
		w := web.String
		e.Website = &w
	}
	e.Listed = listed != 0
	return &e, nil
}

func queryEvents(tx *sql.Tx, query string, args ...any) ([]*Event, error) {
	rows, err := tx.Query(query, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []*Event
	for rows.Next() {
		e, err := scanEvent(rows)
		if err != nil {
			return nil, err
		}
		out = append(out, e)
	}
	return out, rows.Err()
}

const eventColumns = `id, title, description, website, starts_at, seats, listed, host_hash`

func findEvent(tx *sql.Tx, id string) (*Event, error) {
	evs, err := queryEvents(tx, `SELECT `+eventColumns+` FROM events WHERE id = ?`, id)
	if err != nil {
		return nil, err
	}
	if len(evs) == 0 {
		return nil, notFound("event not found")
	}
	return evs[0], nil
}

func loadGuests(tx *sql.Tx, eventID string) ([]*Guest, error) {
	rows, err := tx.Query(`SELECT id, event_id, name, email, seats, note, status, key_hash
		FROM guests WHERE event_id = ? ORDER BY id`, eventID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []*Guest
	for rows.Next() {
		var g Guest
		if err := rows.Scan(&g.ID, &g.EventID, &g.Name, &g.Email, &g.Seats, &g.Note, &g.Status, &g.KeyHash); err != nil {
			return nil, err
		}
		out = append(out, &g)
	}
	return out, rows.Err()
}

func findGuest(gs []*Guest, raw string) (*Guest, error) {
	id, err := strconv.ParseInt(raw, 10, 64)
	if err != nil {
		return nil, notFound("guest not found")
	}
	for _, g := range gs {
		if g.ID == id {
			return g, nil
		}
	}
	return nil, notFound("guest not found")
}

func updateGuest(tx *sql.Tx, g *Guest) error {
	_, err := tx.Exec(`UPDATE guests SET name = ?, seats = ?, note = ?, status = ? WHERE id = ?`,
		g.Name, g.Seats, g.Note, g.Status, g.ID)
	return err
}

// ---------- helpers: seats and waiting list ----------

func confirmedSeats(gs []*Guest) int {
	used := 0
	for _, g := range gs {
		if g.Status == statusConfirmed {
			used += g.Seats
		}
	}
	return used
}

// eventStats returns seats left and number of waiting guests.
func eventStats(e *Event, gs []*Guest) (int, int) {
	waiting := 0
	for _, g := range gs {
		if g.Status == statusWaiting {
			waiting++
		}
	}
	return e.Seats - confirmedSeats(gs), waiting
}

// promote confirms waiting guests in sign-up order whenever they fit.
func promote(tx *sql.Tx, ev *Event, gs []*Guest) error {
	left := ev.Seats - confirmedSeats(gs)
	for _, g := range gs {
		if g.Status != statusWaiting {
			continue
		}
		if g.Seats <= left {
			g.Status = statusConfirmed
			left -= g.Seats
			if _, err := tx.Exec(`UPDATE guests SET status = ? WHERE id = ?`, statusConfirmed, g.ID); err != nil {
				return err
			}
		}
	}
	return nil
}

// ---------- helpers: output ----------

func nullableStr(p *string) any {
	if p == nil {
		return nil
	}
	return *p
}

func boolInt(b bool) int {
	if b {
		return 1
	}
	return 0
}

func eventJSON(e *Event, seatsLeft, waiting int) map[string]any {
	var website any
	if e.Website != nil {
		website = *e.Website
	}
	return map[string]any{
		"id":          e.ID,
		"title":       e.Title,
		"description": e.Description,
		"website":     website,
		"starts_at":   e.StartsAt,
		"seats":       e.Seats,
		"listed":      e.Listed,
		"seats_left":  seatsLeft,
		"waiting":     waiting,
	}
}

func guestJSON(g *Guest) map[string]any {
	return map[string]any{
		"id":     g.ID,
		"name":   g.Name,
		"email":  g.Email,
		"seats":  g.Seats,
		"note":   g.Note,
		"status": g.Status,
	}
}

func startsBefore(a, b string) bool {
	ta, oka := parseStartsAt(a)
	tb, okb := parseStartsAt(b)
	if oka && okb {
		return ta.Before(tb)
	}
	return a < b
}

// ---------- event handlers ----------

func createEvent(w http.ResponseWriter, r *http.Request, tx *sql.Tx) error {
	m, err := readBody(r)
	if err != nil {
		return err
	}
	title, ok, err := getString(m, "title")
	if err != nil {
		return err
	}
	if !ok {
		return bad("title is required")
	}
	if err := checkTitle(title); err != nil {
		return err
	}
	description, present, err := getString(m, "description")
	if err != nil {
		return err
	}
	if !present {
		description = ""
	}
	if err := checkDescription(description); err != nil {
		return err
	}
	website, _, err := getWebsite(m)
	if err != nil {
		return err
	}
	startsAt, ok, err := getString(m, "starts_at")
	if err != nil {
		return err
	}
	if !ok {
		return bad("starts_at is required")
	}
	if err := checkStartsAt(startsAt); err != nil {
		return err
	}
	seats, ok, err := getInt(m, "seats")
	if err != nil {
		return err
	}
	if !ok {
		return bad("seats is required")
	}
	if err := checkSeats(seats); err != nil {
		return err
	}
	listed, present, err := getBool(m, "listed")
	if err != nil {
		return err
	}
	if !present {
		listed = true
	}

	hostKey := newKey()
	ev := &Event{
		ID:          newID(),
		Title:       title,
		Description: description,
		Website:     website,
		StartsAt:    startsAt,
		Seats:       seats,
		Listed:      listed,
		HostHash:    hashKey(hostKey),
	}
	if _, err := tx.Exec(`INSERT INTO events (id, title, description, website, starts_at, seats, listed, host_hash)
		VALUES (?, ?, ?, ?, ?, ?, ?, ?)`,
		ev.ID, ev.Title, ev.Description, nullableStr(ev.Website), ev.StartsAt, ev.Seats, boolInt(ev.Listed), ev.HostHash); err != nil {
		return err
	}
	body := eventJSON(ev, ev.Seats, 0)
	body["host_key"] = hostKey
	writeJSON(w, http.StatusCreated, body)
	return nil
}

func listEvents(w http.ResponseWriter, r *http.Request, tx *sql.Tx) error {
	q := r.URL.Query()
	sortBy := "starts_at"
	if vals, ok := q["sort"]; ok {
		if len(vals) == 0 || (vals[0] != "starts_at" && vals[0] != "title") {
			return bad("sort must be starts_at or title")
		}
		sortBy = vals[0]
	}
	needle := strings.ToLower(q.Get("q"))

	all, err := queryEvents(tx, `SELECT `+eventColumns+` FROM events WHERE listed = 1 ORDER BY rowid`)
	if err != nil {
		return err
	}
	evs := make([]*Event, 0, len(all))
	for _, e := range all {
		if needle == "" || strings.Contains(strings.ToLower(e.Title), needle) {
			evs = append(evs, e)
		}
	}
	if sortBy == "title" {
		sort.SliceStable(evs, func(i, j int) bool { return evs[i].Title < evs[j].Title })
	} else {
		sort.SliceStable(evs, func(i, j int) bool { return startsBefore(evs[i].StartsAt, evs[j].StartsAt) })
	}
	out := make([]map[string]any, 0, len(evs))
	for _, e := range evs {
		gs, err := loadGuests(tx, e.ID)
		if err != nil {
			return err
		}
		left, waiting := eventStats(e, gs)
		out = append(out, eventJSON(e, left, waiting))
	}
	writeJSON(w, http.StatusOK, out)
	return nil
}

func getEvent(w http.ResponseWriter, r *http.Request, tx *sql.Tx) error {
	ev, err := findEvent(tx, r.PathValue("id"))
	if err != nil {
		return err
	}
	gs, err := loadGuests(tx, ev.ID)
	if err != nil {
		return err
	}
	left, waiting := eventStats(ev, gs)
	writeJSON(w, http.StatusOK, eventJSON(ev, left, waiting))
	return nil
}

func patchEvent(w http.ResponseWriter, r *http.Request, tx *sql.Tx) error {
	ev, err := findEvent(tx, r.PathValue("id"))
	if err != nil {
		return err
	}
	if !hostKeyOK(r, ev) {
		return forbidden()
	}
	m, err := readBody(r)
	if err != nil {
		return err
	}
	nev := *ev

	title, hasTitle, err := getString(m, "title")
	if err != nil {
		return err
	}
	if hasTitle {
		if err := checkTitle(title); err != nil {
			return err
		}
		nev.Title = title
	}
	description, hasDesc, err := getString(m, "description")
	if err != nil {
		return err
	}
	if hasDesc {
		if err := checkDescription(description); err != nil {
			return err
		}
		nev.Description = description
	}
	website, hasWeb, err := getWebsite(m)
	if err != nil {
		return err
	}
	if hasWeb {
		nev.Website = website
	}
	startsAt, hasStart, err := getString(m, "starts_at")
	if err != nil {
		return err
	}
	if hasStart {
		if err := checkStartsAt(startsAt); err != nil {
			return err
		}
		nev.StartsAt = startsAt
	}
	seats, hasSeats, err := getInt(m, "seats")
	if err != nil {
		return err
	}
	if hasSeats {
		if err := checkSeats(seats); err != nil {
			return err
		}
		nev.Seats = seats
	}
	listed, hasListed, err := getBool(m, "listed")
	if err != nil {
		return err
	}
	if hasListed {
		nev.Listed = listed
	}

	gs, err := loadGuests(tx, ev.ID)
	if err != nil {
		return err
	}
	if confirmedSeats(gs) > nev.Seats {
		return conflict("fewer seats than confirmed guests")
	}
	if err := promote(tx, &nev, gs); err != nil {
		return err
	}
	if _, err := tx.Exec(`UPDATE events SET title = ?, description = ?, website = ?, starts_at = ?, seats = ?, listed = ?
		WHERE id = ?`,
		nev.Title, nev.Description, nullableStr(nev.Website), nev.StartsAt, nev.Seats, boolInt(nev.Listed), nev.ID); err != nil {
		return err
	}
	left, waiting := eventStats(&nev, gs)
	writeJSON(w, http.StatusOK, eventJSON(&nev, left, waiting))
	return nil
}

func deleteEvent(w http.ResponseWriter, r *http.Request, tx *sql.Tx) error {
	ev, err := findEvent(tx, r.PathValue("id"))
	if err != nil {
		return err
	}
	if !hostKeyOK(r, ev) {
		return forbidden()
	}
	if _, err := tx.Exec(`DELETE FROM guests WHERE event_id = ?`, ev.ID); err != nil {
		return err
	}
	if _, err := tx.Exec(`DELETE FROM events WHERE id = ?`, ev.ID); err != nil {
		return err
	}
	w.WriteHeader(http.StatusNoContent)
	return nil
}

// ---------- guest handlers ----------

func createGuest(w http.ResponseWriter, r *http.Request, tx *sql.Tx) error {
	ev, err := findEvent(tx, r.PathValue("id"))
	if err != nil {
		return err
	}
	m, err := readBody(r)
	if err != nil {
		return err
	}
	name, ok, err := getString(m, "name")
	if err != nil {
		return err
	}
	if !ok {
		return bad("name is required")
	}
	if err := checkGuestName(name); err != nil {
		return err
	}
	email, ok, err := getString(m, "email")
	if err != nil {
		return err
	}
	if !ok {
		return bad("email is required")
	}
	if err := checkEmail(email); err != nil {
		return err
	}
	seats, present, err := getInt(m, "seats")
	if err != nil {
		return err
	}
	if !present {
		seats = 1
	}
	if err := checkGuestSeats(seats); err != nil {
		return err
	}
	note, present, err := getString(m, "note")
	if err != nil {
		return err
	}
	if !present {
		note = ""
	}
	if err := checkNote(note); err != nil {
		return err
	}

	gs, err := loadGuests(tx, ev.ID)
	if err != nil {
		return err
	}
	for _, g := range gs {
		if strings.EqualFold(g.Email, email) {
			return conflict("this email has already signed up")
		}
	}
	left, _ := eventStats(ev, gs)
	status := statusWaiting
	if seats <= left {
		status = statusConfirmed
	}
	key := newKey()
	res, err := tx.Exec(`INSERT INTO guests (event_id, name, email, seats, note, status, key_hash)
		VALUES (?, ?, ?, ?, ?, ?, ?)`,
		ev.ID, name, email, seats, note, status, hashKey(key))
	if err != nil {
		return err
	}
	id, err := res.LastInsertId()
	if err != nil {
		return err
	}
	g := &Guest{ID: id, EventID: ev.ID, Name: name, Email: email, Seats: seats, Note: note, Status: status}
	body := guestJSON(g)
	body["guest_key"] = key
	writeJSON(w, http.StatusCreated, body)
	return nil
}

func listGuests(w http.ResponseWriter, r *http.Request, tx *sql.Tx) error {
	ev, err := findEvent(tx, r.PathValue("id"))
	if err != nil {
		return err
	}
	if !hostKeyOK(r, ev) {
		return forbidden()
	}
	gs, err := loadGuests(tx, ev.ID)
	if err != nil {
		return err
	}
	out := make([]map[string]any, 0, len(gs))
	for _, g := range gs {
		out = append(out, guestJSON(g))
	}
	writeJSON(w, http.StatusOK, out)
	return nil
}

func guestsCSV(w http.ResponseWriter, r *http.Request, tx *sql.Tx) error {
	ev, err := findEvent(tx, r.PathValue("id"))
	if err != nil {
		return err
	}
	if !hostKeyOK(r, ev) {
		return forbidden()
	}
	gs, err := loadGuests(tx, ev.ID)
	if err != nil {
		return err
	}
	var buf bytes.Buffer
	cw := csv.NewWriter(&buf)
	if err := cw.Write([]string{"name", "email", "seats", "note", "status"}); err != nil {
		return err
	}
	for _, g := range gs {
		if err := cw.Write([]string{g.Name, g.Email, strconv.Itoa(g.Seats), g.Note, g.Status}); err != nil {
			return err
		}
	}
	cw.Flush()
	if err := cw.Error(); err != nil {
		return err
	}
	w.Header().Set("Content-Type", "text/csv; charset=utf-8")
	w.Header().Set("Content-Disposition", `attachment; filename="guests.csv"`)
	w.WriteHeader(http.StatusOK)
	_, _ = w.Write(buf.Bytes())
	return nil
}

func getGuest(w http.ResponseWriter, r *http.Request, tx *sql.Tx) error {
	ev, err := findEvent(tx, r.PathValue("id"))
	if err != nil {
		return err
	}
	gs, err := loadGuests(tx, ev.ID)
	if err != nil {
		return err
	}
	g, err := findGuest(gs, r.PathValue("gid"))
	if err != nil {
		return err
	}
	if !guestKeyOK(r, ev, g) {
		return forbidden()
	}
	writeJSON(w, http.StatusOK, guestJSON(g))
	return nil
}

func patchGuest(w http.ResponseWriter, r *http.Request, tx *sql.Tx) error {
	ev, err := findEvent(tx, r.PathValue("id"))
	if err != nil {
		return err
	}
	gs, err := loadGuests(tx, ev.ID)
	if err != nil {
		return err
	}
	g, err := findGuest(gs, r.PathValue("gid"))
	if err != nil {
		return err
	}
	if !guestKeyOK(r, ev, g) {
		return forbidden()
	}
	m, err := readBody(r)
	if err != nil {
		return err
	}
	name, hasName, err := getString(m, "name")
	if err != nil {
		return err
	}
	if hasName {
		if err := checkGuestName(name); err != nil {
			return err
		}
	}
	note, hasNote, err := getString(m, "note")
	if err != nil {
		return err
	}
	if hasNote {
		if err := checkNote(note); err != nil {
			return err
		}
	}
	seats, hasSeats, err := getInt(m, "seats")
	if err != nil {
		return err
	}
	if hasSeats {
		if err := checkGuestSeats(seats); err != nil {
			return err
		}
	}
	newSeats := g.Seats
	if hasSeats {
		newSeats = seats
	}
	if g.Status == statusConfirmed && newSeats > g.Seats {
		free := ev.Seats - confirmedSeats(gs)
		if newSeats-g.Seats > free {
			return conflict("not enough free seats for this change")
		}
	}
	if hasName {
		g.Name = name
	}
	if hasNote {
		g.Note = note
	}
	g.Seats = newSeats
	if err := promote(tx, ev, gs); err != nil {
		return err
	}
	if err := updateGuest(tx, g); err != nil {
		return err
	}
	writeJSON(w, http.StatusOK, guestJSON(g))
	return nil
}

func deleteGuest(w http.ResponseWriter, r *http.Request, tx *sql.Tx) error {
	ev, err := findEvent(tx, r.PathValue("id"))
	if err != nil {
		return err
	}
	gs, err := loadGuests(tx, ev.ID)
	if err != nil {
		return err
	}
	g, err := findGuest(gs, r.PathValue("gid"))
	if err != nil {
		return err
	}
	if !guestKeyOK(r, ev, g) {
		return forbidden()
	}
	if _, err := tx.Exec(`DELETE FROM guests WHERE id = ?`, g.ID); err != nil {
		return err
	}
	rest := make([]*Guest, 0, len(gs))
	for _, x := range gs {
		if x != g {
			rest = append(rest, x)
		}
	}
	if err := promote(tx, ev, rest); err != nil {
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
	StartsAt    string
	SeatsLeft   int
	Names       []string
}

var pageTmpl = template.Must(template.New("event").Parse(`<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{{.Title}}</title>
</head>
<body>
<h1>{{.Title}}</h1>
{{if .Description}}<p style="white-space: pre-wrap">{{.Description}}</p>{{end}}
{{if .Website}}<p>Website: <a href="{{.Website}}" rel="nofollow noopener noreferrer">{{.Website}}</a></p>{{end}}
<p>Start: {{.StartsAt}}</p>
<p>Seats left: {{.SeatsLeft}}</p>
<h2>Guests</h2>
{{if .Names}}<ul>
{{range .Names}}<li>{{.}}</li>
{{end}}</ul>{{else}}<p>No confirmed guests yet.</p>{{end}}
</body>
</html>
`))

func eventPage(w http.ResponseWriter, r *http.Request, tx *sql.Tx) error {
	ev, err := findEvent(tx, r.PathValue("id"))
	if err != nil {
		return err
	}
	gs, err := loadGuests(tx, ev.ID)
	if err != nil {
		return err
	}
	left, _ := eventStats(ev, gs)
	data := pageData{
		Title:       ev.Title,
		Description: ev.Description,
		StartsAt:    ev.StartsAt,
		SeatsLeft:   left,
		Names:       []string{},
	}
	if ev.Website != nil {
		data.Website = *ev.Website
	}
	for _, g := range gs {
		if g.Status == statusConfirmed {
			data.Names = append(data.Names, g.Name)
		}
	}
	var buf bytes.Buffer
	if err := pageTmpl.Execute(&buf, data); err != nil {
		return err
	}
	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	w.WriteHeader(http.StatusOK)
	_, _ = w.Write(buf.Bytes())
	return nil
}
```