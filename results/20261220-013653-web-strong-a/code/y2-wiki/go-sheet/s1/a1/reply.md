```go
package main

import (
	"cmp"
	"crypto/subtle"
	"database/sql"
	"database/sql/driver"
	"encoding/json/v2"
	"fmt"
	"html"
	"html/template"
	"io"
	"log"
	"net/http"
	"os"
	"reflect"
	"regexp"
	"runtime/debug"
	"slices"
	"strconv"
	"strings"
	"time"
	"unicode/utf8"

	"modernc.org/sqlite"
)

const schema = `
CREATE TABLE IF NOT EXISTS pages (name TEXT PRIMARY KEY, title TEXT NOT NULL, text TEXT NOT NULL,
	author TEXT NOT NULL, tags TEXT NOT NULL, version INTEGER NOT NULL, updated TEXT NOT NULL,
	locked BOOLEAN NOT NULL DEFAULT FALSE);
CREATE TABLE IF NOT EXISTS versions (name TEXT NOT NULL, version INTEGER NOT NULL, title TEXT NOT NULL,
	text TEXT NOT NULL, author TEXT NOT NULL, tags TEXT NOT NULL, updated TEXT NOT NULL,
	PRIMARY KEY (name, version));`

const tmplText = `{{define "segs"}}{{range .}}{{if .Href}}<a href="{{.Href}}">{{.Text}}</a>{{else if .Bold}}<strong>{{.Text}}</strong>{{else}}{{.Text}}{{end}}{{end}}{{end}}
{{define "page"}}<!doctype html>
<meta charset="utf-8">
<title>{{.Title}}</title>
<h1>{{.Title}}</h1>
<p>By {{.Author}}</p>
<p>Tags: {{range $i, $t := .Tags}}{{if $i}}, {{end}}{{$t}}{{end}}</p>
{{range .Blocks}}{{if .Heading}}<h2>{{template "segs" (index .Lines 0)}}</h2>
{{else}}<p>{{range $i, $l := .Lines}}{{if $i}}<br>{{end}}{{template "segs" $l}}{{end}}</p>
{{end}}{{end}}{{end}}
{{define "search"}}<!doctype html>
<meta charset="utf-8">
<title>Search</title>
<form action="/wiki"><input name="q" value="{{.Q}}"> <button>Search</button></form>
<ul>{{range .Pages}}<li><a href="/wiki/{{.Name}}">{{.Title}}</a></li>{{end}}</ul>
{{end}}`

// --- helpers

type Error struct {
	Status  int    `json:"-"`
	Message string `json:"error"`
}

func require(ok bool, status int, message string) {
	if !ok {
		panic(Error{status, message})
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

func length(s string, lo, hi int) bool {
	n := utf8.RuneCountInString(s)
	return lo <= n && n <= hi
}

func now() string { return time.Now().UTC().Format(time.RFC3339) }

// opt is a field that may be missing (set stays false). null is an error.
type opt[T any] struct {
	set bool
	v   T
}

func (o *opt[T]) UnmarshalJSON(b []byte) error {
	if string(b) == "null" {
		return fmt.Errorf("null is not allowed")
	}
	o.set = true
	return json.Unmarshal(b, &o.v)
}

// List is JSON in a TEXT column.
type List[T any] []T

func (l *List[T]) Scan(v any) error            { return json.Unmarshal([]byte(v.(string)), (*[]T)(l)) }
func (l List[T]) Value() (driver.Value, error) { return string(must(json.Marshal([]T(l)))), nil }

var (
	db        *sql.DB
	editorKey = os.Getenv("EDITOR_KEY")
	nameRe    = regexp.MustCompile(`^[a-z0-9-]{1,60}$`)
	tagRe     = regexp.MustCompile(`^[a-z0-9-]{1,30}$`)
	wikiLink  = regexp.MustCompile(`\[\[([^\[\]|]*)(?:\|([^\[\]]*))?\]\]`)
	inlineRe  = regexp.MustCompile(`\*\*(.+?)\*\*|\[\[([^\[\]|]*)(?:\|([^\[\]]*))?\]\]|\[([^\[\]]*)\]\((https?://[^\s()]+)\)`)
	tmpl      = template.Must(template.New("").Parse(tmplText))
)

type Req struct {
	*http.Request
	*sql.Tx
	body []byte
	code int
}

type htmlOut struct {
	name string
	data any
}

// handle runs f in one transaction. Errors are JSON, or HTML for asHTML routes.
func handle(pattern string, code int, asHTML bool, f func(c *Req) any) {
	http.HandleFunc(pattern, func(w http.ResponseWriter, r *http.Request) {
		defer func() {
			e := recover()
			if err, ok := e.(Error); ok {
				fail(w, err.Status, err.Message, asHTML)
			} else if e != nil {
				log.Println(pattern, e, string(debug.Stack()))
				fail(w, 500, "internal error", asHTML)
			}
		}()
		body, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 1<<20))
		if err != nil {
			io.CopyN(io.Discard, r.Body, 32<<20) // else the client misses the answer
			panic(Error{413, "body over 1 MB"})
		}
		c := &Req{Request: r, body: body, code: code}
		c.Tx = must(db.BeginTx(r.Context(), &sql.TxOptions{ReadOnly: r.Method == http.MethodGet}))
		defer c.Rollback()
		out := f(c)
		check(c.Commit())
		if h, ok := out.(htmlOut); ok {
			w.Header().Set("Content-Security-Policy", "default-src 'none'")
			w.Header().Set("Content-Type", "text/html; charset=utf-8")
			if err := tmpl.ExecuteTemplate(w, h.name, h.data); err != nil {
				log.Println(pattern, err)
			}
			return
		}
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(c.code)
		if c.code != http.StatusNoContent {
			if err := json.MarshalWrite(w, out); err != nil {
				log.Println(pattern, err)
			}
		}
	})
}

func fail(w http.ResponseWriter, status int, msg string, asHTML bool) {
	if asHTML {
		w.Header().Set("Content-Type", "text/html; charset=utf-8")
		w.WriteHeader(status)
		fmt.Fprintf(w, `<!doctype html><meta charset="utf-8"><title>%d</title><h1>%s</h1>`, status, html.EscapeString(msg))
		return
	}
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	json.MarshalWrite(w, Error{Message: msg})
}

// read decodes the body; missing fields keep their zero value.
func (c *Req) read(v any) {
	err := json.Unmarshal(c.body, v, json.MatchCaseInsensitiveNames(true))
	require(err == nil, 400, "invalid JSON or wrong type")
}

func editorOK(c *Req) bool {
	k := c.Header.Get("X-Editor-Key")
	return editorKey != "" && subtle.ConstantTimeCompare([]byte(k), []byte(editorKey)) == 1
}

func requireEditor(c *Req) {
	require(editorOK(c), 403, "editor key needed")
}

// list reads rows into structs, columns in field order.
func list[T any](c *Req, query string, args ...any) []T {
	rows := must(c.Query(query, args...))
	defer rows.Close()
	out := []T{}
	for rows.Next() {
		var item T
		v := reflect.ValueOf(&item).Elem()
		targets := make([]any, v.NumField())
		for i := range targets {
			targets[i] = v.Field(i).Addr().Interface()
		}
		check(rows.Scan(targets...))
		out = append(out, item)
	}
	check(rows.Err())
	return out
}

func one[T any](c *Req, msg, query string, args ...any) T {
	rows := list[T](c, query, args...)
	require(len(rows) > 0, 404, msg)
	return rows[0]
}

// --- types

type Page struct {
	Name    string       `json:"name"`
	Title   string       `json:"title"`
	Text    string       `json:"text"`
	Author  string       `json:"author"`
	Tags    List[string] `json:"tags"`
	Version int64        `json:"version"`
	Updated string       `json:"updated"`
	Locked  bool         `json:"locked"`
}

// Summary is a page without its text.
type Summary struct {
	Name    string       `json:"name"`
	Title   string       `json:"title"`
	Author  string       `json:"author"`
	Tags    List[string] `json:"tags"`
	Version int64        `json:"version"`
	Updated string       `json:"updated"`
	Locked  bool         `json:"locked"`
}

type Revision struct {
	Version int64        `json:"version"`
	Title   string       `json:"title"`
	Text    string       `json:"text"`
	Author  string       `json:"author"`
	Tags    List[string] `json:"tags"`
	Updated string       `json:"updated"`
}

type VersionInfo struct {
	Version int64  `json:"version"`
	Title   string `json:"title"`
	Author  string `json:"author"`
	Updated string `json:"updated"`
}

type TagCount struct {
	Tag   string `json:"tag"`
	Pages int64  `json:"pages"`
}

type Link struct {
	Name  string `json:"name"`
	Title string `json:"title"`
}

type Wanted struct {
	Name  string `json:"name"`
	Pages int64  `json:"pages"`
}

type pageText struct {
	Name  string
	Title string
	Text  string
}

type pageIn struct {
	Title   opt[string]   `json:"title"`
	Text    opt[string]   `json:"text"`
	Author  opt[string]   `json:"author"`
	Tags    opt[[]string] `json:"tags"`
	Version opt[int64]    `json:"version"`
}

const selectPage = `SELECT name, title, text, author, tags, version, updated, locked FROM pages WHERE name = ?`
const selectRevision = `SELECT version, title, text, author, tags, updated FROM versions WHERE name = ? AND version = ?`

func (c *Req) findPage(name string) (Page, bool) {
	rows := list[Page](c, selectPage, name)
	if len(rows) == 0 {
		return Page{}, false
	}
	return rows[0], true
}

func (c *Req) exists(name string) bool {
	var n int64
	check(c.QueryRow("SELECT count(*) FROM pages WHERE name = ?", name).Scan(&n))
	return n > 0
}