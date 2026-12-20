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
	"io"
	"log"
	"math"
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
	maxValue = 1000000.0
	maxBody  = 1 << 20
)

type apiError struct {
	status int
	msg    string
}

func (e *apiError) Error() string { return e.msg }

func fail(status int, msg string) error { return &apiError{status: status, msg: msg} }

type app struct {
	db       *sql.DB
	adminKey string
}

type handler func(w http.ResponseWriter, r *http.Request, id int64) error

type caller struct {
	admin     bool
	stationID int64
}

type stationOut struct {
	ID        int64    `json:"id"`
	Name      string   `json:"name"`
	Unit      string   `json:"unit"`
	LastTime  *int64   `json:"last_time"`
	LastValue *float64 `json:"last_value"`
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
	if len(os.Args) < 3 {
		fmt.Fprintln(os.Stderr, "usage: service PORT DATADIR")
		os.Exit(2)
	}
	port := os.Args[1]
	dataDir := os.Args[2]
	if err := os.MkdirAll(dataDir, 0o755); err != nil {
		log.Fatal(err)
	}
	db, err := openDB(dataDir)
	if err != nil {
		log.Fatal(err)
	}
	a := &app{db: db, adminKey: os.Getenv("ADMIN_KEY")}
	srv := &http.Server{
		Addr:              "127.0.0.1:" + port,
		Handler:           a,
		ReadHeaderTimeout: 10 * time.Second,
	}
	log.Fatal(srv.ListenAndServe())
}

func openDB(dir string) (*sql.DB, error) {
	dsn := "file:" + filepath.Join(dir, "weather.db") +
		"?_pragma=busy_timeout(5000)&_pragma=journal_mode(WAL)&_pragma=foreign_keys(1)"
	db, err := sql.Open("sqlite", dsn)
	if err != nil {
		return nil, err
	}
	db.SetMaxOpenConns(1)
	db.SetMaxIdleConns(1)
	if err := db.Ping(); err != nil {
		return nil, err
	}
	schema := []string{
		`CREATE TABLE IF NOT EXISTS stations (
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			name TEXT NOT NULL UNIQUE,
			unit TEXT NOT NULL,
			apikey TEXT NOT NULL UNIQUE,
			high REAL,
			low REAL
		)`,
		`CREATE TABLE IF NOT EXISTS measurements (
			station_id INTEGER NOT NULL,
			time INTEGER NOT NULL,
			value REAL NOT NULL,
			PRIMARY KEY (station_id, time)
		)`,
	}
	for _, s := range schema {
		if _, err := db.Exec(s); err != nil {
			return nil, err
		}
	}
	return db, nil
}

func (a *app) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	defer func() {
		if rec := recover(); rec != nil {
			log.Printf("panic: %v", rec)
			writeErr(w, 500, "internal error")
		}
	}()
	if err := a.route(w, r); err != nil {
		var ae *apiError
		if errors.As(err, &ae) {
			writeErr(w, ae.status, ae.msg)
		} else {
			log.Printf("error: %v", err)
			writeErr(w, 500, "internal error")
		}
	}
}

func (a *app) route(w http.ResponseWriter, r *http.Request) error {
	p := r.URL.Path
	if p == "/health" {
		if r.Method != http.MethodGet {
			return fail(405, "method not allowed")
		}
		writeJSON(w, 200, map[string]string{"status": "ok"})
		return nil
	}
	parts := strings.Split(strings.TrimPrefix(p, "/"), "/")
	if parts[0] != "stations" {
		return fail(404, "not found")
	}
	var allowed map[string]handler
	var id int64
	switch len(parts) {
	case 1:
		allowed = map[string]handler{
			http.MethodPost: a.createStation,
			http.MethodGet:  a.listStations,
		}
	case 2:
		id = parseID(parts[1])
		allowed = map[string]handler{
			http.MethodDelete: a.deleteStation,
		}
	case 3:
		id = parseID(parts[1])
		switch parts[2] {
		case "key":
			allowed = map[string]handler{http.MethodPost: a.rotateKey}
		case "measurements":
			allowed = map[string]handler{
				http.MethodPost: a.postMeasurements,
				http.MethodGet:  a.getMeasurements,
			}
		case "summary":
			allowed = map[string]handler{http.MethodGet: a.getSummary}
		case "limits":
			allowed = map[string]handler{http.MethodPut: a.putLimits}
		case "alarms":
			allowed = map[string]handler{http.MethodGet: a.getAlarms}
		default:
			return fail(404, "not found")
		}
	default:
		return fail(404, "not found")
	}
	h, ok := allowed[r.Method]
	if !ok {
		return fail(405, "method not allowed")
	}
	return h(w, r, id)
}

func parseID(s string) int64 {
	n, err := strconv.ParseInt(s, 10, 64)
	if err != nil || n <= 0 {
		return 0
	}
	return n
}

// ---------- responses ----------

func writeJSON(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(v)
}

func writeErr(w http.ResponseWriter, status int, msg string) {
	writeJSON(w, status, map[string]string{"error": msg})
}

// ---------- input helpers ----------

func readBody(w http.ResponseWriter, r *http.Request) (map[string]any, error) {
	data, err := io.ReadAll(http.MaxBytesReader(w, r.Body, maxBody))
	if err != nil {
		var mbe *http.MaxBytesError
		if errors.As(err, &mbe) {
			return nil, fail(413, "request body too large")
		}
		return nil, fail(400, "cannot read request body")
	}
	dec := json.NewDecoder(bytes.NewReader(data))
	dec.UseNumber()
	var m map[string]any
	if err := dec.Decode(&m); err != nil {
		return nil, fail(400, "invalid JSON")
	}
	if _, err := dec.Token(); err != io.EOF {
		return nil, fail(400, "invalid JSON")
	}
	if m == nil {
		return nil, fail(400, "request body must be a JSON object")
	}
	return m, nil
}

func parseInteger(s string) (int64, bool) {
	if n, err := strconv.ParseInt(s, 10, 64); err == nil {
		return n, true
	}
	f, err := strconv.ParseFloat(s, 64)
	if err != nil || math.IsNaN(f) || math.IsInf(f, 0) || f != math.Trunc(f) || math.Abs(f) > 1e15 {
		return 0, false
	}
	return int64(f), true
}

func intField(m map[string]any, name string, lo, hi int64) (int64, error) {
	v := m[name]
	if v == nil {
		return 0, fail(400, name+" is required")
	}
	n, ok := v.(json.Number)
	if !ok {
		return 0, fail(400, name+" must be an integer")
	}
	x, ok := parseInteger(string(n))
	if !ok || x < lo || x > hi {
		return 0, fail(400, name+" is out of range or not an integer")
	}
	return x, nil
}

func numField(m map[string]any, name string) (float64, error) {
	v := m[name]
	if v == nil {
		return 0, fail(400, name+" is required")
	}
	n, ok := v.(json.Number)
	if !ok {
		return 0, fail(400, name+" must be a number")
	}
	f, err := strconv.ParseFloat(string(n), 64)
	if err != nil || math.IsNaN(f) || math.IsInf(f, 0) || f < -maxValue || f > maxValue {
		return 0, fail(400, name+" is out of range")
	}
	return f, nil
}

func strField(m map[string]any, name string, minL, maxL int) (string, error) {
	v := m[name]
	if v == nil {
		return "", fail(400, name+" is required")
	}
	s, ok := v.(string)
	if !ok {
		return "", fail(400, name+" must be a string")
	}
	n := utf8.RuneCountInString(s)
	if n < minL || n > maxL {
		return "", fail(400, fmt.Sprintf("%s must be %d-%d characters", name, minL, maxL))
	}
	return s, nil
}

func queryInt(q url.Values, name string, lo, hi int64) (int64, bool, error) {
	vals, ok := q[name]
	if !ok || len(vals) == 0 {
		return 0, false, nil
	}
	x, ok := parseInteger(vals[0])
	if !ok || x < lo || x > hi {
		return 0, false, fail(400, name+" is invalid")
	}
	return x, true, nil
}

func round3(x float64) float64 {
	r := math.Round(x*1000) / 1000
	if r == 0 {
		return 0
	}
	return r
}

func newKey() string {
	b := make([]byte, 32)
	_, _ = rand.Read(b)
	return hex.EncodeToString(b)
}

// ---------- auth ----------

func (a *app) authenticate(r *http.Request) (caller, error) {
	key := r.Header.Get("X-Key")
	if key == "" {
		return caller{}, fail(401, "unauthorized")
	}
	if a.adminKey != "" && subtle.ConstantTimeCompare([]byte(key), []byte(a.adminKey)) == 1 {
		return caller{admin: true}, nil
	}
	var id int64
	err := a.db.QueryRow("SELECT id FROM stations WHERE apikey = ?", key).Scan(&id)
	if errors.Is(err, sql.ErrNoRows) {
		return caller{}, fail(401, "unauthorized")
	}
	if err != nil {
		return caller{}, err
	}
	return caller{stationID: id}, nil
}

func (a *app) authAdmin(r *http.Request) error {
	c, err := a.authenticate(r)
	if err != nil {
		return err
	}
	if !c.admin {
		return fail(403, "forbidden")
	}
	return nil
}

func (a *app) stationExists(id int64) (bool, error) {
	var x int
	err := a.db.QueryRow("SELECT 1 FROM stations WHERE id = ?", id).Scan(&x)
	if errors.Is(err, sql.ErrNoRows) {
		return false, nil
	}
	if err != nil {
		return false, err
	}
	return true, nil
}

// adminStation: operator only, station must exist.
func (a *app) adminStation(r *http.Request, id int64) error {
	if err := a.authAdmin(r); err != nil {
		return err
	}
	ok, err := a.stationExists(id)
	if err != nil {
		return err
	}
	if !ok {
		return fail(404, "station not found")
	}
	return nil
}

// authStation: the station's own key, or the operator (station must exist).
func (a *app) authStation(r *http.Request, id int64) error {
	c, err := a.authenticate(r)
	if err != nil {
		return err
	}
	if c.admin {
		ok, err := a.stationExists(id)
		if err != nil {
			return err
		}
		if !ok {
			return fail(404, "station not found")
		}
		return nil
	}
	if c.stationID != id {
		return fail(403, "forbidden")
	}
	return nil
}

// ---------- stations ----------

func (a *app) createStation(w http.ResponseWriter, r *http.Request, _ int64) error {
	if err := a.authAdmin(r); err != nil {
		return err
	}
	m, err := readBody(w, r)
	if err != nil {
		return err
	}
	name, err := strField(m, "name", 1, 60)
	if err != nil {
		return err
	}
	unit, err := strField(m, "unit", 1, 10)
	if err != nil {
		return err
	}
	key := newKey()
	res, err := a.db.Exec("INSERT INTO stations(name, unit, apikey) VALUES(?, ?, ?)", name, unit, key)
	if err != nil {
		if strings.Contains(err.Error(), "UNIQUE") {
			return fail(409, "station name already exists")
		}
		return err
	}
	id, err := res.LastInsertId()
	if err != nil {
		return err
	}
	writeJSON(w, 201, map[string]any{"id": id, "name": name, "unit": unit, "key": key})
	return nil
}

func (a *app) listStations(w http.ResponseWriter, r *http.Request, _ int64) error {
	if err := a.authAdmin(r); err != nil {
		return err
	}
	q := r.URL.Query()
	sortBy := "name"
	if v, ok := q["sort"]; ok && len(v) > 0 {
		sortBy = v[0]
	}
	if sortBy != "name" && sortBy != "-name" {
		return fail(400, "sort must be name or -name")
	}
	filter := ""
	if v, ok := q["q"]; ok && len(v) > 0 {
		filter = strings.ToLower(v[0])
	}
	rows, err := a.db.Query(`SELECT s.id, s.name, s.unit,
		(SELECT m.time FROM measurements m WHERE m.station_id = s.id ORDER BY m.time DESC LIMIT 1),
		(SELECT m.value FROM measurements m WHERE m.station_id = s.id ORDER BY m.time DESC LIMIT 1)
		FROM stations s`)
	if err != nil {
		return err
	}
	defer rows.Close()
	list := []stationOut{}
	for rows.Next() {
		var s stationOut
		var lt sql.NullInt64
		var lv sql.NullFloat64
		if err := rows.Scan(&s.ID, &s.Name, &s.Unit, &lt, &lv); err != nil {
			return err
		}
		if lt.Valid {
			x := lt.Int64
			s.LastTime = &x
		}
		if lv.Valid {
			x := lv.Float64
			s.LastValue = &x
		}
		if filter == "" || strings.Contains(strings.ToLower(s.Name), filter) {
			list = append(list, s)
		}
	}
	if err := rows.Err(); err != nil {
		return err
	}
	sort.SliceStable(list, func(i, j int) bool {
		if sortBy == "-name" {
			return list[i].Name > list[j].Name
		}
		return list[i].Name < list[j].Name
	})
	writeJSON(w, 200, list)
	return nil
}

func (a *app) rotateKey(w http.ResponseWriter, r *http.Request, id int64) error {
	if err := a.adminStation(r, id); err != nil {
		return err
	}
	key := newKey()
	if _, err := a.db.Exec("UPDATE stations SET apikey = ? WHERE id = ?", key, id); err != nil {
		return err
	}
	writeJSON(w, 200, map[string]string{"key": key})
	return nil
}

func (a *app) deleteStation(w http.ResponseWriter, r *http.Request, id int64) error {
	if err := a.adminStation(r, id); err != nil {
		return err
	}
	tx, err := a.db.Begin()
	if err != nil {
		return err
	}
	defer tx.Rollback()
	if _, err := tx.Exec("DELETE FROM measurements WHERE station_id = ?", id); err != nil {
		return err
	}
	if _, err := tx.Exec("DELETE FROM stations WHERE id = ?", id); err != nil {
		return err
	}
	if err := tx.Commit(); err != nil {
		return err
	}
	w.WriteHeader(http.StatusNoContent)
	return nil
}

func (a *app) putLimits(w http.ResponseWriter, r *http.Request, id int64) error {
	if err := a.adminStation(r, id); err != nil {
		return err
	}
	m, err := readBody(w, r)
	if err != nil {
		return err
	}
	high, err := numField(m, "high")
	if err != nil {
		return err
	}
	low, err := numField(m, "low")
	if err != nil {
		return err
	}
	if low > high {
		return fail(400, "low must not be greater than high")
	}
	if _, err := a.db.Exec("UPDATE stations SET high = ?, low = ? WHERE id = ?", high, low, id); err != nil {
		return err
	}
	writeJSON(w, 200, map[string]float64{"high": high, "low": low})
	return nil
}

// ---------- measurements ----------

func (a *app) postMeasurements(w http.ResponseWriter, r *http.Request, id int64) error {
	if err := a.authStation(r, id); err != nil {
		return err
	}
	m, err := readBody(w, r)
	if err != nil {
		return err
	}
	raw, ok := m["measurements"].([]any)
	if !ok {
		return fail(400, "measurements must be an array")
	}
	if len(raw) < 1 || len(raw) > 1000 {
		return fail(400, "measurements must contain 1-1000 items")
	}
	type item struct {
		t int64
		v float64
	}
	items := make([]item, 0, len(raw))
	for _, el := range raw {
		obj, ok := el.(map[string]any)
		if !ok {
			return fail(400, "each measurement must be an object")
		}
		t, err := intField(obj, "time", 0, maxTime)
		if err != nil {
			return err
		}
		v, err := numField(obj, "value")
		if err != nil {
			return err
		}
		items = append(items, item{t, v})
	}
	tx, err := a.db.Begin()
	if err != nil {
		return err
	}
	defer tx.Rollback()
	for _, it := range items {
		if _, err := tx.Exec(
			"INSERT OR REPLACE INTO measurements(station_id, time, value) VALUES(?, ?, ?)",
			id, it.t, it.v); err != nil {
			return err
		}
	}
	if err := tx.Commit(); err != nil {
		return err
	}
	writeJSON(w, 200, map[string]int{"received": len(items)})
	return nil
}

func (a *app) getMeasurements(w http.ResponseWriter, r *http.Request, id int64) error {
	if err := a.authStation(r, id); err != nil {
		return err
	}
	q := r.URL.Query()
	from, hasFrom, err := queryInt(q, "from", 0, maxTime)
	if err != nil {
		return err
	}
	to, hasTo, err := queryInt(q, "to", 0, maxTime)
	if err != nil {
		return err
	}
	limit, hasLimit, err := queryInt(q, "limit", 1, 1000)
	if err != nil {
		return err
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
		return err
	}
	defer rows.Close()
	out := []measOut{}
	for rows.Next() {
		var mo measOut
		if err := rows.Scan(&mo.Time, &mo.Value); err != nil {
			return err
		}
		out = append(out, mo)
	}
	if err := rows.Err(); err != nil {
		return err
	}
	writeJSON(w, 200, out)
	return nil
}

func makeSummary(start int64, vals []float64) summaryOut {
	n := len(vals)
	mn, mx := vals[0], vals[0]
	sum := 0.0
	for _, v := range vals {
		sum += v
		if v < mn {
			mn = v
		}
		if v > mx {
			mx = v
		}
	}
	sorted := make([]float64, n)
	copy(sorted, vals)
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

func (a *app) getSummary(w http.ResponseWriter, r *http.Request, id int64) error {
	if err := a.authStation(r, id); err != nil {
		return err
	}
	q := r.URL.Query()
	from, ok1, err := queryInt(q, "from", 0, maxTime)
	if err != nil {
		return err
	}
	to, ok2, err := queryInt(q, "to", 0, maxTime)
	if err != nil {
		return err
	}
	step, ok3, err := queryInt(q, "step", 60, 86400)
	if err != nil {
		return err
	}
	if !ok1 || !ok2 || !ok3 {
		return fail(400, "from, to and step are required")
	}
	if from >= to {
		return fail(400, "from must be before to")
	}
	pieces := (to - from + step - 1) / step
	if pieces > 1000 {
		return fail(400, "too many pieces, at most 1000")
	}
	rows, err := a.db.Query(
		"SELECT time, value FROM measurements WHERE station_id = ? AND time >= ? AND time < ? ORDER BY time ASC",
		id, from, to)
	if err != nil {
		return err
	}
	defer rows.Close()

	out := []summaryOut{}
	curIdx := int64(-1)
	vals := []float64{}
	flush := func() {
		if len(vals) == 0 {
			return
		}
		out = append(out, makeSummary(from+curIdx*step, vals))
		vals = vals[:0]
	}
	for rows.Next() {
		var t int64
		var v float64
		if err := rows.Scan(&t, &v); err != nil {
			return err
		}
		idx := (t - from) / step
		if idx != curIdx {
			flush()
			curIdx = idx
		}
		vals = append(vals, v)
	}
	if err := rows.Err(); err != nil {
		return err
	}
	flush()
	writeJSON(w, 200, out)
	return nil
}

// ---------- alarms ----------

func (a *app) getAlarms(w http.ResponseWriter, r *http.Request, id int64) error {
	if err := a.authStation(r, id); err != nil {
		return err
	}
	var high, low sql.NullFloat64
	err := a.db.QueryRow("SELECT high, low FROM stations WHERE id = ?", id).Scan(&high, &low)
	if errors.Is(err, sql.ErrNoRows) {
		return fail(404, "station not found")
	}
	if err != nil {
		return err
	}
	out := []alarmOut{}
	if !high.Valid || !low.Valid {
		writeJSON(w, 200, out)
		return nil
	}
	rows, err := a.db.Query("SELECT time, value FROM measurements WHERE station_id = ? ORDER BY time ASC", id)
	if err != nil {
		return err
	}
	defer rows.Close()
	var cur *alarmOut
	for rows.Next() {
		var t int64
		var v float64
		if err := rows.Scan(&t, &v); err != nil {
			return err
		}
		if cur == nil {
			if v > high.Float64 {
				cur = &alarmOut{Start: t, Peak: v}
			}
		} else {
			if v < low.Float64 {
				end := t
				cur.End = &end
				out = append(out, *cur)
				cur = nil
			} else if v > cur.Peak {
				cur.Peak = v
			}
		}
	}
	if err := rows.Err(); err != nil {
		return err
	}
	if cur != nil {
		out = append(out, *cur)
	}
	writeJSON(w, 200, out)
	return nil
}
```