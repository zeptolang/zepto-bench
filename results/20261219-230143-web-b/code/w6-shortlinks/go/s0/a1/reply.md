```go
package main

import (
	"bytes"
	"crypto/rand"
	"crypto/sha256"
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
	"strconv"
	"strings"
	"sync"
	"time"
	"unicode/utf8"

	_ "modernc.org/sqlite"
	"golang.org/x/crypto/bcrypt"
)

const (
	timeLayout       = time.RFC3339
	maxBodyBytes     = 1 << 20
	maxURLLen        = 2000
	maxTitleLen      = 100
	maxRefLen        = 500
	maxMaxClicks     = 1000000
	maxExpiresIn     = 31536000
	generatedSlugLen = 8
	alnum            = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
)

var (
	db       *sql.DB
	nameRe   = regexp.MustCompile(`^[A-Za-z0-9_-]{3,30}$`)
	pageTmpl = template.Must(template.New("page").Parse(pageHTML))

	sessMu   sync.RWMutex
	sessions = map[string]int64{}
)

const pageHTML = `<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<title>{{.Heading}} - statistics</title>
</head>
<body>
<h1>{{.Heading}}</h1>
<p>Target: <a href="{{.URL}}">{{.URL}}</a></p>
<p>Clicks: <span id="clicks">{{.Clicks}}</span></p>
<table>
<thead><tr><th>Referrer</th><th>Clicks</th></tr></thead>
<tbody>
{{range .Referrers}}<tr><td>{{if .IsLink}}<a href="{{.Referrer}}">{{.Referrer}}</a>{{else}}{{.Referrer}}{{end}}</td><td>{{.Clicks}}</td></tr>
{{end}}</tbody>
</table>
</body>
</html>
`

// ---------- optional JSON fields (to distinguish absent / null / value) ----------

type optStr struct {
	Set, Null bool
	Val       string
}

func (o *optStr) UnmarshalJSON(b []byte) error {
	o.Set = true
	if string(b) == "null" {
		o.Null = true
		return nil
	}
	var s string
	if err := json.Unmarshal(b, &s); err != nil {
		return errors.New("must be a string")
	}
	o.Val = s
	return nil
}

type optInt struct {
	Set, Null bool
	Val       int64
}

func (o *optInt) UnmarshalJSON(b []byte) error {
	o.Set = true
	if string(b) == "null" {
		o.Null = true
		return nil
	}
	v, err := strconv.ParseInt(string(b), 10, 64)
	if err != nil {
		return errors.New("must be an integer")
	}
	o.Val = v
	return nil
}

// ---------- helpers ----------

func readBody(r *http.Request, v any) error {
	b, err := io.ReadAll(io.LimitReader(r.Body, maxBodyBytes+1))
	if err != nil {
		return err
	}
	if len(b) > maxBodyBytes {
		return errors.New("body too large")
	}
	return json.Unmarshal(b, v)
}

func writeJSON(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(v)
}

func writeErr(w http.ResponseWriter, status int, msg string) {
	writeJSON(w, status, map[string]string{"error": msg})
}

func dbFail(w http.ResponseWriter, err error) {
	log.Printf("db error: %v", err)
	writeErr(w, http.StatusInternalServerError, "internal error")
}

func allow(w http.ResponseWriter, r *http.Request, methods ...string) bool {
	for _, m := range methods {
		if r.Method == m {
			return true
		}
	}
	w.Header().Set("Allow", strings.Join(methods, ", "))
	writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
	return false
}

func isUnique(err error) bool {
	return err != nil && strings.Contains(err.Error(), "UNIQUE constraint failed")
}

func nowStr(t time.Time) string {
	return t.UTC().Format(timeLayout)
}

func inRange(v, lo, hi int64) bool {
	return v >= lo && v <= hi
}

func randomHex(n int) string {
	b := make([]byte, n)
	if _, err := rand.Read(b); err != nil {
		panic(err)
	}
	return hex.EncodeToString(b)
}

func randomSlug() string {
	b := make([]byte, generatedSlugLen)
	if _, err := rand.Read(b); err != nil {
		panic(err)
	}
	for i := range b {
		b[i] = alnum[int(b[i])%len(alnum)]
	}
	return string(b)
}

func prehash(s string) []byte {
	h := sha256.Sum256([]byte(s))
	return []byte(hex.EncodeToString(h[:]))
}

func truncRunes(s string, n int) string {
	if utf8.RuneCountInString(s) <= n {
		return s
	}
	return string([]rune(s)[:n])
}

func validURL(s string) bool {
	if s == "" || utf8.RuneCountInString(s) > maxURLLen {
		return false
	}
	if strings.ContainsFunc(s, func(r rune) bool { return r <= ' ' || r == 0x7f }) {
		return false
	}
	u, err := url.Parse(s)
	if err != nil {
		return false
	}
	sch := strings.ToLower(u.Scheme)
	if sch != "http" && sch != "https" {
		return false
	}
	return u.Hostname() != ""
}

func isWebAddress(s string) bool {
	u, err := url.Parse(s)
	if err != nil {
		return false
	}
	sch := strings.ToLower(u.Scheme)
	return (sch == "http" || sch == "https") && u.Hostname() != ""
}

// ---------- database ----------

type querier interface {
	QueryRow(query string, args ...any) *sql.Row
	Query(query string, args ...any) (*sql.Rows, error)
	Exec(query string, args ...any) (sql.Result, error)
}

type linkRow struct {
	Slug      string
	Owner     int64
	URL       string
	Title     string
	Clicks    int64
	MaxClicks sql.NullInt64
	CreatedAt string
	ExpiresAt sql.NullString
}

const linkCols = "slug, owner_id, url, title, clicks, max_clicks, created_at, expires_at"

type scanner interface {
	Scan(dest ...any) error
}

func scanLink(s scanner) (*linkRow, error) {
	var l linkRow
	err := s.Scan(&l.Slug, &l.Owner, &l.URL, &l.Title, &l.Clicks, &l.MaxClicks, &l.CreatedAt, &l.ExpiresAt)
	if err != nil {
		return nil, err
	}
	return &l, nil
}

func getOwnedLink(q querier, slug string, uid int64) (*linkRow, error) {
	row := q.QueryRow("SELECT "+linkCols+" FROM links WHERE slug = ? AND owner_id = ?", slug, uid)
	return scanLink(row)
}

// lookupOwned returns the link if the user owns it; otherwise it writes 404 or 500.
func lookupOwned(w http.ResponseWriter, q querier, slug string, uid int64) (*linkRow, bool) {
	row, err := getOwnedLink(q, slug, uid)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, http.StatusNotFound, "link not found")
		return nil, false
	}
	if err != nil {
		dbFail(w, err)
		return nil, false
	}
	return row, true
}

type linkJSON struct {
	Slug      string  `json:"slug"`
	URL       string  `json:"url"`
	Title     string  `json:"title"`
	Clicks    int64   `json:"clicks"`
	MaxClicks *int64  `json:"max_clicks"`
	CreatedAt string  `json:"created_at"`
	ExpiresAt *string `json:"expires_at"`
}

func (l *linkRow) toJSON() linkJSON {
	out := linkJSON{
		Slug:      l.Slug,
		URL:       l.URL,
		Title:     l.Title,
		Clicks:    l.Clicks,
		CreatedAt: l.CreatedAt,
	}
	if l.MaxClicks.Valid {
		v := l.MaxClicks.Int64
		out.MaxClicks = &v
	}
	if l.ExpiresAt.Valid {
		s := l.ExpiresAt.String
		out.ExpiresAt = &s
	}
	return out
}

type refStat struct {
	Referrer string `json:"referrer"`
	Clicks   int64  `json:"clicks"`
}

func loadReferrers(q querier, slug string) ([]refStat, error) {
	rows, err := q.Query("SELECT referrer, COUNT(*) FROM clicks WHERE slug = ? GROUP BY referrer ORDER BY COUNT(*) DESC, referrer ASC", slug)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []refStat{}
	for rows.Next() {
		var s refStat
		if err := rows.Scan(&s.Referrer, &s.Clicks); err != nil {
			return nil, err
		}
		out = append(out, s)
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	return out, nil
}

func openDB(dir string) (*sql.DB, error) {
	abs, err := filepath.Abs(dir)
	if err != nil {
		return nil, err
	}
	if err := os.MkdirAll(abs, 0o755); err != nil {
		return nil, err
	}
	dsn := "file:" + filepath.Join(abs, "shortlinks.db") +
		"?_pragma=busy_timeout(10000)&_pragma=journal_mode(WAL)&_pragma=synchronous(NORMAL)"
	d, err := sql.Open("sqlite", dsn)
	if err != nil {
		return nil, err
	}
	// A single connection serializes all access and avoids SQLite lock upgrade problems.
	d.SetMaxOpenConns(1)
	d.SetMaxIdleConns(1)
	schema := []string{
		`CREATE TABLE IF NOT EXISTS users (
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			username TEXT NOT NULL UNIQUE,
			password_hash TEXT NOT NULL
		)`,
		`CREATE TABLE IF NOT EXISTS links (
			slug TEXT PRIMARY KEY,
			owner_id INTEGER NOT NULL,
			url TEXT NOT NULL,
			title TEXT NOT NULL DEFAULT '',
			clicks INTEGER NOT NULL DEFAULT 0,
			max_clicks INTEGER,
			created_at TEXT NOT NULL,
			expires_at TEXT
		)`,
		`CREATE INDEX IF NOT EXISTS links_owner ON links(owner_id)`,
		`CREATE TABLE IF NOT EXISTS clicks (
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			slug TEXT NOT NULL,
			referrer TEXT NOT NULL,
			created_at TEXT NOT NULL
		)`,
		`CREATE INDEX IF NOT EXISTS clicks_slug ON clicks(slug)`,
	}
	for _, s := range schema {
		if _, err := d.Exec(s); err != nil {
			d.Close()
			return nil, err
		}
	}
	return d, nil
}

// ---------- auth ----------

func authenticate(w http.ResponseWriter, r *http.Request) (int64, bool) {
	h := r.Header.Get("Authorization")
	if len(h) < 7 || !strings.EqualFold(h[:7], "Bearer ") {
		writeErr(w, http.StatusUnauthorized, "missing or invalid token")
		return 0, false
	}
	tok := strings.TrimSpace(h[7:])
	sessMu.RLock()
	uid, ok := sessions[tok]
	sessMu.RUnlock()
	if !ok || tok == "" {
		writeErr(w, http.StatusUnauthorized, "missing or invalid token")
		return 0, false
	}
	return uid, true
}

type credReq struct {
	Username optStr `json:"username"`
	Password optStr `json:"password"`
}

func handleRegister(w http.ResponseWriter, r *http.Request) {
	var req credReq
	if err := readBody(r, &req); err != nil {
		writeErr(w, http.StatusBadRequest, "invalid request body")
		return
	}
	if !req.Username.Set || req.Username.Null || !req.Password.Set || req.Password.Null {
		writeErr(w, http.StatusBadRequest, "username and password are required")
		return
	}
	name := req.Username.Val
	pw := req.Password.Val
	if !nameRe.MatchString(name) {
		writeErr(w, http.StatusBadRequest, "invalid username")
		return
	}
	pl := utf8.RuneCountInString(pw)
	if pl < 8 || pl > 100 {
		writeErr(w, http.StatusBadRequest, "password must be 8-100 characters")
		return
	}
	hash, err := bcrypt.GenerateFromPassword(prehash(pw), bcrypt.DefaultCost)
	if err != nil {
		dbFail(w, err)
		return
	}
	res, err := db.Exec("INSERT INTO users (username, password_hash) VALUES (?, ?)", name, string(hash))
	if err != nil {
		if isUnique(err) {
			writeErr(w, http.StatusConflict, "username already taken")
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
	writeJSON(w, http.StatusCreated, map[string]any{"id": id, "username": name})
}

func handleLogin(w http.ResponseWriter, r *http.Request) {
	var req credReq
	if err := readBody(r, &req); err != nil {
		writeErr(w, http.StatusBadRequest, "invalid request body")
		return
	}
	if !req.Username.Set || req.Username.Null || !req.Password.Set || req.Password.Null {
		writeErr(w, http.StatusBadRequest, "username and password are required")
		return
	}
	var id int64
	var hash string
	err := db.QueryRow("SELECT id, password_hash FROM users WHERE username = ?", req.Username.Val).Scan(&id, &hash)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, http.StatusUnauthorized, "wrong username or password")
		return
	}
	if err != nil {
		dbFail(w, err)
		return
	}
	if err := bcrypt.CompareHashAndPassword([]byte(hash), prehash(req.Password.Val)); err != nil {
		writeErr(w, http.StatusUnauthorized, "wrong username or password")
		return
	}
	tok := randomHex(32)
	sessMu.Lock()
	sessions[tok] = id
	sessMu.Unlock()
	writeJSON(w, http.StatusOK, map[string]string{"token": tok})
}

// ---------- links ----------

type createReq struct {
	URL       optStr `json:"url"`
	Slug      optStr `json:"slug"`
	Title     optStr `json:"title"`
	MaxClicks optInt `json:"max_clicks"`
	ExpiresIn optInt `json:"expires_in"`
}

func handleCreateLink(w http.ResponseWriter, r *http.Request, uid int64) {
	var req createReq
	if err := readBody(r, &req); err != nil {
		writeErr(w, http.StatusBadRequest, "invalid request body")
		return
	}
	if !req.URL.Set || req.URL.Null {
		writeErr(w, http.StatusBadRequest, "url is required")
		return
	}
	if !validURL(req.URL.Val) {
		writeErr(w, http.StatusBadRequest, "invalid url")
		return
	}
	title := ""
	if req.Title.Set && !req.Title.Null {
		title = req.Title.Val
	}
	if utf8.RuneCountInString(title) > maxTitleLen {
		writeErr(w, http.StatusBadRequest, "title too long")
		return
	}
	var maxClicks sql.NullInt64
	if req.MaxClicks.Set && !req.MaxClicks.Null {
		if !inRange(req.MaxClicks.Val, 1, maxMaxClicks) {
			writeErr(w, http.StatusBadRequest, "max_clicks out of range")
			return
		}
		maxClicks = sql.NullInt64{Int64: req.MaxClicks.Val, Valid: true}
	}
	now := time.Now().UTC().Truncate(time.Second)
	var expires sql.NullString
	if req.ExpiresIn.Set && !req.ExpiresIn.Null {
		if !inRange(req.ExpiresIn.Val, 1, maxExpiresIn) {
			writeErr(w, http.StatusBadRequest, "expires_in out of range")
			return
		}
		expires = sql.NullString{String: nowStr(now.Add(time.Duration(req.ExpiresIn.Val) * time.Second)), Valid: true}
	}
	givenSlug := req.Slug.Set && !req.Slug.Null
	if givenSlug && !nameRe.MatchString(req.Slug.Val) {
		writeErr(w, http.StatusBadRequest, "invalid slug")
		return
	}
	created := nowStr(now)
	attempts := 1
	if !givenSlug {
		attempts = 20
	}
	for attempt := 0; attempt < attempts; attempt++ {
		slug := req.Slug.Val
		if !givenSlug {
			slug = randomSlug()
		}
		_, err := db.Exec(
			`INSERT INTO links (slug, owner_id, url, title, clicks, max_clicks, created_at, expires_at)
			 VALUES (?, ?, ?, ?, 0, ?, ?, ?)`,
			slug, uid, req.URL.Val, title, maxClicks, created, expires)
		if err == nil {
			row := linkRow{
				Slug:      slug,
				Owner:     uid,
				URL:       req.URL.Val,
				Title:     title,
				Clicks:    0,
				MaxClicks: maxClicks,
				CreatedAt: created,
				ExpiresAt: expires,
			}
			writeJSON(w, http.StatusCreated, row.toJSON())
			return
		}
		if !isUnique(err) {
			dbFail(w, err)
			return
		}
		if givenSlug {
			writeErr(w, http.StatusConflict, "slug already taken")
			return
		}
	}
	writeErr(w, http.StatusInternalServerError, "could not generate slug")
}

func handleListLinks(w http.ResponseWriter, r *http.Request, uid int64) {
	q := r.URL.Query()
	sortVal := "created"
	if v, ok := q["sort"]; ok && len(v) > 0 {
		sortVal = v[0]
	}
	var order string
	switch sortVal {
	case "created":
		order = "created_at DESC, rowid DESC"
	case "clicks":
		order = "clicks DESC, created_at DESC, rowid DESC"
	case "slug":
		order = "slug ASC"
	default:
		writeErr(w, http.StatusBadRequest, "invalid sort")
		return
	}
	filter := ""
	hasFilter := false
	if v, ok := q["q"]; ok && len(v) > 0 && v[0] != "" {
		filter = strings.ToLower(v[0])
		hasFilter = true
	}
	rows, err := db.Query("SELECT "+linkCols+" FROM links WHERE owner_id = ? ORDER BY "+order, uid)
	if err != nil {
		dbFail(w, err)
		return
	}
	defer rows.Close()
	out := []linkJSON{}
	for rows.Next() {
		l, err := scanLink(rows)
		if err != nil {
			dbFail(w, err)
			return
		}
		if hasFilter && !strings.Contains(strings.ToLower(l.Title), filter) {
			continue
		}
		out = append(out, l.toJSON())
	}
	if err := rows.Err(); err != nil {
		dbFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, out)
}

func handleGetLink(w http.ResponseWriter, uid int64, slug string) {
	row, ok := lookupOwned(w, db, slug, uid)
	if !ok {
		return
	}
	writeJSON(w, http.StatusOK, row.toJSON())
}

type patchReq struct {
	URL       optStr `json:"url"`
	Title     optStr `json:"title"`
	MaxClicks optInt `json:"max_clicks"`
	ExpiresIn optInt `json:"expires_in"`
}

func handlePatchLink(w http.ResponseWriter, r *http.Request, uid int64, slug string) {
	var req patchReq
	if err := readBody(r, &req); err != nil {
		writeErr(w, http.StatusBadRequest, "invalid request body")
		return
	}
	if req.URL.Set && (req.URL.Null || !validURL(req.URL.Val)) {
		writeErr(w, http.StatusBadRequest, "invalid url")
		return
	}
	if req.Title.Set && (req.Title.Null || utf8.RuneCountInString(req.Title.Val) > maxTitleLen) {
		writeErr(w, http.StatusBadRequest, "invalid title")
		return
	}
	if req.MaxClicks.Set && !req.MaxClicks.Null && !inRange(req.MaxClicks.Val, 1, maxMaxClicks) {
		writeErr(w, http.StatusBadRequest, "max_clicks out of range")
		return
	}
	if req.ExpiresIn.Set && !req.ExpiresIn.Null && !inRange(req.ExpiresIn.Val, 1, maxExpiresIn) {
		writeErr(w, http.StatusBadRequest, "expires_in out of range")
		return
	}
	tx, err := db.Begin()
	if err != nil {
		dbFail(w, err)
		return
	}
	defer tx.Rollback()
	row, ok := lookupOwned(w, tx, slug, uid)
	if !ok {
		return
	}
	now := time.Now().UTC().Truncate(time.Second)
	if req.URL.Set {
		row.URL = req.URL.Val
	}
	if req.Title.Set {
		row.Title = req.Title.Val
	}
	if req.MaxClicks.Set {
		if req.MaxClicks.Null {
			row.MaxClicks = sql.NullInt64{}
		} else {
			row.MaxClicks = sql.NullInt64{Int64: req.MaxClicks.Val, Valid: true}
		}
	}
	if req.ExpiresIn.Set {
		if req.ExpiresIn.Null {
			row.ExpiresAt = sql.NullString{}
		} else {
			row.ExpiresAt = sql.NullString{
				String: nowStr(now.Add(time.Duration(req.ExpiresIn.Val) * time.Second)),
				Valid:  true,
			}
		}
	}
	if _, err := tx.Exec(
		"UPDATE links SET url = ?, title = ?, max_clicks = ?, expires_at = ? WHERE slug = ? AND owner_id = ?",
		row.URL, row.Title, row.MaxClicks, row.ExpiresAt, slug, uid); err != nil {
		dbFail(w, err)
		return
	}
	if err := tx.Commit(); err != nil {
		dbFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, row.toJSON())
}

func handleDeleteLink(w http.ResponseWriter, uid int64, slug string) {
	tx, err := db.Begin()
	if err != nil {
		dbFail(w, err)
		return
	}
	defer tx.Rollback()
	if _, ok := lookupOwned(w, tx, slug, uid); !ok {
		return
	}
	if _, err := tx.Exec("DELETE FROM clicks WHERE slug = ?", slug); err != nil {
		dbFail(w, err)
		return
	}
	if _, err := tx.Exec("DELETE FROM links WHERE slug = ? AND owner_id = ?", slug, uid); err != nil {
		dbFail(w, err)
		return
	}
	if err := tx.Commit(); err != nil {
		dbFail(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

type statsJSON struct {
	Clicks    int64     `json:"clicks"`
	Referrers []refStat `json:"referrers"`
}

func handleStats(w http.ResponseWriter, uid int64, slug string) {
	row, ok := lookupOwned(w, db, slug, uid)
	if !ok {
		return
	}
	refs, err := loadReferrers(db, slug)
	if err != nil {
		dbFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, statsJSON{Clicks: row.Clicks, Referrers: refs})
}

type pageRef struct {
	Referrer string
	IsLink   bool
	Clicks   int64
}

type pageData struct {
	Heading   string
	URL       string
	Clicks    int64
	Referrers []pageRef
}

func handlePage(w http.ResponseWriter, uid int64, slug string) {
	row, ok := lookupOwned(w, db, slug, uid)
	if !ok {
		return
	}
	refs, err := loadReferrers(db, slug)
	if err != nil {
		dbFail(w, err)
		return
	}
	heading := row.Title
	if heading == "" {
		heading = row.Slug
	}
	data := pageData{Heading: heading, URL: row.URL, Clicks: row.Clicks, Referrers: []pageRef{}}
	for _, rf := range refs {
		data.Referrers = append(data.Referrers, pageRef{
			Referrer: rf.Referrer,
			IsLink:   isWebAddress(rf.Referrer),
			Clicks:   rf.Clicks,
		})
	}
	var buf bytes.Buffer
	if err := pageTmpl.Execute(&buf, data); err != nil {
		dbFail(w, err)
		return
	}
	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	w.WriteHeader(http.StatusOK)
	_, _ = w.Write(buf.Bytes())
}

// ---------- following ----------

func handleFollow(w http.ResponseWriter, r *http.Request, slug string) {
	ref := truncRunes(r.Header.Get("Referer"), maxRefLen)
	tx, err := db.Begin()
	if err != nil {
		dbFail(w, err)
		return
	}
	defer tx.Rollback()

	var target string
	var maxc sql.NullInt64
	var clicks int64
	var exp sql.NullString
	err = tx.QueryRow("SELECT url, max_clicks, clicks, expires_at FROM links WHERE slug = ?", slug).
		Scan(&target, &maxc, &clicks, &exp)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, http.StatusNotFound, "link not found")
		return
	}
	if err != nil {
		dbFail(w, err)
		return
	}
	now := time.Now().UTC()
	if exp.Valid {
		t, perr := time.Parse(timeLayout, exp.String)
		if perr != nil || !now.Before(t) {
			writeErr(w, http.StatusGone, "link expired")
			return
		}
	}
	if maxc.Valid && clicks >= maxc.Int64 {
		writeErr(w, http.StatusGone, "click limit reached")
		return
	}
	if _, err := tx.Exec("UPDATE links SET clicks = clicks + 1 WHERE slug = ?", slug); err != nil {
		dbFail(w, err)
		return
	}
	if _, err := tx.Exec("INSERT INTO clicks (slug, referrer, created_at) VALUES (?, ?, ?)", slug, ref, nowStr(now)); err != nil {
		dbFail(w, err)
		return
	}
	if err := tx.Commit(); err != nil {
		dbFail(w, err)
		return
	}
	w.Header().Set("Location", target)
	w.WriteHeader(http.StatusFound)
}

// ---------- routing ----------

func route(w http.ResponseWriter, r *http.Request) {
	p := r.URL.Path
	switch {
	case p == "/health":
		if !allow(w, r, http.MethodGet) {
			return
		}
		writeJSON(w, http.StatusOK, map[string]string{"status": "ok"})

	case p == "/register":
		if !allow(w, r, http.MethodPost) {
			return
		}
		handleRegister(w, r)

	case p == "/login":
		if !allow(w, r, http.MethodPost) {
			return
		}
		handleLogin(w, r)

	case p == "/links":
		if !allow(w, r, http.MethodGet, http.MethodPost) {
			return
		}
		uid, ok := authenticate(w, r)
		if !ok {
			return
		}
		if r.Method == http.MethodGet {
			handleListLinks(w, r, uid)
		} else {
			handleCreateLink(w, r, uid)
		}

	case strings.HasPrefix(p, "/links/"):
		parts := strings.Split(p[len("/links/"):], "/")
		slug := parts[0]
		switch {
		case len(parts) == 1:
			if !allow(w, r, http.MethodGet, http.MethodPatch, http.MethodDelete) {
				return
			}
			uid, ok := authenticate(w, r)
			if !ok {
				return
			}
			switch r.Method {
			case http.MethodGet:
				handleGetLink(w, uid, slug)
			case http.MethodPatch:
				handlePatchLink(w, r, uid, slug)
			case http.MethodDelete:
				handleDeleteLink(w, uid, slug)
			}
		case len(parts) == 2 && parts[1] == "stats":
			if !allow(w, r, http.MethodGet) {
				return
			}
			uid, ok := authenticate(w, r)
			if !ok {
				return
			}
			handleStats(w, uid, slug)
		case len(parts) == 2 && parts[1] == "page":
			if !allow(w, r, http.MethodGet) {
				return
			}
			uid, ok := authenticate(w, r)
			if !ok {
				return
			}
			handlePage(w, uid, slug)
		default:
			writeErr(w, http.StatusNotFound, "not found")
		}

	case strings.HasPrefix(p, "/s/"):
		slug := p[len("/s/"):]
		if slug == "" || strings.Contains(slug, "/") {
			writeErr(w, http.StatusNotFound, "not found")
			return
		}
		if !allow(w, r, http.MethodGet) {
			return
		}
		handleFollow(w, r, slug)

	default:
		writeErr(w, http.StatusNotFound, "not found")
	}
}

func main() {
	if len(os.Args) != 3 {
		fmt.Fprintln(os.Stderr, "usage: service PORT DATADIR")
		os.Exit(2)
	}
	d, err := openDB(os.Args[2])
	if err != nil {
		log.Fatalf("open database: %v", err)
	}
	db = d

	ln, err := net.Listen("tcp", net.JoinHostPort("127.0.0.1", os.Args[1]))
	if err != nil {
		log.Fatalf("listen: %v", err)
	}
	srv := &http.Server{
		Handler:           http.HandlerFunc(route),
		ReadHeaderTimeout: 10 * time.Second,
	}
	log.Fatal(srv.Serve(ln))
}
```