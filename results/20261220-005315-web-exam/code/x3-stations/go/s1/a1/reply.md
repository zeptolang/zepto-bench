```go
package main

import (
	"crypto/rand"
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
	"unicode/utf8"

	_ "modernc.org/sqlite"
)

const (
	maxBodyBytes = 1 << 20
	maxTimeVal   = 4102444800
	maxValueAbs  = 1000000
)

type app struct {
	db       *sql.DB
	adminKey string
}

func main() {
	if len(os.Args) != 3 {
		fmt.Fprintln(os.Stderr, "usage: service PORT DATADIR")
		os.Exit(2)
	}
	port := os.Args[1]
	dataDir, err := filepath.Abs(os.Args[2])
	if err != nil {
		log.Fatal(err)
	}
	if err := os.MkdirAll(dataDir, 0o755); err != nil {
		log.Fatal(err)
	}
	dsn := filepath.Join(dataDir, "weather.db") +
		"?_pragma=busy_timeout(10000)&_pragma=journal_mode(WAL)&_pragma=foreign_keys(1)"
	db, err := sql.Open("sqlite", dsn)
	if err != nil {
		log.Fatal(err)
	}
	db.SetMaxOpenConns(1)
	db.SetMaxIdleConns(1)
	if err := initSchema(db); err != nil {
		log.Fatal(err)
	}
	a := &app{db: db, adminKey: os.Getenv("ADMIN_KEY")}
	ln, err := net.Listen("tcp", "127.0.0.1:"+port)
	if err != nil {
		log.Fatal(err)
	}
	srv := &http.Server{Handler: a}
	log.Fatal(srv.Serve(ln))
}

func initSchema(db *sql.DB) error {
	stmts := []string{
		`CREATE TABLE IF NOT EXISTS stations (
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			name TEXT NOT NULL UNIQUE,
			unit TEXT NOT NULL,
			key TEXT NOT NULL UNIQUE,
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
	for _, s := range stmts {
		if _, err := db.Exec(s); err != nil {
			return err
		}
	}
	return nil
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

func methodNotAllowed(w http.ResponseWriter) {
	writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
}

func notFound(w http.ResponseWriter) {
	writeErr(w, http.StatusNotFound, "not found")
}

func dbFail(w http.ResponseWriter, err error) {
	log.Printf("database error: %v", err)
	writeErr(w, http.StatusInternalServerError, "internal error")
}

func readBody(w http.ResponseWriter, r *http.Request) ([]byte, bool) {
	data, err := io.ReadAll(http.MaxBytesReader(w, r.Body, maxBodyBytes))
	if err != nil {
		var mbe *http.MaxBytesError
		if errors.As(err, &mbe) {
			writeErr(w, http.StatusRequestEntityTooLarge, "request body too large")
		} else {
			writeErr(w, http.StatusBadRequest, "cannot read request body")
		}
		return nil, false
	}
	return data, true
}

func newKey() string {
	b := make([]byte, 32)
	if _, err := rand.Read(b); err != nil {
		panic(err)
	}
	return hex.EncodeToString(b)
}

// parseID returns -1 for anything that cannot be a station id.
func parseID(s string) int64 {
	v, err := strconv.ParseInt(s, 10, 64)
	if err != nil || v <= 0 {
		return -1
	}
	return v
}

// intParam returns value, whether it was present, and whether it is valid.
func intParam(q url.Values, name string, lo, hi int64) (int64, bool, bool) {
	vs, present := q[name]
	if !present {
		return 0, false, true
	}
	v, err := strconv.ParseInt(vs[0], 10, 64)
	if err != nil || v < lo || v > hi {
		return 0, true, false
	}
	return v, true, true
}

func validTime(f float64) (int64, bool) {
	if f < 0 || f > maxTimeVal || f != math.Trunc(f) {
		return 0, false
	}
	return int64(f), true
}

func validValue(f float64) bool {
	return f >= -maxValueAbs && f <= maxValueAbs
}

func round3(x float64) float64 {
	r := math.Round(x*1000) / 1000
	if r == 0 {
		return 0
	}
	return r
}

// check authenticates the caller and authorizes the endpoint.
// stationOK: the endpoint is marked (station) and station keys may use it for their own station.
// hasID: the endpoint refers to a station id in the path.
// It writes the error response and returns false on failure.
func (a *app) check(w http.ResponseWriter, r *http.Request, hasID bool, id int64, stationOK bool) bool {
	key := r.Header.Get("X-Key")
	if key == "" {
		writeErr(w, http.StatusUnauthorized, "missing or unknown key")
		return false
	}
	if a.adminKey != "" && subtle.ConstantTimeCompare([]byte(key), []byte(a.adminKey)) == 1 {
		// operator: falls through to existence check
	} else {
		var sid int64
		err := a.db.QueryRow("SELECT id FROM stations WHERE key = ?", key).Scan(&sid)
		if errors.Is(err, sql.ErrNoRows) {
			writeErr(w, http.StatusUnauthorized, "missing or unknown key")
			return false
		}
		if err != nil {
			dbFail(w, err)
			return false
		}
		if !stationOK || !hasID || sid != id {
			writeErr(w, http.StatusForbidden, "key not allowed for this endpoint")
			return false
		}
		return true
	}
	if hasID {
		var x int
		err := a.db.QueryRow("SELECT 1 FROM stations WHERE id = ?", id).Scan(&x)
		if errors.Is(err, sql.ErrNoRows) {
			writeErr(w, http.StatusNotFound, "station not found")
			return false
		}
		if err != nil {
			dbFail(w, err)
			return false
		}
	}
	return true
}

// ---------- routing ----------

func (a *app) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	defer func() {
		if rec := recover(); rec != nil {
			log.Printf("panic: %v", rec)
			writeErr(w, http.StatusInternalServerError, "internal error")
		}
	}()
	p := strings.Trim(r.URL.Path, "/")
	var parts []string
	if p != "" {
		parts = strings.Split(p, "/")
	}
	n := len(parts)
	switch {
	case n == 1 && parts[0] == "health":
		if r.Method != http.MethodGet {
			methodNotAllowed(w)
			return
		}
		writeJSON(w, http.StatusOK, map[string]string{"status": "ok"})

	case n == 1 && parts[0] == "stations":
		switch r.Method {
		case http.MethodPost:
			a.createStation(w, r)
		case http.MethodGet:
			a.listStations(w, r)
		default:
			methodNotAllowed(w)
		}

	case n == 2 && parts[0] == "stations":
		id := parseID(parts[1])
		if r.Method != http.MethodDelete {
			methodNotAllowed(w)
			return
		}
		a.deleteStation(w, r, id)

	case n == 3 && parts[0] == "stations":
		id := parseID(parts[1])
		switch parts[2] {
		case "key":
			if r.Method != http.MethodPost {
				methodNotAllowed(w)
				return
			}
			a.rotateKey(w, r, id)
		case "measurements":
			switch r.Method {
			case http.MethodPost:
				a.postMeasurements(w, r, id)
			case http.MethodGet:
				a.getMeasurements(w, r, id)
			default:
				methodNotAllowed(w)
			}
		case "summary":
			if r.Method != http.MethodGet {
				methodNotAllowed(w)
				return
			}
			a.summary(w, r, id)
		case "limits":
			if r.Method != http.MethodPut {
				methodNotAllowed(w)
				return
			}
			a.putLimits(w, r, id)
		case "alarms":
			if r.Method != http.MethodGet {
				methodNotAllowed(w)
				return
			}
			a.alarms(w, r, id)
		default:
			notFound(w)
		}

	default:
		notFound(w)
	}
}

// ---------- stations ----------

func (a *app) createStation(w http.ResponseWriter, r *http.Request) {
	if !a.check(w, r, false, 0, false) {
		return
	}
	data, ok := readBody(w, r)
	if !ok {
		return
	}
	var in struct {
		Name *string `json:"name"`
		Unit *string `json:"unit"`
	}
	if err := json.Unmarshal(data, &in); err != nil {
		writeErr(w, http.StatusBadRequest, "invalid JSON")
		return
	}
	if in.Name == nil || in.Unit == nil {
		writeErr(w, http.StatusBadRequest, "name and unit are required")
		return
	}
	nl := utf8.RuneCountInString(*in.Name)
	if nl < 1 || nl > 60 {
		writeErr(w, http.StatusBadRequest, "name must be 1-60 characters")
		return
	}
	ul := utf8.RuneCountInString(*in.Unit)
	if ul < 1 || ul > 10 {
		writeErr(w, http.StatusBadRequest, "unit must be 1-10 characters")
		return
	}
	key := newKey()
	res, err := a.db.Exec("INSERT INTO stations(name, unit, key) VALUES(?, ?, ?)", *in.Name, *in.Unit, key)
	if err != nil {
		if strings.Contains(err.Error(), "UNIQUE constraint failed") {
			writeErr(w, http.StatusConflict, "station name already exists")
			return
		}
		dbFail(w, err)
		return
	}
	id, err := res.LastInsertId()
	if err != nil {
		dbFail(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, map[string]any{
		"id":   id,
		"name": *in.Name,
		"unit": *in.Unit,
		"key":  key,
	})
}

type stationItem struct {
	ID        int64    `json:"id"`
	Name      string   `json:"name"`
	Unit      string   `json:"unit"`
	LastTime  *int64   `json:"last_time"`
	LastValue *float64 `json:"last_value"`
}

func (a *app) listStations(w http.ResponseWriter, r *http.Request) {
	if !a.check(w, r, false, 0, false) {
		return
	}
	q := r.URL.Query()
	sortVal := "name"
	if vs, ok := q["sort"]; ok {
		sortVal = vs[0]
	}
	var order string
	switch sortVal {
	case "name":
		order = "ASC"
	case "-name":
		order = "DESC"
	default:
		writeErr(w, http.StatusBadRequest, "sort must be name or -name")
		return
	}
	search := strings.ToLower(q.Get("q"))
	rows, err := a.db.Query(`SELECT s.id, s.name, s.unit,
		(SELECT m.time FROM measurements m WHERE m.station_id = s.id ORDER BY m.time DESC LIMIT 1),
		(SELECT m.value FROM measurements m WHERE m.station_id = s.id ORDER BY m.time DESC LIMIT 1)
		FROM stations s ORDER BY s.name `+order)
	if err != nil {
		dbFail(w, err)
		return
	}
	list := []stationItem{}
	for rows.Next() {
		var it stationItem
		var lt sql.NullInt64
		var lv sql.NullFloat64
		if err := rows.Scan(&it.ID, &it.Name, &it.Unit, &lt, &lv); err != nil {
			rows.Close()
			dbFail(w, err)
			return
		}
		if search != "" && !strings.Contains(strings.ToLower(it.Name), search) {
			continue
		}
		if lt.Valid {
			t := lt.Int64
			it.LastTime = &t
		}
		if lv.Valid {
			v := lv.Float64
			it.LastValue = &v
		}
		list = append(list, it)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		dbFail(w, err)
		return
	}
	rows.Close()
	writeJSON(w, http.StatusOK, list)
}

func (a *app) rotateKey(w http.ResponseWriter, r *http.Request, id int64) {
	if !a.check(w, r, true, id, false) {
		return
	}
	key := newKey()
	res, err := a.db.Exec("UPDATE stations SET key = ? WHERE id = ?", key, id)
	if err != nil {
		dbFail(w, err)
		return
	}
	if n, _ := res.RowsAffected(); n == 0 {
		writeErr(w, http.StatusNotFound, "station not found")
		return
	}
	writeJSON(w, http.StatusOK, map[string]string{"key": key})
}

func (a *app) deleteStation(w http.ResponseWriter, r *http.Request, id int64) {
	if !a.check(w, r, true, id, false) {
		return
	}
	tx, err := a.db.Begin()
	if err != nil {
		dbFail(w, err)
		return
	}
	if _, err := tx.Exec("DELETE FROM measurements WHERE station_id = ?", id); err != nil {
		tx.Rollback()
		dbFail(w, err)
		return
	}
	if _, err := tx.Exec("DELETE FROM stations WHERE id = ?", id); err != nil {
		tx.Rollback()
		dbFail(w, err)
		return
	}
	if err := tx.Commit(); err != nil {
		dbFail(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

// ---------- measurements ----------

type measurementIn struct {
	Time  *float64 `json:"time"`
	Value *float64 `json:"value"`
}

type measurementOut struct {
	Time  int64   `json:"time"`
	Value float64 `json:"value"`
}

func (a *app) postMeasurements(w http.ResponseWriter, r *http.Request, id int64) {
	if !a.check(w, r, true, id, true) {
		return
	}
	data, ok := readBody(w, r)
	if !ok {
		return
	}
	var in struct {
		Measurements []measurementIn `json:"measurements"`
	}
	if err := json.Unmarshal(data, &in); err != nil {
		writeErr(w, http.StatusBadRequest, "invalid JSON")
		return
	}
	n := len(in.Measurements)
	if n == 0 || n > 1000 {
		writeErr(w, http.StatusBadRequest, "measurements must contain 1-1000 items")
		return
	}
	times := make([]int64, n)
	vals := make([]float64, n)
	for i, m := range in.Measurements {
		if m.Time == nil || m.Value == nil {
			writeErr(w, http.StatusBadRequest, "each measurement needs time and value")
			return
		}
		t, ok := validTime(*m.Time)
		if !ok {
			writeErr(w, http.StatusBadRequest, "time must be an integer 0-4102444800")
			return
		}
		if !validValue(*m.Value) {
			writeErr(w, http.StatusBadRequest, "value must be between -1000000 and 1000000")
			return
		}
		times[i] = t
		vals[i] = *m.Value
	}
	tx, err := a.db.Begin()
	if err != nil {
		dbFail(w, err)
		return
	}
	for i := range times {
		if _, err := tx.Exec("INSERT OR REPLACE INTO measurements(station_id, time, value) VALUES(?, ?, ?)",
			id, times[i], vals[i]); err != nil {
			tx.Rollback()
			dbFail(w, err)
			return
		}
	}
	if err := tx.Commit(); err != nil {
		dbFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]int{"received": n})
}

func (a *app) getMeasurements(w http.ResponseWriter, r *http.Request, id int64) {
	if !a.check(w, r, true, id, true) {
		return
	}
	q := r.URL.Query()
	from, hasFrom, okF := intParam(q, "from", 0, maxTimeVal)
	to, hasTo, okT := intParam(q, "to", 0, maxTimeVal)
	limit, hasLimit, okL := intParam(q, "limit", 1, 1000)
	if !okF || !okT || !okL {
		writeErr(w, http.StatusBadRequest, "invalid query parameters")
		return
	}
	if !hasLimit {
		limit = 100
	}
	sqlq := "SELECT time, value FROM measurements WHERE station_id = ?"
	args := []any{id}
	if hasFrom {
		sqlq += " AND time >= ?"
		args = append(args, from)
	}
	if hasTo {
		sqlq += " AND time < ?"
		args = append(args, to)
	}
	sqlq += " ORDER BY time ASC LIMIT ?"
	args = append(args, limit)
	rows, err := a.db.Query(sqlq, args...)
	if err != nil {
		dbFail(w, err)
		return
	}
	out := []measurementOut{}
	for rows.Next() {
		var m measurementOut
		if err := rows.Scan(&m.Time, &m.Value); err != nil {
			rows.Close()
			dbFail(w, err)
			return
		}
		out = append(out, m)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		dbFail(w, err)
		return
	}
	rows.Close()
	writeJSON(w, http.StatusOK, out)
}

type summaryItem struct {
	Start  int64   `json:"start"`
	Count  int     `json:"count"`
	Min    float64 `json:"min"`
	Max    float64 `json:"max"`
	Mean   float64 `json:"mean"`
	Median float64 `json:"median"`
}

func (a *app) summary(w http.ResponseWriter, r *http.Request, id int64) {
	if !a.check(w, r, true, id, true) {
		return
	}
	q := r.URL.Query()
	from, hasFrom, okF := intParam(q, "from", 0, maxTimeVal)
	to, hasTo, okT := intParam(q, "to", 0, maxTimeVal)
	step, hasStep, okS := intParam(q, "step", 60, 86400)
	if !hasFrom || !hasTo || !hasStep || !okF || !okT || !okS {
		writeErr(w, http.StatusBadRequest, "from, to and step are required and must be valid")
		return
	}
	if from >= to {
		writeErr(w, http.StatusBadRequest, "from must be before to")
		return
	}
	pieces := (to - from + step - 1) / step
	if pieces > 1000 {
		writeErr(w, http.StatusBadRequest, "too many pieces, at most 1000")
		return
	}
	rows, err := a.db.Query(
		"SELECT time, value FROM measurements WHERE station_id = ? AND time >= ? AND time < ? ORDER BY time ASC",
		id, from, to)
	if err != nil {
		dbFail(w, err)
		return
	}
	groups := map[int64][]float64{}
	for rows.Next() {
		var t int64
		var v float64
		if err := rows.Scan(&t, &v); err != nil {
			rows.Close()
			dbFail(w, err)
			return
		}
		k := (t - from) / step
		groups[k] = append(groups[k], v)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		dbFail(w, err)
		return
	}
	rows.Close()

	keys := make([]int64, 0, len(groups))
	for k := range groups {
		keys = append(keys, k)
	}
	sort.Slice(keys, func(i, j int) bool { return keys[i] < keys[j] })

	out := make([]summaryItem, 0, len(keys))
	for _, k := range keys {
		vals := groups[k]
		sort.Float64s(vals)
		n := len(vals)
		sum := 0.0
		for _, v := range vals {
			sum += v
		}
		mean := sum / float64(n)
		var med float64
		if n%2 == 1 {
			med = vals[n/2]
		} else {
			med = (vals[n/2-1] + vals[n/2]) / 2
		}
		out = append(out, summaryItem{
			Start:  from + k*step,
			Count:  n,
			Min:    vals[0],
			Max:    vals[n-1],
			Mean:   round3(mean),
			Median: round3(med),
		})
	}
	writeJSON(w, http.StatusOK, out)
}

// ---------- alarms ----------

type limitsIn struct {
	High *float64 `json:"high"`
	Low  *float64 `json:"low"`
}

type limitsOut struct {
	High float64 `json:"high"`
	Low  float64 `json:"low"`
}

func (a *app) putLimits(w http.ResponseWriter, r *http.Request, id int64) {
	if !a.check(w, r, true, id, false) {
		return
	}
	data, ok := readBody(w, r)
	if !ok {
		return
	}
	var in limitsIn
	if err := json.Unmarshal(data, &in); err != nil {
		writeErr(w, http.StatusBadRequest, "invalid JSON")
		return
	}
	if in.High == nil || in.Low == nil {
		writeErr(w, http.StatusBadRequest, "high and low are required")
		return
	}
	if !validValue(*in.High) || !validValue(*in.Low) {
		writeErr(w, http.StatusBadRequest, "values must be between -1000000 and 1000000")
		return
	}
	if *in.Low > *in.High {
		writeErr(w, http.StatusBadRequest, "low must not be greater than high")
		return
	}
	res, err := a.db.Exec("UPDATE stations SET high = ?, low = ? WHERE id = ?", *in.High, *in.Low, id)
	if err != nil {
		dbFail(w, err)
		return
	}
	if n, _ := res.RowsAffected(); n == 0 {
		writeErr(w, http.StatusNotFound, "station not found")
		return
	}
	writeJSON(w, http.StatusOK, limitsOut{High: *in.High, Low: *in.Low})
}

type alarmOut struct {
	Start int64    `json:"start"`
	End   *int64   `json:"end"`
	Peak  float64  `json:"peak"`
}

func (a *app) alarms(w http.ResponseWriter, r *http.Request, id int64) {
	if !a.check(w, r, true, id, true) {
		return
	}
	var hi, lo sql.NullFloat64
	err := a.db.QueryRow("SELECT high, low FROM stations WHERE id = ?", id).Scan(&hi, &lo)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, http.StatusNotFound, "station not found")
		return
	}
	if err != nil {
		dbFail(w, err)
		return
	}
	if !hi.Valid || !lo.Valid {
		writeJSON(w, http.StatusOK, []alarmOut{})
		return
	}
	high, low := hi.Float64, lo.Float64

	rows, err := a.db.Query("SELECT time, value FROM measurements WHERE station_id = ? ORDER BY time ASC", id)
	if err != nil {
		dbFail(w, err)
		return
	}
	alarms := []alarmOut{}
	open := -1
	for rows.Next() {
		var t int64
		var v float64
		if err := rows.Scan(&t, &v); err != nil {
			rows.Close()
			dbFail(w, err)
			return
		}
		if open >= 0 {
			if v < low {
				end := t
				alarms[open].End = &end
				open = -1
				continue
			}
			if v > alarms[open].Peak {
				alarms[open].Peak = v
			}
			continue
		}
		if v > high {
			alarms = append(alarms, alarmOut{Start: t, Peak: v})
			open = len(alarms) - 1
		}
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		dbFail(w, err)
		return
	}
	rows.Close()
	writeJSON(w, http.StatusOK, alarms)
}
```