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

const maxBody = 1 << 20

// ---------- querier / errors / replies ----------

type querier interface {
	Exec(query string, args ...any) (sql.Result, error)
	Query(query string, args ...any) (*sql.Rows, error)
	QueryRow(query string, args ...any) *sql.Row
}

type scanner interface {
	Scan(dest ...any) error
}

type httpErr struct {
	code int
	msg  string
}

func (e *httpErr) Error() string { return e.msg }

func badRequest(msg string) error { return &httpErr{http.StatusBadRequest, msg} }
func notFound(msg string) error   { return &httpErr{http.StatusNotFound, msg} }
func forbidden() error            { return &httpErr{http.StatusForbidden, "forbidden"} }
func conflict(msg string) error   { return &httpErr{http.StatusConflict, msg} }

type reply struct {
	code  int
	ctype string
	body  any
	raw   []byte
}

func jsonReply(code int, body any) reply { return reply{code: code, body: body} }

func writeJSON(w http.ResponseWriter, code int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(code)
	_ = json.NewEncoder(w).Encode(v)
}

func writeErr(w http.ResponseWriter, err error) {
	code := http.StatusInternalServerError
	msg := "internal error"
	var he *httpErr
	if errors.As(err, &he) {
		code = he.code
		msg = he.msg
	} else {
		log.Printf("internal error: %v", err)
	}
	writeJSON(w, code, map[string]string{"error": msg})
}

func writeReply(w http.ResponseWriter, rep reply) {
	if rep.code == http.StatusNoContent {
		w.WriteHeader(http.StatusNoContent)
		return
	}
	if rep.ctype != "" {
		w.Header().Set("Content-Type", rep.ctype)
		w.WriteHeader(rep.code)
		_, _ = w.Write(rep.raw)
		return
	}
	writeJSON(w, rep.code, rep.body)
}

// ---------- server ----------

type server struct {
	db *sql.DB
	mu sync.Mutex
}

func (s *server) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	if r.URL.Path == "/health" {
		if r.Method != http.MethodGet && r.Method != http.MethodHead {
			writeErr(w, &httpErr{http.StatusMethodNotAllowed, "method not allowed"})
			return
		}
		writeJSON(w, http.StatusOK, map[string]string{"status": "ok"})
		return
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	tx, err := s.db.Begin()
	if err != nil {
		writeErr(w, err)
		return
	}
	rep, err := route(tx, r)
	if err != nil {
		_ = tx.Rollback()
		writeErr(w, err)
		return
	}
	if err := tx.Commit(); err != nil {
		writeErr(w, err)
		return
	}
	writeReply(w, rep)
}

func route(q querier, r *http.Request) (reply, error) {
	seg := strings.Split(strings.Trim(r.URL.Path, "/"), "/")
	n := len(seg)
	m := r.Method
	switch {
	case n == 1 && seg[0] == "events":
		switch m {
		case http.MethodGet:
			return listEvents(q, r)
		case http.MethodPost:
			return createEvent(q, r)
		}
	case n == 2 && seg[0] == "events":
		switch m {
		case http.MethodGet:
			return getEvent(q, seg[1])
		case http.MethodPatch:
			return patchEvent(q, r, seg[1])
		case http.MethodDelete:
			return deleteEvent(q, r, seg[1])
		}
	case n == 3 && seg[0] == "events" && seg[2] == "guests":
		switch m {
		case http.MethodGet:
			return listGuests(q, r, seg[1])
		case http.MethodPost:
			return addGuest(q, r, seg[1])
		}
	case n == 3 && seg[0] == "events" && seg[2] == "guests.csv":
		if m == http.MethodGet {
			return guestsCSV(q, r, seg[1])
		}
	case n == 4 && seg[0] == "events" && seg[2] == "guests":
		switch m {
		case http.MethodGet:
			return getGuest(q, r, seg[1], seg[3])
		case http.MethodPatch:
			return patchGuest(q, r, seg[1], seg[3])
		case http.MethodDelete:
			return deleteGuest(q, r, seg[1], seg[3])
		}
	case n == 2 && seg[0] == "e":
		if m == http.MethodGet {
			return page(q, seg[1])
		}
	default:
		return reply{}, notFound("not found")
	}
	return reply{}, &httpErr{http.StatusMethodNotAllowed, "method not allowed"}
}

// ---------- helpers ----------

func randBytes(n int) []byte {
	b := make([]byte, n)
	if _, err := rand.Read(b); err != nil {
		panic(err)
	}
	return b
}

func randToken(n int) string { return base64.RawURLEncoding.EncodeToString(randBytes(n)) }
func newEventID() string     { return hex.EncodeToString(randBytes(8)) }

func hashKey(k string) string {
	sum := sha256.Sum256([]byte(k))
	return hex.EncodeToString(sum[:])
}

func bearerToken(r *http.Request) string {
	h := r.Header.Get("Authorization")
	if len(h) < 7 || !strings.EqualFold(h[:7], "Bearer ") {
		return ""
	}
	return strings.TrimSpace(h[7:])
}

func keyMatches(token, storedHash string) bool {
	if token == "" {
		return false
	}
	return subtle.ConstantTimeCompare([]byte(hashKey(token)), []byte(storedHash)) == 1
}

func requireHost(r *http.Request, ev *eventRec) error {
	if !keyMatches(bearerToken(r), ev.HostHash) {
		return forbidden()
	}
	return nil
}

func requireGuest(r *http.Request, ev *eventRec, g *guestRec) error {
	tok := bearerToken(r)
	if keyMatches(tok, ev.HostHash) || keyMatches(tok, g.KeyHash) {
		return nil
	}
	return forbidden()
}

func readObject(r *http.Request) (map[string]json.RawMessage, error) {
	body, err := io.ReadAll(io.LimitReader(r.Body, maxBody+1))
	if err != nil || len(body) > maxBody {
		return nil, badRequest("invalid request body")
	}
	var m map[string]json.RawMessage
	if err := json.Unmarshal(body, &m); err != nil || m == nil {
		return nil, badRequest("request body must be a JSON object")
	}
	return m, nil
}

func getStr(m map[string]json.RawMessage, key string) (string, bool, error) {
	raw, ok := m[key]
	if !ok {
		return "", false, nil
	}
	t := bytes.TrimSpace(raw)
	if len(t) == 0 || t[0] != '"' {
		return "", true, badRequest(key + " must be a string")
	}
	var s string
	if err := json.Unmarshal(t, &s); err != nil {
		return "", true, badRequest(key + " must be a string")
	}
	return s, true, nil
}

func getInt(m map[string]json.RawMessage, key string) (int, bool, error) {
	raw, ok := m[key]
	if !ok {
		return 0, false, nil
	}
	t := bytes.TrimSpace(raw)
	if len(t) == 0 || !(t[0] == '-' || (t[0] >= '0' && t[0] <= '9')) {
		return 0, true, badRequest(key + " must be an integer")
	}
	var num json.Number
	if err := json.Unmarshal(t, &num); err != nil {
		return 0, true, badRequest(key + " must be an integer")
	}
	v, err := strconv.ParseInt(num.String(), 10, 64)
	if err != nil {
		return 0, true, badRequest(key + " must be an integer")
	}
	return int(v), true, nil
}

func getBool(m map[string]json.RawMessage, key string) (bool, bool, error) {
	raw, ok := m[key]
	if !ok {
		return false, false, nil
	}
	t := string(bytes.TrimSpace(raw))
	if t != "true" && t != "false" {
		return false, true, badRequest(key + " must be a boolean")
	}
	return t == "true", true, nil
}

func runeLen(s string) int { return utf8.RuneCountInString(s) }

func validStarts(s string) bool {
	for _, layout := range []string{"2006-01-02T15:04", "2006-01-02T15:04:05"} {
		if _, err := time.Parse(layout, s); err == nil {
			return true
		}
	}
	return false
}

func validWebsite(s string) bool {
	if runeLen(s) > 300 {
		return false
	}
	u, err := url.Parse(s)
	if err != nil {
		return false
	}
	if u.Scheme != "http" && u.Scheme != "https" {
		return false
	}
	return u.Host != ""
}

func validEmail(e string) bool {
	if runeLen(e) > 100 {
		return false
	}
	if strings.Count(e, "@") != 1 {
		return false
	}
	i := strings.Index(e, "@")
	return i > 0 && i < len(e)-1
}

func boolInt(b bool) int {
	if b {
		return 1
	}
	return 0
}

func nullStr(p *string) any {
	if p == nil {
		return nil
	}
	return *p
}

// ---------- events ----------

type EventOut struct {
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

type eventRec struct {
	ID          string
	Title       string
	Description string
	Website     *string
	StartsAt    string
	Seats       int
	Listed      bool
	HostHash    string
	SeatsLeft   int
	Waiting     int
}

func (e *eventRec) out() EventOut {
	return EventOut{
		ID: e.ID, Title: e.Title, Description: e.Description, Website: e.Website,
		StartsAt: e.StartsAt, Seats: e.Seats, Listed: e.Listed,
		SeatsLeft: e.SeatsLeft, Waiting: e.Waiting,
	}
}

const eventCols = `e.id, e.title, e.description, e.website, e.starts_at, e.seats, e.listed, e.host_hash,
 COALESCE((SELECT SUM(g.seats) FROM guests g WHERE g.event_id = e.id AND g.status = 'confirmed'), 0),
 (SELECT COUNT(*) FROM guests g WHERE g.event_id = e.id AND g.status = 'waiting')`

func scanEvent(sc scanner) (*eventRec, error) {
	var e eventRec
	var web sql.NullString
	var listed, taken int
	if err := sc.Scan(&e.ID, &e.Title, &e.Description, &web, &e.StartsAt, &e.Seats,
		&listed, &e.HostHash, &taken, &e.Waiting); err != nil {
		return nil, err
	}
	if web.Valid {
		v := web.String
		e.Website = &v
	}
	e.Listed = listed != 0
	e.SeatsLeft = e.Seats - taken
	return &e, nil
}

func loadEvent(q querier, id string) (*eventRec, error) {
	ev, err := scanEvent(q.QueryRow("SELECT "+eventCols+" FROM events e WHERE e.id = ?", id))
	if errors.Is(err, sql.ErrNoRows) {
		return nil, notFound("event not found")
	}
	if err != nil {
		return nil, err
	}
	return ev, nil
}

type eventFields struct {
	title       *string
	description *string
	websiteSet  bool
	website     *string
	startsAt    *string
	seats       *int
	listed      *bool
}

func parseEventFields(m map[string]json.RawMessage) (eventFields, error) {
	var f eventFields
	if s, ok, err := getStr(m, "title"); err != nil {
		return f, err
	} else if ok {
		if n := runeLen(s); n < 1 || n > 100 {
			return f, badRequest("title must be 1-100 characters")
		}
		f.title = &s
	}
	if s, ok, err := getStr(m, "description"); err != nil {
		return f, err
	} else if ok {
		if runeLen(s) > 2000 {
			return f, badRequest("description must be at most 2000 characters")
		}
		f.description = &s
	}
	if raw, ok := m["website"]; ok {
		f.websiteSet = true
		if string(bytes.TrimSpace(raw)) != "null" {
			s, _, err := getStr(m, "website")
			if err != nil {
				return f, err
			}
			if !validWebsite(s) {
				return f, badRequest("website must be an http:// or https:// address")
			}
			f.website = &s
		}
	}
	if s, ok, err := getStr(m, "starts_at"); err != nil {
		return f, err
	} else if ok {
		if !validStarts(s) {
			return f, badRequest("starts_at must look like 2031-05-20T19:30")
		}
		f.startsAt = &s
	}
	if v, ok, err := getInt(m, "seats"); err != nil {
		return f, err
	} else if ok {
		if v < 1 || v > 1000 {
			return f, badRequest("seats must be 1-1000")
		}
		f.seats = &v
	}
	if v, ok, err := getBool(m, "listed"); err != nil {
		return f, err
	} else if ok {
		f.listed = &v
	}
	return f, nil
}

func listEvents(q querier, r *http.Request) (reply, error) {
	qs := r.URL.Query()
	sortBy := "starts_at"
	if vals, ok := qs["sort"]; ok {
		v := ""
		if len(vals) > 0 {
			v = vals[0]
		}
		if v != "starts_at" && v != "title" {
			return reply{}, badRequest("sort must be starts_at or title")
		}
		sortBy = v
	}
	needle := strings.ToLower(qs.Get("q"))

	rows, err := q.Query("SELECT " + eventCols + " FROM events e WHERE e.listed = 1 ORDER BY e.rowid")
	if err != nil {
		return reply{}, err
	}
	var evs []*eventRec
	for rows.Next() {
		ev, err := scanEvent(rows)
		if err != nil {
			rows.Close()
			return reply{}, err
		}
		if needle != "" && !strings.Contains(strings.ToLower(ev.Title), needle) {
			continue
		}
		evs = append(evs, ev)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return reply{}, err
	}
	rows.Close()

	if sortBy == "title" {
		sort.SliceStable(evs, func(i, j int) bool {
			a, b := strings.ToLower(evs[i].Title), strings.ToLower(evs[j].Title)
			if a != b {
				return a < b
			}
			return evs[i].Title < evs[j].Title
		})
	} else {
		sort.SliceStable(evs, func(i, j int) bool { return evs[i].StartsAt < evs[j].StartsAt })
	}
	out := make([]EventOut, 0, len(evs))
	for _, ev := range evs {
		out = append(out, ev.out())
	}
	return jsonReply(http.StatusOK, out), nil
}

func createEvent(q querier, r *http.Request) (reply, error) {
	m, err := readObject(r)
	if err != nil {
		return reply{}, err
	}
	f, err := parseEventFields(m)
	if err != nil {
		return reply{}, err
	}
	if f.title == nil || f.startsAt == nil || f.seats == nil {
		return reply{}, badRequest("title, starts_at and seats are required")
	}
	desc := ""
	if f.description != nil {
		desc = *f.description
	}
	listed := true
	if f.listed != nil {
		listed = *f.listed
	}
	id := newEventID()
	hostKey := randToken(24)
	_, err = q.Exec(`INSERT INTO events (id, title, description, website, starts_at, seats, listed, host_hash)
		VALUES (?, ?, ?, ?, ?, ?, ?, ?)`,
		id, *f.title, desc, nullStr(f.website), *f.startsAt, *f.seats, boolInt(listed), hashKey(hostKey))
	if err != nil {
		return reply{}, err
	}
	ev, err := loadEvent(q, id)
	if err != nil {
		return reply{}, err
	}
	return jsonReply(http.StatusCreated, struct {
		EventOut
		HostKey string `json:"host_key"`
	}{ev.out(), hostKey}), nil
}

func getEvent(q querier, eid string) (reply, error) {
	ev, err := loadEvent(q, eid)
	if err != nil {
		return reply{}, err
	}
	return jsonReply(http.StatusOK, ev.out()), nil
}

func patchEvent(q querier, r *http.Request, eid string) (reply, error) {
	ev, err := loadEvent(q, eid)
	if err != nil {
		return reply{}, err
	}
	if err := requireHost(r, ev); err != nil {
		return reply{}, err
	}
	m, err := readObject(r)
	if err != nil {
		return reply{}, err
	}
	f, err := parseEventFields(m)
	if err != nil {
		return reply{}, err
	}
	taken := ev.Seats - ev.SeatsLeft
	if f.seats != nil && *f.seats < taken {
		return reply{}, conflict("fewer seats than confirmed guests")
	}
	title := ev.Title
	if f.title != nil {
		title = *f.title
	}
	desc := ev.Description
	if f.description != nil {
		desc = *f.description
	}
	website := ev.Website
	if f.websiteSet {
		website = f.website
	}
	startsAt := ev.StartsAt
	if f.startsAt != nil {
		startsAt = *f.startsAt
	}
	seats := ev.Seats
	if f.seats != nil {
		seats = *f.seats
	}
	listed := ev.Listed
	if f.listed != nil {
		listed = *f.listed
	}
	_, err = q.Exec(`UPDATE events SET title = ?, description = ?, website = ?, starts_at = ?, seats = ?, listed = ? WHERE id = ?`,
		title, desc, nullStr(website), startsAt, seats, boolInt(listed), eid)
	if err != nil {
		return reply{}, err
	}
	if err := promote(q, eid); err != nil {
		return reply{}, err
	}
	ev2, err := loadEvent(q, eid)
	if err != nil {
		return reply{}, err
	}
	return jsonReply(http.StatusOK, ev2.out()), nil
}

func deleteEvent(q querier, r *http.Request, eid string) (reply, error) {
	ev, err := loadEvent(q, eid)
	if err != nil {
		return reply{}, err
	}
	if err := requireHost(r, ev); err != nil {
		return reply{}, err
	}
	if _, err := q.Exec("DELETE FROM guests WHERE event_id = ?", eid); err != nil {
		return reply{}, err
	}
	if _, err := q.Exec("DELETE FROM events WHERE id = ?", eid); err != nil {
		return reply{}, err
	}
	return reply{code: http.StatusNoContent}, nil
}

// ---------- guests ----------

type guestRec struct {
	ID      int64
	Name    string
	Email   string
	Seats   int
	Note    string
	Status  string
	KeyHash string
}

type GuestOut struct {
	ID     int64  `json:"id"`
	Name   string `json:"name"`
	Email  string `json:"email"`
	Seats  int    `json:"seats"`
	Note   string `json:"note"`
	Status string `json:"status"`
}

func (g *guestRec) out() GuestOut {
	return GuestOut{ID: g.ID, Name: g.Name, Email: g.Email, Seats: g.Seats, Note: g.Note, Status: g.Status}
}

func scanGuest(sc scanner) (*guestRec, error) {
	var g guestRec
	if err := sc.Scan(&g.ID, &g.Name, &g.Email, &g.Seats, &g.Note, &g.Status, &g.KeyHash); err != nil {
		return nil, err
	}
	return &g, nil
}

func loadGuest(q querier, eid string, gid int64) (*guestRec, error) {
	g, err := scanGuest(q.QueryRow(
		"SELECT id, name, email, seats, note, status, key_hash FROM guests WHERE id = ? AND event_id = ?",
		gid, eid))
	if errors.Is(err, sql.ErrNoRows) {
		return nil, notFound("guest not found")
	}
	if err != nil {
		return nil, err
	}
	return g, nil
}

func loadGuestPath(q querier, eid, gidStr string) (*guestRec, error) {
	gid, err := strconv.ParseInt(gidStr, 10, 64)
	if err != nil {
		return nil, notFound("guest not found")
	}
	return loadGuest(q, eid, gid)
}

func listGuestRecs(q querier, eid string) ([]*guestRec, error) {
	rows, err := q.Query("SELECT id, name, email, seats, note, status, key_hash FROM guests WHERE event_id = ? ORDER BY id", eid)
	if err != nil {
		return nil, err
	}
	var gs []*guestRec
	for rows.Next() {
		g, err := scanGuest(rows)
		if err != nil {
			rows.Close()
			return nil, err
		}
		gs = append(gs, g)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return nil, err
	}
	rows.Close()
	return gs, nil
}

func confirmedSeats(q querier, eid string) (int, error) {
	var taken int
	err := q.QueryRow("SELECT COALESCE(SUM(seats), 0) FROM guests WHERE event_id = ? AND status = 'confirmed'", eid).Scan(&taken)
	return taken, err
}

// promote confirms waiting guests in sign-up order whenever they fit into the free seats.
func promote(q querier, eid string) error {
	var seats int
	if err := q.QueryRow("SELECT seats FROM events WHERE id = ?", eid).Scan(&seats); err != nil {
		return err
	}
	taken, err := confirmedSeats(q, eid)
	if err != nil {
		return err
	}
	left := seats - taken
	rows, err := q.Query("SELECT id, seats FROM guests WHERE event_id = ? AND status = 'waiting' ORDER BY id", eid)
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
			if _, err := q.Exec("UPDATE guests SET status = 'confirmed' WHERE id = ?", c.id); err != nil {
				return err
			}
			left -= c.seats
		}
	}
	return nil
}

type guestPatch struct {
	name  *string
	seats *int
	note  *string
}

func parseGuestPatch(m map[string]json.RawMessage) (guestPatch, error) {
	var f guestPatch
	if s, ok, err := getStr(m, "name"); err != nil {
		return f, err
	} else if ok {
		if n := runeLen(s); n < 1 || n > 60 {
			return f, badRequest("name must be 1-60 characters")
		}
		f.name = &s
	}
	if v, ok, err := getInt(m, "seats"); err != nil {
		return f, err
	} else if ok {
		if v < 1 || v > 5 {
			return f, badRequest("seats must be 1-5")
		}
		f.seats = &v
	}
	if s, ok, err := getStr(m, "note"); err != nil {
		return f, err
	} else if ok {
		if runeLen(s) > 300 {
			return f, badRequest("note must be at most 300 characters")
		}
		f.note = &s
	}
	return f, nil
}

func addGuest(q querier, r *http.Request, eid string) (reply, error) {
	ev, err := loadEvent(q, eid)
	if err != nil {
		return reply{}, err
	}
	m, err := readObject(r)
	if err != nil {
		return reply{}, err
	}
	f, err := parseGuestPatch(m)
	if err != nil {
		return reply{}, err
	}
	if f.name == nil {
		return reply{}, badRequest("name is required")
	}
	email, ok, err := getStr(m, "email")
	if err != nil {
		return reply{}, err
	}
	if !ok {
		return reply{}, badRequest("email is required")
	}
	if !validEmail(email) {
		return reply{}, badRequest("email is not valid")
	}
	seats := 1
	if f.seats != nil {
		seats = *f.seats
	}
	note := ""
	if f.note != nil {
		note = *f.note
	}
	lc := strings.ToLower(email)
	var dup int
	if err := q.QueryRow("SELECT COUNT(*) FROM guests WHERE event_id = ? AND email_lc = ?", eid, lc).Scan(&dup); err != nil {
		return reply{}, err
	}
	if dup > 0 {
		return reply{}, conflict("this e-mail address has already signed up")
	}
	status := "waiting"
	if seats <= ev.SeatsLeft {
		status = "confirmed"
	}
	key := randToken(24)
	res, err := q.Exec(`INSERT INTO guests (event_id, name, email, email_lc, seats, note, status, key_hash)
		VALUES (?, ?, ?, ?, ?, ?, ?, ?)`,
		eid, *f.name, email, lc, seats, note, status, hashKey(key))
	if err != nil {
		return reply{}, err
	}
	gid, err := res.LastInsertId()
	if err != nil {
		return reply{}, err
	}
	g, err := loadGuest(q, eid, gid)
	if err != nil {
		return reply{}, err
	}
	return jsonReply(http.StatusCreated, struct {
		GuestOut
		GuestKey string `json:"guest_key"`
	}{g.out(), key}), nil
}

func listGuests(q querier, r *http.Request, eid string) (reply, error) {
	ev, err := loadEvent(q, eid)
	if err != nil {
		return reply{}, err
	}
	if err := requireHost(r, ev); err != nil {
		return reply{}, err
	}
	gs, err := listGuestRecs(q, eid)
	if err != nil {
		return reply{}, err
	}
	out := make([]GuestOut, 0, len(gs))
	for _, g := range gs {
		out = append(out, g.out())
	}
	return jsonReply(http.StatusOK, out), nil
}

func guestsCSV(q querier, r *http.Request, eid string) (reply, error) {
	ev, err := loadEvent(q, eid)
	if err != nil {
		return reply{}, err
	}
	if err := requireHost(r, ev); err != nil {
		return reply{}, err
	}
	gs, err := listGuestRecs(q, eid)
	if err != nil {
		return reply{}, err
	}
	var buf bytes.Buffer
	cw := csv.NewWriter(&buf)
	if err := cw.Write([]string{"name", "email", "seats", "note", "status"}); err != nil {
		return reply{}, err
	}
	for _, g := range gs {
		if err := cw.Write([]string{g.Name, g.Email, strconv.Itoa(g.Seats), g.Note, g.Status}); err != nil {
			return reply{}, err
		}
	}
	cw.Flush()
	if err := cw.Error(); err != nil {
		return reply{}, err
	}
	return reply{code: http.StatusOK, ctype: "text/csv; charset=utf-8", raw: buf.Bytes()}, nil
}

func getGuest(q querier, r *http.Request, eid, gidStr string) (reply, error) {
	ev, err := loadEvent(q, eid)
	if err != nil {
		return reply{}, err
	}
	g, err := loadGuestPath(q, eid, gidStr)
	if err != nil {
		return reply{}, err
	}
	if err := requireGuest(r, ev, g); err != nil {
		return reply{}, err
	}
	return jsonReply(http.StatusOK, g.out()), nil
}

func patchGuest(q querier, r *http.Request, eid, gidStr string) (reply, error) {
	ev, err := loadEvent(q, eid)
	if err != nil {
		return reply{}, err
	}
	g, err := loadGuestPath(q, eid, gidStr)
	if err != nil {
		return reply{}, err
	}
	if err := requireGuest(r, ev, g); err != nil {
		return reply{}, err
	}
	m, err := readObject(r)
	if err != nil {
		return reply{}, err
	}
	f, err := parseGuestPatch(m)
	if err != nil {
		return reply{}, err
	}
	if f.seats != nil && g.Status == "confirmed" && *f.seats > g.Seats {
		extra := *f.seats - g.Seats
		if extra > ev.SeatsLeft {
			return reply{}, conflict("not enough free seats")
		}
	}
	name := g.Name
	if f.name != nil {
		name = *f.name
	}
	seats := g.Seats
	if f.seats != nil {
		seats = *f.seats
	}
	note := g.Note
	if f.note != nil {
		note = *f.note
	}
	if _, err := q.Exec("UPDATE guests SET name = ?, seats = ?, note = ? WHERE id = ?", name, seats, note, g.ID); err != nil {
		return reply{}, err
	}
	if err := promote(q, eid); err != nil {
		return reply{}, err
	}
	g2, err := loadGuest(q, eid, g.ID)
	if err != nil {
		return reply{}, err
	}
	return jsonReply(http.StatusOK, g2.out()), nil
}

func deleteGuest(q querier, r *http.Request, eid, gidStr string) (reply, error) {
	ev, err := loadEvent(q, eid)
	if err != nil {
		return reply{}, err
	}
	g, err := loadGuestPath(q, eid, gidStr)
	if err != nil {
		return reply{}, err
	}
	if err := requireGuest(r, ev, g); err != nil {
		return reply{}, err
	}
	if _, err := q.Exec("DELETE FROM guests WHERE id = ?", g.ID); err != nil {
		return reply{}, err
	}
	if err := promote(q, eid); err != nil {
		return reply{}, err
	}
	return reply{code: http.StatusNoContent}, nil
}

// ---------- public page ----------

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
{{if .Website}}<p>Website: <a href="{{.Website}}" rel="noopener noreferrer">{{.Website}}</a></p>{{end}}
<p>Starts: {{.StartsAt}}</p>
<p>Seats left: {{.SeatsLeft}}</p>
<h2>Guests</h2>
{{if .Names}}<ul>{{range .Names}}<li>{{.}}</li>{{end}}</ul>{{else}}<p>No confirmed guests yet.</p>{{end}}
</body>
</html>
`))

type pageData struct {
	Title       string
	Description string
	Website     string
	StartsAt    string
	SeatsLeft   int
	Names       []string
}

func page(q querier, eid string) (reply, error) {
	ev, err := loadEvent(q, eid)
	if err != nil {
		return reply{}, err
	}
	rows, err := q.Query("SELECT name FROM guests WHERE event_id = ? AND status = 'confirmed' ORDER BY id", eid)
	if err != nil {
		return reply{}, err
	}
	names := []string{}
	for rows.Next() {
		var n string
		if err := rows.Scan(&n); err != nil {
			rows.Close()
			return reply{}, err
		}
		names = append(names, n)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return reply{}, err
	}
	rows.Close()

	data := pageData{
		Title:       ev.Title,
		Description: ev.Description,
		StartsAt:    ev.StartsAt,
		SeatsLeft:   ev.SeatsLeft,
		Names:       names,
	}
	if ev.Website != nil {
		data.Website = *ev.Website
	}
	var buf bytes.Buffer
	if err := pageTmpl.Execute(&buf, data); err != nil {
		return reply{}, err
	}
	return reply{code: http.StatusOK, ctype: "text/html; charset=utf-8", raw: buf.Bytes()}, nil
}

// ---------- startup ----------

func initDB(db *sql.DB) error {
	stmts := []string{
		"PRAGMA journal_mode=WAL",
		"PRAGMA busy_timeout=5000",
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
			email_lc TEXT NOT NULL,
			seats INTEGER NOT NULL,
			note TEXT NOT NULL,
			status TEXT NOT NULL,
			key_hash TEXT NOT NULL
		)`,
		"CREATE INDEX IF NOT EXISTS guests_event ON guests(event_id)",
	}
	for _, s := range stmts {
		if _, err := db.Exec(s); err != nil {
			return fmt.Errorf("init db: %w", err)
		}
	}
	return nil
}

func main() {
	if len(os.Args) != 3 {
		fmt.Fprintln(os.Stderr, "usage: service PORT DATADIR")
		os.Exit(2)
	}
	port, dir := os.Args[1], os.Args[2]
	if err := os.MkdirAll(dir, 0o755); err != nil {
		log.Fatal(err)
	}
	db, err := sql.Open("sqlite", filepath.Join(dir, "signup.db"))
	if err != nil {
		log.Fatal(err)
	}
	db.SetMaxOpenConns(1)
	db.SetMaxIdleConns(1)
	db.SetConnMaxLifetime(0)
	if err := initDB(db); err != nil {
		log.Fatal(err)
	}
	ln, err := net.Listen("tcp", "127.0.0.1:"+port)
	if err != nil {
		log.Fatal(err)
	}
	srv := &http.Server{Handler: &server{db: db}}
	log.Fatal(srv.Serve(ln))
}
```