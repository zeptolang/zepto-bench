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

// store writes a new version; isNew inserts the page row, otherwise it updates it.
func (c *Req) store(p Page, isNew bool) {
	if isNew {
		must(c.Exec(`INSERT INTO pages (name, title, text, author, tags, version, updated, locked) VALUES (?, ?, ?, ?, ?, ?, ?, FALSE)`,
			p.Name, p.Title, p.Text, p.Author, p.Tags, p.Version, p.Updated))
	} else {
		must(c.Exec(`UPDATE pages SET title = ?, text = ?, author = ?, tags = ?, version = ?, updated = ? WHERE name = ?`,
			p.Title, p.Text, p.Author, p.Tags, p.Version, p.Updated, p.Name))
	}
	must(c.Exec(`INSERT INTO versions (name, version, title, text, author, tags, updated) VALUES (?, ?, ?, ?, ?, ?, ?)`,
		p.Name, p.Version, p.Title, p.Text, p.Author, p.Tags, p.Updated))
}

// tagList validates and normalizes tags: unique, sorted, at most 10.
func tagList(in opt[[]string]) List[string] {
	tags := List[string]{}
	if !in.set {
		return tags
	}
	seen := map[string]bool{}
	for _, t := range in.v {
		require(tagRe.MatchString(t), 400, "tags: 1 to 30 of a-z, 0-9 and hyphen")
		if !seen[t] {
			seen[t] = true
			tags = append(tags, t)
		}
	}
	require(len(tags) <= 10, 400, "tags: up to 10")
	slices.Sort(tags)
	return tags
}

// linkTargets returns the valid page names linked in a text.
func linkTargets(text string) []string {
	var out []string
	for _, m := range wikiLink.FindAllStringSubmatch(text, -1) {
		if nameRe.MatchString(m[1]) {
			out = append(out, m[1])
		}
	}
	return out
}

// --- pages

func putPage(c *Req) any {
	name := c.PathValue("name")
	require(nameRe.MatchString(name), 400, "name: 1 to 60 lower-case letters, digits or hyphens")
	cur, found := c.findPage(name)
	require(!found || !cur.Locked || editorOK(c), 403, "page is locked")
	var in pageIn
	c.read(&in)
	require(in.Title.set && length(in.Title.v, 1, 100), 400, "title: 1 to 100 characters")
	require(in.Text.set && length(in.Text.v, 0, 50000), 400, "text: up to 50000 characters")
	require(in.Author.set && length(in.Author.v, 1, 50), 400, "author: 1 to 50 characters")
	tags := tagList(in.Tags)
	if found {
		require(in.Version.set && in.Version.v == cur.Version, 409, "not the current version")
	}
	p := Page{Name: name, Title: in.Title.v, Text: in.Text.v, Author: in.Author.v, Tags: tags, Version: 1, Updated: now()}
	if found {
		p.Version = cur.Version + 1
		p.Locked = cur.Locked
	} else {
		c.code = http.StatusCreated
	}
	c.store(p, !found)
	return p
}

func getPage(c *Req) any {
	p, ok := c.findPage(c.PathValue("name"))
	require(ok, 404, "page not found")
	return p
}

func listPages(c *Req) any {
	q := c.URL.Query()
	tag, text := q.Get("tag"), q.Get("q")
	require(tag == "" || tagRe.MatchString(tag), 400, "tag: 1 to 30 of a-z, 0-9 and hyphen")
	order := map[string]string{
		"name":     "name",
		"title":    "title, name",
		"-version": "version DESC, name",
	}[cmp.Or(q.Get("sort"), "name")]
	require(order != "", 400, "sort: name, title or -version")
	limit, err := strconv.Atoi(cmp.Or(q.Get("limit"), "20"))
	require(err == nil && limit >= 1 && limit <= 100, 400, "limit: 1 to 100")
	offset, err := strconv.Atoi(cmp.Or(q.Get("offset"), "0"))
	require(err == nil && offset >= 0, 400, "offset: 0 or more")

	const filter = `(? = '' OR EXISTS (SELECT 1 FROM json_each(pages.tags) WHERE value = ?)) AND (contains(title, ?) OR contains(text, ?))`
	args := []any{tag, tag, text, text}
	var total int64
	check(c.QueryRow("SELECT count(*) FROM pages WHERE "+filter, args...).Scan(&total))
	pageArgs := append(args, limit, offset)
	pages := list[Summary](c, "SELECT name, title, author, tags, version, updated, locked FROM pages WHERE "+filter+
		" ORDER BY "+order+" LIMIT ? OFFSET ?", pageArgs...)
	return map[string]any{"total": total, "pages": pages}
}

func deletePage(c *Req) any {
	requireEditor(c)
	name := c.PathValue("name")
	res := must(c.Exec("DELETE FROM pages WHERE name = ?", name))
	n := must(res.RowsAffected())
	require(n > 0, 404, "page not found")
	must(c.Exec("DELETE FROM versions WHERE name = ?", name))
	c.code = http.StatusNoContent
	return nil
}

func lockPage(c *Req) any {
	requireEditor(c)
	var in struct {
		Locked opt[bool] `json:"locked"`
	}
	c.read(&in)
	require(in.Locked.set, 400, "locked: true or false")
	name := c.PathValue("name")
	_, ok := c.findPage(name)
	require(ok, 404, "page not found")
	must(c.Exec("UPDATE pages SET locked = ? WHERE name = ?", in.Locked.v, name))
	p, _ := c.findPage(name)
	return p
}

// --- versions

func listVersions(c *Req) any {
	name := c.PathValue("name")
	require(c.exists(name), 404, "page not found")
	return list[VersionInfo](c, "SELECT version, title, author, updated FROM versions WHERE name = ? ORDER BY version DESC", name)
}

func getVersion(c *Req) any {
	name := c.PathValue("name")
	v, err := strconv.ParseInt(c.PathValue("version"), 10, 64)
	require(err == nil, 404, "version not found")
	return one[Revision](c, "version not found", selectRevision, name, v)
}

func restore(c *Req) any {
	name := c.PathValue("name")
	cur, ok := c.findPage(name)
	require(ok, 404, "page not found")
	require(!cur.Locked || editorOK(c), 403, "page is locked")
	var in struct {
		Version opt[int64]  `json:"version"`
		Author  opt[string] `json:"author"`
	}
	c.read(&in)
	require(in.Version.set && in.Version.v >= 1, 400, "version: a number from 1")
	require(in.Author.set && length(in.Author.v, 1, 50), 400, "author: 1 to 50 characters")
	old := one[Revision](c, "version not found", selectRevision, name, in.Version.v)
	p := Page{
		Name:    name,
		Title:   old.Title,
		Text:    old.Text,
		Author:  in.Author.v,
		Tags:    old.Tags,
		Version: cur.Version + 1,
		Updated: now(),
		Locked:  cur.Locked,
	}
	c.store(p, false)
	return p
}

// --- links

func backlinks(c *Req) any {
	name := c.PathValue("name")
	out := []Link{}
	for _, p := range list[pageText](c, `SELECT name, title, text FROM pages ORDER BY name`) {
		if slices.Contains(linkTargets(p.Text), name) {
			out = append(out, Link{p.Name, p.Title})
		}
	}
	return out
}

func wanted(c *Req) any {
	pages := list[pageText](c, `SELECT name, title, text FROM pages`)
	exists := map[string]bool{}
	for _, p := range pages {
		exists[p.Name] = true
	}
	counts := map[string]int64{}
	for _, p := range pages {
		seen := map[string]bool{}
		for _, t := range linkTargets(p.Text) {
			if !exists[t] && !seen[t] {
				seen[t] = true
				counts[t]++
			}
		}
	}
	out := []Wanted{}
	for n, k := range counts {
		out = append(out, Wanted{n, k})
	}
	slices.SortFunc(out, func(a, b Wanted) int {
		return cmp.Or(cmp.Compare(b.Pages, a.Pages), strings.Compare(a.Name, b.Name))
	})
	return out
}

func listTags(c *Req) any {
	return list[TagCount](c, `SELECT value, count(*) FROM pages, json_each(pages.tags) GROUP BY value ORDER BY count(*) DESC, value`)
}

// --- HTML

type seg struct {
	Text string
	Href string
	Bold bool
}

type block struct {
	Heading bool
	Lines   [][]seg
}

type pageView struct {
	Title  string
	Author string
	Tags   []string
	Blocks []block
}

type searchView struct {
	Q     string
	Pages []Summary
}

// inline renders one line: bold, wiki links and external links.
func inline(s string) []seg {
	var out []seg
	add := func(t string) {
		if t != "" {
			out = append(out, seg{Text: t})
		}
	}
	last := 0
	for _, m := range inlineRe.FindAllStringSubmatchIndex(s, -1) {
		add(s[last:m[0]])
		last = m[1]
		group := func(i int) string {
			if m[2*i] < 0 {
				return ""
			}
			return s[m[2*i]:m[2*i+1]]
		}
		switch {
		case m[2] >= 0:
			out = append(out, seg{Text: group(1), Bold: true})
		case m[4] >= 0:
			target := group(2)
			if !nameRe.MatchString(target) {
				add(s[m[0]:m[1]])
				break
			}
			label := cmp.Or(group(3), target)
			out = append(out, seg{Text: label, Href: "/wiki/" + target})
		default:
			out = append(out, seg{Text: group(4), Href: group(5)})
		}
	}
	add(s[last:])
	return out
}

// render splits a text into blocks: empty lines end paragraphs, "# " starts a heading.
func render(text string) []block {
	var blocks []block
	var para [][]seg
	flush := func() {
		if para != nil {
			blocks = append(blocks, block{Lines: para})
			para = nil
		}
	}
	for _, line := range strings.Split(text, "\n") {
		line = strings.TrimSuffix(line, "\r")
		switch {
		case strings.TrimSpace(line) == "":
			flush()
		case strings.HasPrefix(line, "# "):
			flush()
			blocks = append(blocks, block{Heading: true, Lines: [][]seg{inline(line[2:])}})
		default:
			para = append(para, inline(line))
		}
	}
	flush()
	return blocks
}

func wikiPage(c *Req) any {
	p, ok := c.findPage(c.PathValue("name"))
	require(ok, 404, "page not found")
	return htmlOut{"page", pageView{
		Title:  p.Title,
		Author: p.Author,
		Tags:   []string(p.Tags),
		Blocks: render(p.Text),
	}}
}

func wikiSearch(c *Req) any {
	q := c.URL.Query().Get("q")
	pages := list[Summary](c, `SELECT name, title, author, tags, version, updated, locked FROM pages
		WHERE contains(title, ?) OR contains(text, ?) ORDER BY name`, q, q)
	return htmlOut{"search", searchView{Q: q, Pages: pages}}
}

// --- main

func main() {
	if len(os.Args) != 3 {
		log.Fatal("usage: service PORT DATADIR")
	}
	sqlite.MustRegisterDeterministicScalarFunction("contains", 2, func(_ *sqlite.FunctionContext, a []driver.Value) (driver.Value, error) {
		return strings.Contains(strings.ToLower(a[0].(string)), strings.ToLower(a[1].(string))), nil
	})
	check(os.MkdirAll(os.Args[2], 0o755))
	db = must(sql.Open("sqlite", "file:"+os.Args[2]+"/data.db?_txlock=immediate&_pragma=busy_timeout(20000)"+
		"&_pragma=journal_mode(WAL)&_pragma=synchronous(NORMAL)&_pragma=foreign_keys(1)"))
	db.SetMaxIdleConns(64)
	must(db.Exec(schema))

	handle("/", 404, false, func(c *Req) any { panic(Error{404, "not found"}) })
	handle("GET /health", 200, false, func(c *Req) any { return "ok" })
	handle("GET /api/pages", 200, false, listPages)
	handle("GET /api/pages/{name}", 200, false, getPage)
	handle("PUT /api/pages/{name}", 200, false, putPage)
	handle("DELETE /api/pages/{name}", 204, false, deletePage)
	handle("PUT /api/pages/{name}/lock", 200, false, lockPage)
	handle("GET /api/pages/{name}/versions", 200, false, listVersions)
	handle("GET /api/pages/{name}/versions/{version}", 200, false, getVersion)
	handle("POST /api/pages/{name}/restore", 200, false, restore)
	handle("GET /api/pages/{name}/backlinks", 200, false, backlinks)
	handle("GET /api/tags", 200, false, func(c *Req) any { return listTags(c) })
	handle("GET /api/wanted", 200, false, wanted)
	handle("GET /wiki/{name}", 200, true, wikiPage)
	handle("GET /wiki", 200, true, wikiSearch)

	log.Fatal((&http.Server{Addr: "127.0.0.1:" + os.Args[1], ReadTimeout: time.Minute}).ListenAndServe())
}
```