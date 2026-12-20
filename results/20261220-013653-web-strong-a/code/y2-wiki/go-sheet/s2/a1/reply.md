```go
package main

import (
	"bytes"
	"cmp"
	"crypto/subtle"
	"database/sql"
	"database/sql/driver"
	"encoding/json"
	"html/template"
	"io"
	"log"
	"net/http"
	"os"
	"regexp"
	"runtime/debug"
	"slices"
	"strconv"
	"strings"
	"time"
	"unicode/utf8"

	"modernc.org/sqlite"
)

var (
	db        *sql.DB
	editorKey = os.Getenv("EDITOR_KEY")
)

var statements = []string{
	`CREATE TABLE IF NOT EXISTS pages (
		name TEXT PRIMARY KEY,
		title TEXT NOT NULL,
		text TEXT NOT NULL,
		author TEXT NOT NULL,
		tags TEXT NOT NULL,
		version INTEGER NOT NULL,
		updated TEXT NOT NULL,
		locked INTEGER NOT NULL DEFAULT 0)`,
	`CREATE TABLE IF NOT EXISTS revisions (
		name TEXT NOT NULL,
		version INTEGER NOT NULL,
		title TEXT NOT NULL,
		text TEXT NOT NULL,
		author TEXT NOT NULL,
		tags TEXT NOT NULL,
		updated TEXT NOT NULL,
		PRIMARY KEY (name, version))`,
}

var (
	nameRe   = regexp.MustCompile(`^[a-z0-9-]{1,60}$`)
	tagRe    = regexp.MustCompile(`^[a-z0-9-]{1,30}$`)
	linkRe   = regexp.MustCompile(`\[\[([a-z0-9-]{1,60})(?:\|[^\[\]]*)?\]\]`)
	inlineRe = regexp.MustCompile(`\[\[([a-z0-9-]{1,60})(?:\|([^\[\]]*))?\]\]|\[([^\[\]]+)\]\((https?://[^\s()]+)\)|\*\*(.+?)\*\*`)
)

// --- helpers

type apiError struct {
	status  int
	message string
}

func fail(status int, message string) { panic(apiError{status, message}) }

func require(ok bool, status int, message string) {
	if !ok {
		fail(status, message)
	}
}

func check(err error) {
	if err != nil {
		panic(err)
	}
}

func must[T any](v T, err error) T {
	check(err)
	return v
}

func now() string { return time.Now().UTC().Format(time.RFC3339) }

func length(s string, lo, hi int) bool {
	n := utf8.RuneCountInString(s)
	return lo <= n && n <= hi
}

func b2i(b bool) int {
	if b {
		return 1
	}
	return 0
}

type Req struct {
	*http.Request
	*sql.Tx
	body []byte
}

type htmlPage struct {
	t    *template.Template
	data any
}

func sendJSON(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	json.NewEncoder(w).Encode(v)
}

func renderError(w http.ResponseWriter, status int, msg string) {
	var buf bytes.Buffer
	errorTmpl.Execute(&buf, msg)
	w.Header().Set("Content-Security-Policy", "default-src 'none'")
	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	w.WriteHeader(status)
	w.Write(buf.Bytes())
}

// route registers a handler. Each request runs in one transaction; handlers stop by panicking.
func route(pattern string, html bool, f func(c *Req) (int, any)) {
	http.HandleFunc(pattern, func(w http.ResponseWriter, r *http.Request) {
		defer func() {
			e := recover()
			if e == nil {
				return
			}
			status, msg := 500, "internal error"
			if ae, ok := e.(apiError); ok {
				status, msg = ae.status, ae.message
			} else {
				log.Println(pattern, e, string(debug.Stack()))
			}
			if html {
				renderError(w, status, msg)
			} else {
				sendJSON(w, status, map[string]string{"error": msg})
			}
		}()
		body, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 1<<20))
		if err != nil {
			io.CopyN(io.Discard, r.Body, 32<<20)
			fail(413, "body over 1 MB")
		}
		c := &Req{Request: r, body: body}
		c.Tx = must(db.BeginTx(r.Context(), nil))
		defer c.Rollback()
		status, out := f(c)
		check(c.Commit())
		switch v := out.(type) {
		case nil:
			w.WriteHeader(status)
		case htmlPage:
			var buf bytes.Buffer
			check(v.t.Execute(&buf, v.data))
			w.Header().Set("Content-Security-Policy", "default-src 'none'")
			w.Header().Set("Content-Type", "text/html; charset=utf-8")
			w.WriteHeader(status)
			w.Write(buf.Bytes())
		default:
			sendJSON(w, status, v)
		}
	})
}

// fields parses the body as a JSON object; keys are lower-cased.
func (c *Req) fields() map[string]json.RawMessage {
	var raw map[string]json.RawMessage
	require(json.Unmarshal(c.body, &raw) == nil && raw != nil, 400, "invalid JSON or wrong type")
	m := make(map[string]json.RawMessage, len(raw))
	for k, v := range raw {
		m[strings.ToLower(k)] = v
	}
	return m
}

// member decodes an optional member. It reports whether it is there; null or a wrong type gives 400.
func member(m map[string]json.RawMessage, key string, v any) bool {
	raw, ok := m[key]
	if !ok {
		return false
	}
	require(strings.TrimSpace(string(raw)) != "null" && json.Unmarshal(raw, v) == nil, 400, key+": invalid value")
	return true
}

func (c *Req) requireEditor() {
	key := c.Header.Get("X-Editor-Key")
	require(editorKey != "" && subtle.ConstantTimeCompare([]byte(key), []byte(editorKey)) == 1, 403, "editor key required")
}

// collect runs a query and maps every row with scan.
func collect[T any](c *Req, scan func(*sql.Rows) T, query string, args ...any) []T {
	rows := must(c.Query(query, args...))
	defer rows.Close()
	out := []T{}
	for rows.Next() {
		out = append(out, scan(rows))
	}
	check(rows.Err())
	return out
}

func parseTags(s string) []string {
	var tags []string
	check(json.Unmarshal([]byte(s), &tags))
	if tags == nil {
		tags = []string{}
	}
	return tags
}

func normalizeTags(in []string) []string {
	out := []string{}
	for _, t := range in {
		if !slices.Contains(out, t) {
			out = append(out, t)
		}
	}
	slices.Sort(out)
	return out
}

// --- types

type Page struct {
	Name    string   `json:"name"`
	Title   string   `json:"title"`
	Text    string   `json:"text"`
	Author  string   `json:"author"`
	Tags    []string `json:"tags"`
	Version int64    `json:"version"`
	Updated string   `json:"updated"`
	Locked  bool     `json:"locked"`
}

type pageSummary struct {
	Name    string   `json:"name"`
	Title   string   `json:"title"`
	Author  string   `json:"author"`
	Tags    []string `json:"tags"`
	Version int64    `json:"version"`
	Updated string   `json:"updated"`
	Locked  bool     `json:"locked"`
}

type revision struct {
	Version int64    `json:"version"`
	Title   string   `json:"title"`
	Text    string   `json:"text"`
	Author  string   `json:"author"`
	Tags    []string `json:"tags"`
	Updated string   `json:"updated"`
}

type versionItem struct {
	Version int64  `json:"version"`
	Title   string `json:"title"`
	Author  string `json:"author"`
	Updated string `json:"updated"`
}

type pageRef struct {
	Name  string `json:"name"`
	Title string `json:"title"`
}

type tagCount struct {
	Tag   string `json:"tag"`
	Pages int64  `json:"pages"`
}

type wantedItem struct {
	Name  string `json:"name"`
	Pages int64  `json:"pages"`
}

// --- storage

func (c *Req) page(name string) (p Page, ok bool) {
	var tags string
	var locked int64
	err := c.QueryRow(`SELECT name, title, text, author, tags, version, updated, locked FROM pages WHERE name = ?`, name).
		Scan(&p.Name, &p.Title, &p.Text, &p.Author, &tags, &p.Version, &p.Updated, &locked)
	if err == sql.ErrNoRows {
		return p, false
	}
	check(err)
	p.Tags = parseTags(tags)
	p.Locked = locked != 0
	return p, true
}

func (c *Req) revision(name string, version int64) (rev revision, ok bool) {
	var tags string
	err := c.QueryRow(`SELECT version, title, text, author, tags, updated FROM revisions WHERE name = ? AND version = ?`, name, version).
		Scan(&rev.Version, &rev.Title, &rev.Text, &rev.Author, &tags, &rev.Updated)
	if err == sql.ErrNoRows {
		return rev, false
	}
	check(err)
	rev.Tags = parseTags(tags)
	return rev, true
}

// store writes p as the current page and keeps a copy in the history. The lock state stays.
func (c *Req) store(p Page, exists bool) {
	tags := string(must(json.Marshal(p.Tags)))
	if exists {
		must(c.Exec(`UPDATE pages SET title = ?, text = ?, author = ?, tags = ?, version = ?, updated = ? WHERE name = ?`,
			p.Title, p.Text, p.Author, tags, p.Version, p.Updated, p.Name))
	} else {
		must(c.