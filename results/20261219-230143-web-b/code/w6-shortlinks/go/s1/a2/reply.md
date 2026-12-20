The error comes from a leftover stub, `handleFollow`, which I left in the file by mistake. The real redirect logic is in `followLink`, so I removed the stub and its placeholder variable `r0Referer`. Nothing else changes.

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
	"net"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"sync"
	"time"
	"unicode/utf8"

	"golang.org/x/crypto/argon2"
	_ "modernc.org/sqlite"
)

var db *sql.DB

// ---------- tokens (in memory; users re-login after restart) ----------

var (
	tokMu  sync.RWMutex
	tokens = map[string]int64{}
)

func newToken() (string, error) {
	b := make([]byte, 32)
	if _, err := io.ReadFull(rand.Reader, b); err != nil {
		return "", err
	}
	return base64.RawURLEncoding.EncodeToString(b), nil
}

func authUser(r *http.Request) (int64, bool) {
	h := r.Header.Get("Authorization")
	const prefix = "bearer "
	if len(h) <= len(prefix) || !strings.EqualFold(h[:len(prefix)], prefix) {
		return 0, false
	}
	tok := strings.TrimSpace(h[len(prefix):])
	tokMu.RLock()
	uid, ok := tokens[tok]
	tokMu.RUnlock()
	return uid, ok
}

func requireAuth(w http.ResponseWriter, r *http.Request) (int64, bool) {
	uid, ok := authUser(r)
	if !ok {
		w.Header().Set("WWW-Authenticate", "Bearer")
		writeErr(w, http.StatusUnauthorized, "unauthorized")
		return 0, false
	}
	return uid, true
}

// ---------- password hashing ----------

const (
	argonTime    = 2
	argonMem     = 19 * 1024
	argonThreads = 1
	argonKeyLen  = 32
	argonSaltLen = 16
)

func hashPassword(p string) (string, error) {
	salt := make([]byte, argonSaltLen)
	if _, err := io.ReadFull(rand.Reader, salt); err != nil {
		return "", err
	}
	key := argon2.IDKey([]byte(p), salt, argonTime, argonMem, argonThreads, argonKeyLen)
	return base64.RawStdEncoding.EncodeToString(salt) + "$" + base64.RawStdEncoding.EncodeToString(key), nil
}

func verifyPassword(p, stored string) bool {
	parts := strings.SplitN(stored, "$", 2)
	if len(parts) != 2 {
		return false
	}
	salt, err := base64.RawStdEncoding.DecodeString(parts[0])
	if err != nil {
		return false
	}
	key, err := base64.RawStdEncoding.DecodeString(parts[1])
	if err != nil || len(key) == 0 {
		return false
	}
	k := argon2.IDKey([]byte(p), salt, argonTime, argonMem, argonThreads, uint32(len(key)))
	return subtle.ConstantTimeCompare(k, key) == 1
}

// ---------- JSON helpers ----------

func writeJSON(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(v)
}

func writeErr(w http.ResponseWriter, status int, msg string) {
	writeJSON(w, status, map[string]string{"error": msg})
}

func serverErr(w http.ResponseWriter, err error) {
	log.Printf("internal error: %v", err)
	writeErr(w, http.StatusInternalServerError, "internal error")
}

func methodNotAllowed(w http.ResponseWriter, allow string) {
	w.Header().Set("Allow", allow)
	writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
}

func readObject(w http.ResponseWriter, r *http.Request) (map[string]any, bool) {
	r.Body = http.MaxBytesReader(w, r.Body, 1<<20)
	dec := json.NewDecoder(r.Body)
	dec.UseNumber()
	var m map[string]any
	if err := dec.Decode(&m); err != nil || m == nil {
		writeErr(w, http.StatusBadRequest, "body must be a JSON object")
		return nil, false
	}
	if _, err := dec.Token(); err != io.EOF {
		writeErr(w, http.StatusBadRequest, "body must be a single JSON object")
		return nil, false
	}
	return m, true
}

// optString: absent or null -> present=false.
func optString(m map[string]any, key string) (string, bool, error) {
	v, ok := m[key]
	if !ok || v == nil {
		return "", false, nil
	}
	s, ok := v.(string)
	if !ok {
		return "", false, fmt.Errorf("%s must be a string", key)
	}
	return s, true, nil
}

func reqString(m map[string]any, key string) (string, error) {
	s, present, err := optString(m, key)
	if err != nil {
		return "", err
	}
	if !present {
		return "", fmt.Errorf("%s is required", key)
	}
	return s, nil
}

// optInt: absent or null -> present=false.
func optInt(m map[string]any, key string, lo, hi int64) (int64, bool, error) {
	v, ok := m[key]
	if !ok || v == nil {
		return 0, false, nil
	}
	num, ok := v.(json.Number)
	if !ok {
		return 0, false, fmt.Errorf("%s must be an integer", key)
	}
	n, err := strconv.ParseInt(num.String(), 10, 64)
	if err != nil {
		return 0, false, fmt.Errorf("%s must be an integer", key)
	}
	if n < lo || n > hi {
		return 0, false, fmt.Errorf("%s must be between %d and %d", key, lo, hi)
	}
	return n, true, nil
}

// ---------- validation ----------

func isNameChar(c byte) bool {
	return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '_' || c == '-'
}

// validIdent checks 3-30 letters, digits, '_' or '-'. Used for usernames and slugs.
func validIdent(s string) bool {
	if len(s) < 3 || len(s) > 30 {
		return false
	}
	for i := 0; i < len(s); i++ {
		if !isNameChar(s[i]) {
			return false
		}
	}
	return true
}

func isWebAddress(s string) bool {
	u, err := url.Parse(s)
	if err != nil {
		return false
	}
	return (u.Scheme == "http" || u.Scheme == "https") && u.Hostname() != ""
}

func validURL(s string) bool {
	return utf8.RuneCountInString(s) <= 2000 && isWebAddress(s)
}

func truncRunes(s string, n int) string {
	if utf8.RuneCountInString(s) <= n {
		return s
	}
	return string([]rune(s)[:n])
}

const alnum = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"

func randomSlug() string {
	out := make([]byte, 0, 8)
	buf := make([]byte, 32)
	for len(out) < 8 {
		if _, err := io.ReadFull(rand.Reader, buf); err != nil {
			panic(err)
		}
		for _, b := range buf {
			if int(b) >= 248 { // 62*4, avoids modulo bias
				continue
			}
			out = append(out, alnum[int(b)%62])
			if len(out) == 8 {
				break
			}
		}
	}
	return string(out)
}

// ---------- time helpers ----------

func nowMs() int64 { return time.Now().UnixMilli() }

func fmtTime(ms int64) string {
	return time.UnixMilli(ms).UTC().Format(time.RFC3339)
}

// ---------- link model ----------

const linkCols = "slug, url, title, clicks, max_clicks, created_at, expires_at"

type linkRow struct {
	Slug      string
	URL       string
	Title     string
	Clicks    int64
	MaxClicks sql.NullInt64
	CreatedAt int64
	ExpiresAt sql.NullInt64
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

func (l linkRow) view() linkJSON {
	j := linkJSON{
		Slug:      l.Slug,
		URL:       l.URL,
		Title:     l.Title,
		Clicks:    l.Clicks,
		CreatedAt: fmtTime(l.CreatedAt),
	}
	if l.MaxClicks.Valid {
		v := l.MaxClicks.Int64
		j.MaxClicks = &v
	}
	if l.ExpiresAt.Valid {
		s := fmtTime(l.ExpiresAt.Int64)
		j.ExpiresAt = &s
	}
	return j
}

type scanner interface {
	Scan(dest ...any) error
}

func scanLink(s scanner) (linkRow, error) {
	var l linkRow
	err := s.Scan(&l.Slug, &l.URL, &l.Title, &l.Clicks, &l.MaxClicks, &l.CreatedAt, &l.ExpiresAt)
	return l, err
}

type queryer interface {
	Exec(query string, args ...any) (sql.Result, error)
	Query(query string, args ...any) (*sql.Rows, error)
	QueryRow(query string, args ...any) *sql.Row
}

// getOwned returns the link only if it belongs to uid.
func getOwned(q queryer, uid int64, slug string) (linkRow, bool, error) {
	l, err := scanLink(q.QueryRow("SELECT "+linkCols+" FROM links WHERE slug = ? AND user_id = ?", slug, uid))
	if errors.Is(err, sql.ErrNoRows) {
		return linkRow{}, false, nil
	}
	if err != nil {
		return linkRow{}, false, err
	}
	return l, true, nil
}

func insertLink(uid int64, l linkRow) (bool, error) {
	res, err := db.Exec(`INSERT INTO links (slug, user_id, url, title, clicks, max_clicks, created_at, expires_at)
		VALUES (?, ?, ?, ?, 0, ?, ?, ?) ON CONFLICT(slug) DO NOTHING`,
		l.Slug, uid, l.URL, l.Title, l.MaxClicks, l.CreatedAt, l.ExpiresAt)
	if err != nil {
		return false, err
	}
	n, err := res.RowsAffected()
	return n == 1, err
}

type refJSON struct {
	Referrer string `json:"referrer"`
	Clicks   int64  `json:"clicks"`
}

func loadReferrers(slug string) ([]refJSON, error) {
	rows, err := db.Query("SELECT referrer, clicks FROM referrers WHERE slug = ? ORDER BY clicks DESC, referrer ASC", slug)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []refJSON{}
	for rows.Next() {
		var r refJSON
		if err := rows.Scan(&r.Referrer, &r.Clicks); err != nil {
			return nil, err
		}
		out = append(out, r)
	}
	return out, rows.Err()
}

// ---------- handlers: users ----------

func handleRegister(w http.ResponseWriter, r *http.Request) {
	m, ok := readObject(w, r)
	if !ok {
		return
	}
	username, err := reqString(m, "username")
	if err != nil {
		writeErr(w, http.StatusBadRequest, err.Error())
		return
	}
	password, err := reqString(m, "password")
	if err != nil {
		writeErr(w, http.StatusBadRequest, err.Error())
		return
	}
	if !validIdent(username) {
		writeErr(w, http.StatusBadRequest, "username must be 3-30 letters, digits, _ or -")
		return
	}
	pl := utf8.RuneCountInString(password)
	if pl < 8 || pl > 100 {
		writeErr(w, http.StatusBadRequest, "password must be 8-100 characters")
		return
	}
	hash, err := hashPassword(password)
	if err != nil {
		serverErr(w, err)
		return
	}
	res, err := db.Exec(`INSERT INTO users (username, password_hash, created_at) VALUES (?, ?, ?)
		ON CONFLICT(username) DO NOTHING`, username, hash, nowMs())
	if err != nil {
		serverErr(w, err)
		return
	}
	rc, err := res.RowsAffected()
	if err != nil {
		serverErr(w, err)
		return
	}
	if rc == 0 {
		writeErr(w, http.StatusConflict, "username already taken")
		return
	}
	id, err := res.LastInsertId()
	if err != nil {
		serverErr(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, map[string]any{"id": id, "username": username})
}

func handleLogin(w http.ResponseWriter, r *http.Request) {
	m, ok := readObject(w, r)
	if !ok {
		return
	}
	username, err := reqString(m, "username")
	if err != nil {
		writeErr(w, http.StatusBadRequest, err.Error())
		return
	}
	password, err := reqString(m, "password")
	if err != nil {
		writeErr(w, http.StatusBadRequest, err.Error())
		return
	}
	var uid int64
	var stored string
	err = db.QueryRow("SELECT id, password_hash FROM users WHERE username = ?", username).Scan(&uid, &stored)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, http.StatusUnauthorized, "invalid username or password")
		return
	}
	if err != nil {
		serverErr(w, err)
		return
	}
	if !verifyPassword(password, stored) {
		writeErr(w, http.StatusUnauthorized, "invalid username or password")
		return
	}
	tok, err := newToken()
	if err != nil {
		serverErr(w, err)
		return
	}
	tokMu.Lock()
	tokens[tok] = uid
	tokMu.Unlock()
	writeJSON(w, http.StatusOK, map[string]string{"token": tok})
}

// ---------- handlers: links ----------

func handleCreateLink(w http.ResponseWriter, r *http.Request, uid int64) {
	m, ok := readObject(w, r)
	if !ok {
		return
	}
	rawURL, err := reqString(m, "url")
	if err != nil {
		writeErr(w, http.StatusBadRequest, err.Error())
		return
	}
	if !validURL(rawURL) {
		writeErr(w, http.StatusBadRequest, "url must be a valid http or https address of at most 2000 characters")
		return
	}
	slug, hasSlug, err := optString(m, "slug")
	if err != nil {
		writeErr(w, http.StatusBadRequest, err.Error())
		return
	}
	if hasSlug && !validIdent(slug) {
		writeErr(w, http.StatusBadRequest, "slug must be 3-30 letters, digits, _ or -")
		return
	}
	title, _, err := optString(m, "title")
	if err != nil {
		writeErr(w, http.StatusBadRequest, err.Error())
		return
	}
	if utf8.RuneCountInString(title) > 100 {
		writeErr(w, http.StatusBadRequest, "title must be at most 100 characters")
		return
	}
	maxC, hasMax, err := optInt(m, "max_clicks", 1, 1000000)
	if err != nil {
		writeErr(w, http.StatusBadRequest, err.Error())
		return
	}
	expIn, hasExp, err := optInt(m, "expires_in", 1, 31536000)
	if err != nil {
		writeErr(w, http.StatusBadRequest, err.Error())
		return
	}

	now := nowMs()
	l := linkRow{URL: rawURL, Title: title, CreatedAt: now}
	if hasMax {
		l.MaxClicks = sql.NullInt64{Int64: maxC, Valid: true}
	}
	if hasExp {
		l.ExpiresAt = sql.NullInt64{Int64: now + expIn*1000, Valid: true}
	}

	if hasSlug {
		l.Slug = slug
		inserted, err := insertLink(uid, l)
		if err != nil {
			serverErr(w, err)
			return
		}
		if !inserted {
			writeErr(w, http.StatusConflict, "slug already taken")
			return
		}
	} else {
		inserted := false
		for attempt := 0; attempt < 50 && !inserted; attempt++ {
			l.Slug = randomSlug()
			inserted, err = insertLink(uid, l)
			if err != nil {
				serverErr(w, err)
				return
			}
		}
		if !inserted {
			serverErr(w, errors.New("could not allocate slug"))
			return
		}
	}
	writeJSON(w, http.StatusCreated, l.view())
}

func handleListLinks(w http.ResponseWriter, r *http.Request, uid int64) {
	q := r.URL.Query()
	var orderBy string
	switch q.Get("sort") {
	case "", "created":
		orderBy = "id DESC"
	case "clicks":
		orderBy = "clicks DESC, id DESC"
	case "slug":
		orderBy = "slug COLLATE NOCASE ASC, slug ASC"
	default:
		writeErr(w, http.StatusBadRequest, "sort must be created, clicks or slug")
		return
	}
	rows, err := db.Query("SELECT "+linkCols+" FROM links WHERE user_id = ? ORDER BY "+orderBy, uid)
	if err != nil {
		serverErr(w, err)
		return
	}
	defer rows.Close()
	needle := strings.ToLower(q.Get("q"))
	out := []linkJSON{}
	for rows.Next() {
		l, err := scanLink(rows)
		if err != nil {
			serverErr(w, err)
			return
		}
		if needle != "" && !strings.Contains(strings.ToLower(l.Title), needle) {
			continue
		}
		out = append(out, l.view())
	}
	if err := rows.Err(); err != nil {
		serverErr(w, err)
		return
	}
	writeJSON(w, http.StatusOK, out)
}

func handleGetLink(w http.ResponseWriter, uid int64, slug string) {
	l, found, err := getOwned(db, uid, slug)
	if err != nil {
		serverErr(w, err)
		return
	}
	if !found {
		writeErr(w, http.StatusNotFound, "not found")
		return
	}
	writeJSON(w, http.StatusOK, l.view())
}

func handlePatchLink(w http.ResponseWriter, r *http.Request, uid int64, slug string) {
	m, ok := readObject(w, r)
	if !ok {
		return
	}
	if v, present := m["url"]; present && v == nil {
		writeErr(w, http.StatusBadRequest, "url cannot be null")
		return
	}
	if v, present := m["title"]; present && v == nil {
		writeErr(w, http.StatusBadRequest, "title cannot be null")
		return
	}
	newURL, hasURL, err := optString(m, "url")
	if err != nil {
		writeErr(w, http.StatusBadRequest, err.Error())
		return
	}
	if hasURL && !validURL(newURL) {
		writeErr(w, http.StatusBadRequest, "url must be a valid http or https address of at most 2000 characters")
		return
	}
	newTitle, hasTitle, err := optString(m, "title")
	if err != nil {
		writeErr(w, http.StatusBadRequest, err.Error())
		return
	}
	if utf8.RuneCountInString(newTitle) > 100 {
		writeErr(w, http.StatusBadRequest, "title must be at most 100 characters")
		return
	}

	now := nowMs()
	hasMaxKey, hasExpKey := false, false
	var maxV, expV sql.NullInt64
	if raw, present := m["max_clicks"]; present {
		hasMaxKey = true
		if raw != nil {
			n, _, err := optInt(m, "max_clicks", 1, 1000000)
			if err != nil {
				writeErr(w, http.StatusBadRequest, err.Error())
				return
			}
			maxV = sql.NullInt64{Int64: n, Valid: true}
		}
	}
	if raw, present := m["expires_in"]; present {
		hasExpKey = true
		if raw != nil {
			n, _, err := optInt(m, "expires_in", 1, 31536000)
			if err != nil {
				writeErr(w, http.StatusBadRequest, err.Error())
				return
			}
			expV = sql.NullInt64{Int64: now + n*1000, Valid: true}
		}
	}

	tx, err := db.Begin()
	if err != nil {
		serverErr(w, err)
		return
	}
	defer tx.Rollback()

	cur, found, err := getOwned(tx, uid, slug)
	if err != nil {
		serverErr(w, err)
		return
	}
	if !found {
		writeErr(w, http.StatusNotFound, "not found")
		return
	}
	if hasURL {
		cur.URL = newURL
	}
	if hasTitle {
		cur.Title = newTitle
	}
	if hasMaxKey {
		cur.MaxClicks = maxV
	}
	if hasExpKey {
		cur.ExpiresAt = expV
	}
	if _, err := tx.Exec("UPDATE links SET url = ?, title = ?, max_clicks = ?, expires_at = ? WHERE slug = ? AND user_id = ?",
		cur.URL, cur.Title, cur.MaxClicks, cur.ExpiresAt, slug, uid); err != nil {
		serverErr(w, err)
		return
	}
	if err := tx.Commit(); err != nil {
		serverErr(w, err)
		return
	}
	writeJSON(w, http.StatusOK, cur.view())
}

func handleDeleteLink(w http.ResponseWriter, uid int64, slug string) {
	tx, err := db.Begin()
	if err != nil {
		serverErr(w, err)
		return
	}
	defer tx.Rollback()
	res, err := tx.Exec("DELETE FROM links WHERE slug = ? AND user_id = ?", slug, uid)
	if err != nil {
		serverErr(w, err)
		return
	}
	n, err := res.RowsAffected()
	if err != nil {
		serverErr(w, err)
		return
	}
	if n == 0 {
		writeErr(w, http.StatusNotFound, "not found")
		return
	}
	if _, err := tx.Exec("DELETE FROM referrers WHERE slug = ?", slug); err != nil {
		serverErr(w, err)
		return
	}
	if err := tx.Commit(); err != nil {
		serverErr(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

type statsJSON struct {
	Clicks    int64     `json:"clicks"`
	Referrers []refJSON `json:"referrers"`
}

func handleStats(w http.ResponseWriter, uid int64, slug string) {
	l, found, err := getOwned(db, uid, slug)
	if err != nil {
		serverErr(w, err)
		return
	}
	if !found {
		writeErr(w, http.StatusNotFound, "not found")
		return
	}
	refs, err := loadReferrers(slug)
	if err != nil {
		serverErr(w, err)
		return
	}
	writeJSON(w, http.StatusOK, statsJSON{Clicks: l.Clicks, Referrers: refs})
}

type pageRef struct {
	Referrer string
	Clicks   int64
	Link     bool
}

type pageData struct {
	Title     string
	URL       string
	Clicks    int64
	Referrers []pageRef
}

var pageTmpl = template.Must(template.New("page").Parse(`<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<title>{{.Title}} - statistics</title>
</head>
<body>
<h1>{{.Title}}</h1>
<p>Target: <a href="{{.URL}}">{{.URL}}</a></p>
<p>Clicks: {{.Clicks}}</p>
<table>
<thead><tr><th>Referrer</th><th>Clicks</th></tr></thead>
<tbody>
{{range .Referrers}}<tr><td>{{if .Link}}<a href="{{.Referrer}}">{{.Referrer}}</a>{{else}}{{.Referrer}}{{end}}</td><td>{{.Clicks}}</td></tr>
{{end}}</tbody>
</table>
</body>
</html>
`))

func handlePage(w http.ResponseWriter, uid int64, slug string) {
	l, found, err := getOwned(db, uid, slug)
	if err != nil {
		serverErr(w, err)
		return
	}
	if !found {
		writeErr(w, http.StatusNotFound, "not found")
		return
	}
	refs, err := loadReferrers(slug)
	if err != nil {
		serverErr(w, err)
		return
	}
	data := pageData{Title: l.Title, URL: l.URL, Clicks: l.Clicks}
	for _, rf := range refs {
		data.Referrers = append(data.Referrers, pageRef{
			Referrer: rf.Referrer,
			Clicks:   rf.Clicks,
			Link:     isWebAddress(rf.Referrer),
		})
	}
	var buf bytes.Buffer
	if err := pageTmpl.Execute(&buf, data); err != nil {
		serverErr(w, err)
		return
	}
	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	w.WriteHeader(http.StatusOK)
	_, _ = w.Write(buf.Bytes())
}

// ---------- following links ----------

func followLink(w http.ResponseWriter, r *http.Request, slug string) {
	now := nowMs()
	ref := truncRunes(r.Header.Get("Referer"), 500)

	tx, err := db.Begin()
	if err != nil {
		serverErr(w, err)
		return
	}
	defer tx.Rollback()

	res, err := tx.Exec(`UPDATE links SET clicks = clicks + 1
		WHERE slug = ? AND (max_clicks IS NULL OR clicks < max_clicks)
		AND (expires_at IS NULL OR expires_at > ?)`, slug, now)
	if err != nil {
		serverErr(w, err)
		return
	}
	n, err := res.RowsAffected()
	if err != nil {
		serverErr(w, err)
		return
	}
	if n == 0 {
		_, err := scanLink(tx.QueryRow("SELECT "+linkCols+" FROM links WHERE slug = ?", slug))
		if errors.Is(err, sql.ErrNoRows) {
			writeErr(w, http.StatusNotFound, "not found")
			return
		}
		if err != nil {
			serverErr(w, err)
			return
		}
		writeErr(w, http.StatusGone, "link is no longer available")
		return
	}

	var target string
	if err := tx.QueryRow("SELECT url FROM links WHERE slug = ?", slug).Scan(&target); err != nil {
		serverErr(w, err)
		return
	}
	if _, err := tx.Exec(`INSERT INTO referrers (slug, referrer, clicks) VALUES (?, ?, 1)
		ON CONFLICT(slug, referrer) DO UPDATE SET clicks = clicks + 1`, slug, ref); err != nil {
		serverErr(w, err)
		return
	}
	if err := tx.Commit(); err != nil {
		serverErr(w, err)
		return
	}
	w.Header().Set("Location", target)
	w.WriteHeader(http.StatusFound)
}

// ---------- routing ----------

func root(w http.ResponseWriter, r *http.Request) {
	p := r.URL.Path
	switch {
	case p == "/health":
		if r.Method != http.MethodGet {
			methodNotAllowed(w, http.MethodGet)
			return
		}
		writeJSON(w, http.StatusOK, map[string]string{"status": "ok"})

	case p == "/register":
		if r.Method != http.MethodPost {
			methodNotAllowed(w, http.MethodPost)
			return
		}
		handleRegister(w, r)

	case p == "/login":
		if r.Method != http.MethodPost {
			methodNotAllowed(w, http.MethodPost)
			return
		}
		handleLogin(w, r)

	case p == "/links":
		uid, ok := requireAuth(w, r)
		if !ok {
			return
		}
		switch r.Method {
		case http.MethodGet:
			handleListLinks(w, r, uid)
		case http.MethodPost:
			handleCreateLink(w, r, uid)
		default:
			methodNotAllowed(w, "GET, POST")
		}

	case strings.HasPrefix(p, "/links/"):
		slug, sub, hasSub := strings.Cut(p[len("/links/"):], "/")
		if slug == "" {
			writeErr(w, http.StatusNotFound, "not found")
			return
		}
		if hasSub && sub != "stats" && sub != "page" {
			writeErr(w, http.StatusNotFound, "not found")
			return
		}
		uid, ok := requireAuth(w, r)
		if !ok {
			return
		}
		switch {
		case hasSub && sub == "stats":
			if r.Method != http.MethodGet {
				methodNotAllowed(w, http.MethodGet)
				return
			}
			handleStats(w, uid, slug)
		case hasSub && sub == "page":
			if r.Method != http.MethodGet {
				methodNotAllowed(w, http.MethodGet)
				return
			}
			handlePage(w, uid, slug)
		default:
			switch r.Method {
			case http.MethodGet:
				handleGetLink(w, uid, slug)
			case http.MethodPatch:
				handlePatchLink(w, r, uid, slug)
			case http.MethodDelete:
				handleDeleteLink(w, uid, slug)
			default:
				methodNotAllowed(w, "GET, PATCH, DELETE")
			}
		}

	case strings.HasPrefix(p, "/s/"):
		slug := p[len("/s/"):]
		if slug == "" || strings.Contains(slug, "/") {
			writeErr(w, http.StatusNotFound, "not found")
			return
		}
		if r.Method != http.MethodGet {
			methodNotAllowed(w, http.MethodGet)
			return
		}
		followLink(w, r, slug)

	default:
		writeErr(w, http.StatusNotFound, "not found")
	}
}

// ---------- startup ----------

func openDB(path string) (*sql.DB, error) {
	d, err := sql.Open("sqlite", path)
	if err != nil {
		return nil, err
	}
	// A single connection serializes all access, avoiding SQLITE_BUSY issues.
	d.SetMaxOpenConns(1)
	d.SetMaxIdleConns(1)

	stmts := []string{
		"PRAGMA busy_timeout = 5000",
		"PRAGMA journal_mode = WAL",
		"PRAGMA synchronous = NORMAL",
		"PRAGMA foreign_keys = ON",
		`CREATE TABLE IF NOT EXISTS users (
			id INTEGER PRIMARY KEY,
			username TEXT NOT NULL UNIQUE,
			password_hash TEXT NOT NULL,
			created_at INTEGER NOT NULL
		)`,
		`CREATE TABLE IF NOT EXISTS links (
			id INTEGER PRIMARY KEY,
			slug TEXT NOT NULL UNIQUE,
			user_id INTEGER NOT NULL REFERENCES users(id),
			url TEXT NOT NULL,
			title TEXT NOT NULL DEFAULT '',
			clicks INTEGER NOT NULL DEFAULT 0,
			max_clicks INTEGER,
			created_at INTEGER NOT NULL,
			expires_at INTEGER
		)`,
		`CREATE INDEX IF NOT EXISTS links_user ON links(user_id)`,
		`CREATE TABLE IF NOT EXISTS referrers (
			slug TEXT NOT NULL,
			referrer TEXT NOT NULL,
			clicks INTEGER NOT NULL,
			PRIMARY KEY (slug, referrer)
		)`,
	}
	for _, s := range stmts {
		if _, err := d.Exec(s); err != nil {
			d.Close()
			return nil, fmt.Errorf("init database (%s): %w", strings.Fields(s)[0], err)
		}
	}
	return d, nil
}

func main() {
	if len(os.Args) != 3 {
		fmt.Fprintln(os.Stderr, "usage: service PORT DATADIR")
		os.Exit(2)
	}
	port, dataDir := os.Args[1], os.Args[2]

	if err := os.MkdirAll(dataDir, 0o755); err != nil {
		log.Fatalf("create data dir: %v", err)
	}
	var err error
	db, err = openDB(filepath.Join(dataDir, "service.db"))
	if err != nil {
		log.Fatalf("open database: %v", err)
	}

	ln, err := net.Listen("tcp", net.JoinHostPort("127.0.0.1", port))
	if err != nil {
		log.Fatalf("listen: %v", err)
	}
	srv := &http.Server{
		Handler:           http.HandlerFunc(root),
		ReadHeaderTimeout: 10 * time.Second,
		IdleTimeout:       60 * time.Second,
	}
	log.Fatal(srv.Serve(ln))
}
```