```go
package main

import (
	"crypto/rand"
	"crypto/sha256"
	"crypto/subtle"
	"database/sql"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log"
	"math"
	"net"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"time"
	"unicode/utf8"

	_ "modernc.org/sqlite"
)

const (
	maxTime  = 4102444800
	maxBody  = 1 << 20
	minValue = -1000000
	maxValue = 1000000
)

type handler func(s *server, w http.ResponseWriter, r *http.Request, id int64)

type endpoint struct {
	method    string
	pattern   string
	hasID     bool
	stationOK bool // usable with a station key for that station
	h         handler
}

type server struct {
	db       *sql.DB
	adminKey string
	eps      []endpoint
}

type stationOut struct {
	ID        int64    `json:"id"`
	Name      string   `json:"name"`
	Unit      string   `json:"unit"`
	LastTime  *int64   `json:"last_time"`
	LastValue *float64 `json:"last_value"`
}

type createdOut struct {
	ID   int64  `json:"id"`
	Name string `json:"name"`
	Unit string `json:"unit"`
	Key  string `json:"key"`
}

type createStationIn struct {
	Name *string `json:"name"`
	Unit *string `json:"unit"`
}

type limitsIn struct {
	High *float64 `json:"high"`
	Low  *float64 `json:"low"`
}

type measIn struct {
	Time  *int64   `json:"time"`
	Value *float64 `json:"value"`
}

type measBatchIn struct {
	Measurements []measIn `json:"measurements"`
}

type measOut struct {
	Time  int64   `json:"time"`
	Value float64 `json:"value"`
}

type summaryOut struct {
	Start  int64   `json:"start"`
	Count  int     `json:"count"`
	Min    float64 `json:"min"`
	Max    float64 `json:"max"`
	Mean   float64 `json:"mean"`
	Median float64 `json:"median"`
}

type alarmOut struct {
	Start int64   `json:"start"`
	End   *int64  `json:"end"`
	Peak  float64 `json:"peak"`
}

func main() {
	if len(os.Args) != 3 {
		fmt.Fprintln(os.Stderr, "usage: service PORT DATADIR")
		os.Exit(2)
	}
	port, dataDir := os.Args[1], os.Args[2]
	if err := os.MkdirAll(dataDir, 0o755); err != nil {
		log.Fatal(err)
	}
	db, err := sql.Open("sqlite", filepath.Join(dataDir, "weather.db"))
	if err != nil {
		log.Fatal(err)
	}
	db.SetMaxOpenConns(1)
	db.SetMaxIdleConns(1)
	db.SetConnMaxLifetime(0)
	db.SetConnMaxIdleTime(0)
	if err := initDB(db); err != nil {
		log.Fatal(err)
	}
	s := newServer(db, os.Getenv("ADMIN_KEY"))
	ln, err := net.Listen("tcp", net.JoinHostPort("127.0.0.1", port))
	if err != nil {
		log.Fatal(err)
	}
	srv := &http.Server{Handler: s, ReadHeaderTimeout: 10 * time.Second}
	log.Fatal(srv.Serve(ln))
}

func initDB(db *sql.DB) error {
	stmts := []string{
		"PRAGMA journal_mode=WAL",
		"PRAGMA synchronous=NORMAL",
		"PRAGMA busy_timeout=5000",
		`CREATE TABLE IF NOT EXISTS stations (
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			name TEXT NOT NULL UNIQUE,
			unit TEXT NOT NULL,
			key_hash TEXT NOT NULL UNIQUE,
			high REAL,
			low REAL
		)`,
		`CREATE TABLE IF NOT EXISTS measurements (
			station_id INTEGER NOT NULL,
			time INTEGER NOT NULL,
			value REAL NOT NULL,
			PRIMARY KEY (station_id, time)
		) WITHOUT ROWID`,
	}
	for _, st := range stmts {
		if _, err := db.Exec(st); err != nil {
			return err
		}
	}
	return nil
}

func newServer(db *sql.DB, adminKey string) *server {
	s := &server{db: db, adminKey: adminKey}
	s.eps = []endpoint{
		{http.MethodGet, "/stations", false, false, (*server).listStations},
		{http.MethodPost, "/stations", false, false, (*server).createStation},
		{http.MethodDelete, "/stations/{id}", true, false, (*server).deleteStation},
		{http.MethodPost, "/stations/{id}/key", true, false, (*server).rotateKey},
		{http.MethodPut, "/stations/{id}/limits", true, false, (*server).setLimits},
		{http.MethodPost, "/stations/{id}/measurements", true, true, (*server).postMeasurements},
		{http.MethodGet, "/stations/{id}/measurements", true, true, (*server).getMeasurements},
		{http.MethodGet, "/stations/{id}/summary", true, true, (*server).summary},
		{http.MethodGet, "/stations/{id}/alarms", true, true, (*server).alarms},
	}
	return s
}

func (s *server) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	parts := splitPath(r.URL.Path)
	if len(parts) == 1 && parts[0] == "health" {
		if r.Method != http.MethodGet {
			writeError(w, http.StatusMethodNotAllowed, "method not allowed")
			return
		}
		writeJSON(w, http.StatusOK, map[string]string{"status": "ok"})
		return
	}

	keyVal := r.Header.Get("X-Key")
	if keyVal == "" {
		writeError(w, http.StatusUnauthorized, "missing key")
		return
	}
	admin := false
	keyStation := int64(-1)
	if s.adminKey != "" && subtle.ConstantTimeCompare([]byte(keyVal), []byte(s.adminKey)) == 1 {
		admin = true
	} else {
		err := s.db.QueryRow("SELECT id FROM stations WHERE key_hash = ?", hashKey(keyVal)).Scan(&keyStation)
		if errors.Is(err, sql.ErrNoRows) {
			writeError(w, http.StatusUnauthorized, "unknown key")
			return
		}
		if err != nil {
			serverError(w, err)
			return
		}
	}

	id, pattern := splitIDPattern(parts)
	var e *endpoint
	patternSeen := false
	for i := range s.eps {
		ep := &s.eps[i]
		if ep.pattern != pattern {
			continue
		}
		patternSeen = true
		if ep.method == r.Method {
			e = ep
			break
		}
	}

	if !admin {
		if e == nil || !e.stationOK || id != keyStation {
			writeError(w, http.StatusForbidden, "forbidden")
			return
		}
	} else if e != nil && e.hasID {
		ok, err := s.stationExists(id)
		if err != nil {
			serverError(w, err)
			return
		}
		if !ok {
			writeError(w, http.StatusNotFound, "station not found")
			return
		}
	}

	if e == nil {
		if patternSeen {
			writeError(w, http.StatusMethodNotAllowed, "method not allowed")
		} else {
			writeError(w, http.StatusNotFound, "not found")
		}
		return
	}
	e.h(s, w, r, id)
}

func splitPath(p string) []string {
	return strings.Split(strings.Trim(p, "/"), "/")
}

func splitIDPattern(parts []string) (int64, string) {
	switch len(parts) {
	case 1:
		if parts[0] == "stations" {
			return -1, "/stations"
		}
	case 2:
		if parts[0] == "stations" {
			return parseID(parts[1]), "/stations/{id}"
		}
	case 3:
		if parts[0] == "stations" {
			return parseID(parts[1]), "/stations/{id}/" + parts[2]
		}
	}
	return -1, "/" + strings.Join(parts, "/")
}

func parseID(s string) int64 {
	v, err := strconv.ParseInt(s, 10, 64)
	if err != nil || v <= 0 {
		return -1
	}
	return v
}

func (s *server) stationExists(id int64) (bool, error) {
	var one int
	err := s.db.QueryRow("SELECT 1 FROM stations WHERE id = ?", id).Scan(&one)
	if errors.Is(err, sql.ErrNoRows) {
		return false, nil
	}
	if err != nil {
		return false, err
	}
	return true, nil
}

// ---------- helpers ----------

func writeJSON(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(v)
}

func writeError(w http.ResponseWriter, status int, msg string) {
	writeJSON(w, status, map[string]string{"error": msg})
}

func serverError(w http.ResponseWriter, err error) {
	log.Printf("internal error: %v", err)
	writeError(w, http.StatusInternalServerError, "internal error")
}

func readJSON(w http.ResponseWriter, r *http.Request, v any) bool {
	body, err := io.ReadAll(http.MaxBytesReader(w, r.Body, maxBody))
	if err != nil {
		var mbe *http.MaxBytesError
		if errors.As(err, &mbe) {
			writeError(w, http.StatusRequestEntityTooLarge, "request body too large")
		} else {
			writeError(w, http.StatusBadRequest, "cannot read body")
		}
		return false
	}
	if err := json.Unmarshal(body, v); err != nil {
		writeError(w, http.StatusBadRequest, "invalid JSON: "+err.Error())
		return false
	}
	return true
}

// optInt parses an optional integer query parameter.
// Returns value, whether it was present, and whether it is valid.
func optInt(q url.Values, name string, lo, hi int64) (int64, bool, bool) {
	raw, ok := q[name]
	if !ok || len(raw) == 0 {
		return 0, false, true
	}
	n, err := strconv.ParseInt(raw[0], 10, 64)
	if err != nil || n < lo || n > hi {
		return 0, true, false
	}
	return n, true, true
}

func newKey() (string, error) {
	b := make([]byte, 32)
	if _, err := rand.Read(b); err != nil {
		return "", err
	}
	return hex.EncodeToString(b), nil
}

func hashKey(k string) string {
	h := sha256.Sum256([]byte(k))
	return hex.EncodeToString(h[:])
}

func lenBetween(s string, lo, hi int) bool {
	n := utf8.RuneCountInString(s)
	return n >= lo && n <= hi
}

func isUnique(err error) bool {
	return strings.Contains(err.Error(), "UNIQUE")
}

func round3(x float64) float64 {
	return math.Round(x*1000) / 1000
}

// ---------- stations ----------

func (s *server) listStations(w http.ResponseWriter, r *http.Request, _ int64) {
	q := r.URL.Query()
	sortBy := "name"
	if vals, ok := q["sort"]; ok {
		v := vals[0]
		if v != "name" && v != "-name" {
			writeError(w, http.StatusBadRequest, "invalid sort")
			return
		}
		sortBy = v
	}
	filter := ""
	hasFilter := false
	if vals, ok := q["q"]; ok {
		filter = strings.ToLower(vals[0])
		hasFilter = true
	}

	rows, err := s.db.Query(`SELECT s.id, s.name, s.unit,
		(SELECT time FROM measurements WHERE station_id = s.id ORDER BY time DESC LIMIT 1),
		(SELECT value FROM measurements WHERE station_id = s.id ORDER BY time DESC LIMIT 1)
		FROM stations s`)
	if err != nil {
		serverError(w, err)
		return
	}
	defer rows.Close()

	list := []stationOut{}
	for rows.Next() {
		var st stationOut
		var lt sql.NullInt64
		var lv sql.NullFloat64
		if err := rows.Scan(&st.ID, &st.Name, &st.Unit, &lt, &lv); err != nil {
			serverError(w, err)
			return
		}
		if lt.Valid {
			t := lt.Int64
			st.LastTime = &t
		}
		if lv.Valid {
			v := lv.Float64
			st.LastValue = &v
		}
		if hasFilter && !strings.Contains(strings.ToLower(st.Name), filter) {
			continue
		}
		list = append(list, st)
	}
	if err := rows.Err(); err != nil {
		serverError(w, err)
		return
	}
	sort.Slice(list, func(i, j int) bool {
		if sortBy == "-name" {
			return list[i].Name > list[j].Name
		}
		return list[i].Name < list[j].Name
	})
	writeJSON(w, http.StatusOK, list)
}

func (s *server) createStation(w http.ResponseWriter, r *http.Request, _ int64) {
	var in createStationIn
	if !readJSON(w, r, &in) {
		return
	}
	if in.Name == nil || in.Unit == nil {
		writeError(w, http.StatusBadRequest, "name and unit are required")
		return
	}
	if !lenBetween(*in.Name, 1, 60) {
		writeError(w, http.StatusBadRequest, "name must be 1-60 characters")
		return
	}
	if !lenBetween(*in.Unit, 1, 10) {
		writeError(w, http.StatusBadRequest, "unit must be 1-10 characters")
		return
	}
	key, err := newKey()
	if err != nil {
		serverError(w, err)
		return
	}
	res, err := s.db.Exec("INSERT INTO stations (name, unit, key_hash) VALUES (?, ?, ?)",
		*in.Name, *in.Unit, hashKey(key))
	if err != nil {
		if isUnique(err) {
			writeError(w, http.StatusConflict, "station name already exists")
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
	writeJSON(w, http.StatusCreated, createdOut{ID: id, Name: *in.Name, Unit: *in.Unit, Key: key})
}

func (s *server) rotateKey(w http.ResponseWriter, r *http.Request, id int64) {
	key, err := newKey()
	if err != nil {
		serverError(w, err)
		return
	}
	res, err := s.db.Exec("UPDATE stations SET key_hash = ? WHERE id = ?", hashKey(key), id)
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
		writeError(w, http.StatusNotFound, "station not found")
		return
	}
	writeJSON(w, http.StatusOK, map[string]string{"key": key})
}

func (s *server) deleteStation(w http.ResponseWriter, r *http.Request, id int64) {
	tx, err := s.db.Begin()
	if err != nil {
		serverError(w, err)
		return
	}
	defer tx.Rollback()
	if _, err := tx.Exec("DELETE FROM measurements WHERE station_id = ?", id); err != nil {
		serverError(w, err)
		return
	}
	res, err := tx.Exec("DELETE FROM stations WHERE id = ?", id)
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
		writeError(w, http.StatusNotFound, "station not found")
		return
	}
	if err := tx.Commit(); err != nil {
		serverError(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

// ---------- limits ----------

func (s *server) setLimits(w http.ResponseWriter, r *http.Request, id int64) {
	var in limitsIn
	if !readJSON(w, r, &in) {
		return
	}
	if in.High == nil || in.Low == nil {
		writeError(w, http.StatusBadRequest, "high and low are required")
		return
	}
	if *in.High < minValue || *in.High > maxValue || *in.Low < minValue || *in.Low > maxValue {
		writeError(w, http.StatusBadRequest, "limits out of range")
		return
	}
	if *in.Low > *in.High {
		writeError(w, http.StatusBadRequest, "low must not be greater than high")
		return
	}
	res, err := s.db.Exec("UPDATE stations SET high = ?, low = ? WHERE id = ?", *in.High, *in.Low, id)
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
		writeError(w, http.StatusNotFound, "station not found")
		return
	}
	writeJSON(w, http.StatusOK, map[string]float64{"high": *in.High, "low": *in.Low})
}

// ---------- measurements ----------

func (s *server) postMeasurements(w http.ResponseWriter, r *http.Request, id int64) {
	var in measBatchIn
	if !readJSON(w, r, &in) {
		return
	}
	n := len(in.Measurements)
	if n < 1 || n > 1000 {
		writeError(w, http.StatusBadRequest, "1-1000 measurements required")
		return
	}
	for _, m := range in.Measurements {
		if m.Time == nil || m.Value == nil {
			writeError(w, http.StatusBadRequest, "time and value are required")
			return
		}
		if *m.Time < 0 || *m.Time > maxTime {
			writeError(w, http.StatusBadRequest, "time out of range")
			return
		}
		if *m.Value < minValue || *m.Value > maxValue {
			writeError(w, http.StatusBadRequest, "value out of range")
			return
		}
	}
	tx, err := s.db.Begin()
	if err != nil {
		serverError(w, err)
		return
	}
	defer tx.Rollback()
	for _, m := range in.Measurements {
		if _, err := tx.Exec("INSERT OR REPLACE INTO measurements (station_id, time, value) VALUES (?, ?, ?)",
			id, *m.Time, *m.Value); err != nil {
			serverError(w, err)
			return
		}
	}
	if err := tx.Commit(); err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]int{"received": n})
}

func (s *server) getMeasurements(w http.ResponseWriter, r *http.Request, id int64) {
	q := r.URL.Query()
	from, hasFrom, okF := optInt(q, "from", 0, maxTime)
	to, hasTo, okT := optInt(q, "to", 0, maxTime)
	limit, hasLimit, okL := optInt(q, "limit", 1, 1000)
	if !okF || !okT || !okL {
		writeError(w, http.StatusBadRequest, "invalid query parameters")
		return
	}
	if !hasLimit {
		limit = 100
	}
	query := "SELECT time, value FROM measurements WHERE station_id = ?"
	args := []any{id}
	if hasFrom {
		query += " AND time >= ?"
		args = append(args, from)
	}
	if hasTo {
		query += " AND time < ?"
		args = append(args, to)
	}
	query += " ORDER BY time LIMIT ?"
	args = append(args, limit)

	rows, err := s.db.Query(query, args...)
	if err != nil {
		serverError(w, err)
		return
	}
	defer rows.Close()
	out := []measOut{}
	for rows.Next() {
		var m measOut
		if err := rows.Scan(&m.Time, &m.Value); err != nil {
			serverError(w, err)
			return
		}
		out = append(out, m)
	}
	if err := rows.Err(); err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, out)
}

func summarize(start int64, vals []float64) summaryOut {
	n := len(vals)
	sum := 0.0
	mn := vals[0]
	mx := vals[0]
	for _, v := range vals {
		sum += v
		mn = min(mn, v)
		mx = max(mx, v)
	}
	sorted := append([]float64(nil), vals...)
	sort.Float64s(sorted)
	var med float64
	if n%2 == 1 {
		med = sorted[n/2]
	} else {
		med = (sorted[n/2-1] + sorted[n/2]) / 2
	}
	return summaryOut{
		Start:  start,
		Count:  n,
		Min:    mn,
		Max:    mx,
		Mean:   round3(sum / float64(n)),
		Median: round3(med),
	}
}

func (s *server) summary(w http.ResponseWriter, r *http.Request, id int64) {
	q := r.URL.Query()
	from, hasFrom, okF := optInt(q, "from", 0, maxTime)
	to, hasTo, okT := optInt(q, "to", 0, maxTime)
	step, hasStep, okS := optInt(q, "step", 60, 86400)
	if !(hasFrom && okF && hasTo && okT && hasStep && okS) {
		writeError(w, http.StatusBadRequest, "from, to and step are required and must be valid")
		return
	}
	if from >= to {
		writeError(w, http.StatusBadRequest, "from must be before to")
		return
	}
	pieces := (to - from + step - 1) / step
	if pieces > 1000 {
		writeError(w, http.StatusBadRequest, "too many pieces")
		return
	}

	rows, err := s.db.Query(
		"SELECT time, value FROM measurements WHERE station_id = ? AND time >= ? AND time < ? ORDER BY time",
		id, from, to)
	if err != nil {
		serverError(w, err)
		return
	}
	defer rows.Close()

	out := []summaryOut{}
	curIdx := int64(-1)
	var vals []float64
	flush := func() {
		if len(vals) > 0 {
			out = append(out, summarize(from+curIdx*step, vals))
		}
		vals = nil
	}
	for rows.Next() {
		var t int64
		var v float64
		if err := rows.Scan(&t, &v); err != nil {
			serverError(w, err)
			return
		}
		idx := (t - from) / step
		if idx != curIdx {
			flush()
			curIdx = idx
		}
		vals = append(vals, v)
	}
	if err := rows.Err(); err != nil {
		serverError(w, err)
		return
	}
	flush()
	writeJSON(w, http.StatusOK, out)
}

func (s *server) alarms(w http.ResponseWriter, r *http.Request, id int64) {
	var high, low sql.NullFloat64
	err := s.db.QueryRow("SELECT high, low FROM stations WHERE id = ?", id).Scan(&high, &low)
	if errors.Is(err, sql.ErrNoRows) {
		writeError(w, http.StatusNotFound, "station not found")
		return
	}
	if err != nil {
		serverError(w, err)
		return
	}
	out := []alarmOut{}
	if !high.Valid || !low.Valid {
		writeJSON(w, http.StatusOK, out)
		return
	}

	rows, err := s.db.Query("SELECT time, value FROM measurements WHERE station_id = ? ORDER BY time", id)
	if err != nil {
		serverError(w, err)
		return
	}
	defer rows.Close()

	cur := -1 // index in out of the open alarm, -1 if none
	for rows.Next() {
		var t int64
		var v float64
		if err := rows.Scan(&t, &v); err != nil {
			serverError(w, err)
			return
		}
		if cur < 0 {
			if v > high.Float64 {
				out = append(out, alarmOut{Start: t, Peak: v})
				cur = len(out) - 1
			}
		} else {
			if v < low.Float64 {
				end := t
				out[cur].End = &end
				cur = -1
			} else if v > out[cur].Peak {
				out[cur].Peak = v
			}
		}
	}
	if err := rows.Err(); err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, out)
}
```