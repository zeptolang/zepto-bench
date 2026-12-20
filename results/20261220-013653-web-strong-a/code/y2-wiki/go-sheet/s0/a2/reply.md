```go
package main

import (
	"bytes"
	"cmp"
	"crypto/subtle"
	"database/sql"
	"database/sql/driver"
	"encoding/json/v2"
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
CREATE TABLE IF NOT EXISTS versions (page TEXT REFERENCES pages ON DELETE CASCADE, version INTEGER NOT NULL,
	title TEXT NOT NULL, text TEXT NOT NULL, author TEXT NOT NULL, tags TEXT NOT NULL, updated TEXT NOT NULL,
	PRIMARY KEY (page, version));
CREATE TABLE IF NOT EXISTS links (from_page TEXT REFERENCES pages ON DELETE CASCADE, to_page TEXT NOT NULL,
	PRIMARY KEY (from_page, to_page));
CREATE INDEX IF NOT EXISTS links_to ON links (to_page);`

var (
	nameRe   = regexp.MustCompile(`^[a-z0-9-]{1,60}$`)
	tagRe    = regexp.MustCompile(`^[a-z0-9-]{1,30}$`)
	linkRe   = regexp.MustCompile(`\[\[([a-z0-9-]{1,60})(?:\|[^\]\n]+)?\]\]`)
	inlineRe = regexp.MustCompile(`\[\[([a-z0-9-]{1,60})(?:\|([^\]\n]+))?\]\]|\[([^\]\n]+)\]\((https?://[^\s)]+)\)|\*\*([^*\n]+)\*\*`)
)

const selectPage = `SELECT name, title, text, author, tags, version, updated, locked FROM pages `
const selectSummaries = `SELECT name, title, author, tags, version, updated, locked FROM pages `

// pageFilter takes the tag twice and the search text twice.
const pageFilter = `(? = '' OR EXISTS (SELECT 1 FROM json_each(pages.tags) WHERE value = ?)) AND (contains(title, ?) OR contains(text, ?))`

var sorts = map[string]string{"name": "name", "title": "title, name", "-version": "version DESC, name"}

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

type Req struct {
	*http.Request
	*sql.Tx
	Body   []byte
	Editor bool // the request carries the right X-Editor-Key
	Code   int  // status of the answer
}

type HTMLView struct {
	T    *template.Template
	Data any
}

var (
	db        *sql.DB
	editorKey = os.Getenv("EDITOR_KEY")
)

var errPage = template.Must(template.New("error").Parse(`<!doctype html><meta charset="utf-8"><title>{{.}}</title><h1>{{.}}</h1>`))

// handle runs f in one transaction. Pages under /wiki answer errors as HTML.
func handle(pattern string, status int, editor bool, f func(c *Req) any) {
	http.HandleFunc(pattern, func(w http.ResponseWriter, r *http.Request) {
		isHTML := strings.HasPrefix(r.URL.Path, "/wiki")
		send := func(code int, v any) {
			w.Header().Set("Content-Type", "application/json")
			w.WriteHeader(code)
			json.MarshalWrite(w, v)
		}
		defer func() {
			e := recover()
			if e == nil {
				return
			}
			err, ok := e.(Error)
			if !ok {
				log.Println(pattern, e, string(debug.Stack()))
				err = Error{500, "internal error"}
			}
			if isHTML {
				w.Header().Set("Content-Type", "text/html; charset=utf-8")
				w.WriteHeader(err.Status)
				errPage.Execute(w, err.Message)
				return
			}
			send(err.Status, err)
		}()
		body, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 1<<20))
		if err != nil {
			io.CopyN(io.Discard, r.Body, 32<<20) // else the client misses the answer
			panic(Error{413, "body over 1 MB"})
		}
		c := &Req{Request: r, Body: body, Code: status}
		c.Editor = editorKey != "" && subtle.ConstantTimeCompare([]byte(r.Header.Get("X-Editor-Key")), []byte(editorKey)) == 1
		require(c.Editor || !editor, 403, "editor key required")
		c.Tx = must(db.BeginTx(r.Context(), &sql.TxOptions{ReadOnly: r.Method == http.MethodGet}))
		defer c.Rollback()
		out := f(c)
		check(c.Commit())
		if view, ok := out.(HTMLView); ok {
			var buf bytes.Buffer
			check(view.T.Execute(&buf, view.Data))
			w.Header().Set("Content-Security-Policy", "default-src 'none'")
			w.Header().Set("Content-Type", "text/html; charset=utf-8")
			w.Write(buf.Bytes())
			return
		}
		if c.Code == 204 {
			w.WriteHeader(204)
			return
		}
		send(c.Code, out)
	})
}

// read decodes the body into v. It returns which keys are present and non-null.
// A listed key that is null gives 400.
func (c *Req) read(v any, keys ...string) map[string]bool {
	err := json.Unmarshal(c.Body, v, json.MatchCaseInsensitiveNames(true))
	require(err == nil, 400, "invalid JSON or wrong type")
	var raw map[string]any
	require(json.Unmarshal(c.Body, &raw) == nil, 400, "invalid JSON")
	has := map[string]bool{}
	for k, val := range raw {
		k = strings.ToLower(k)
		require(val != nil || !slices.Contains(keys, k), 400, k+" must not be null")
		has[k] = val != nil
	}
	return has
}

// list reads rows into structs, columns in field order.
func list[T any](c *Req, query string, args ...any) (out []T) {
	out = []T{}
	rows := must(c.Query(query, args...))
	defer rows.Close()
	for rows.Next() {
		var item T
		var targets []any
		for _, field := range reflect.ValueOf(&item).Elem().Fields() {
			targets = append(targets, field.Addr().Interface())
		}
		check(rows.Scan(targets...))
		out = append(out, item)
	}
	check(rows.Err())
	return out
}

func one[T any](c *Req, query string, args ...any) T {
	rows := list[T](c, query, args...)
	require(len(rows) > 0, 404, "not found")
	return rows[0]
}

// List is JSON in a TEXT column.
type List[T any] []T

func (l *List[T]) Scan(v any) error            { return json.Unmarshal([]byte(v.(string)), (*[]T)(l)) }
func (l List[T]) Value() (driver.Value, error) { return string(must(json.Marshal([]T(l)))), nil }

func length(s string, lo, hi int) bool {
	n := utf8.RuneCountInString(s)
	return lo <= n && n <= hi
}

func init() {
	sqlite.MustRegisterDeterministicScalarFunction("contains", 2, func(_ *sqlite.FunctionContext, a []driver.Value) (driver.Value, error) {
		return strings.Contains(strings.ToLower(a[0].(string)), strings.ToLower(a[1].(string))), nil
	})
}

// --- data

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

type PageSummary struct {
	Name    string       `json:"name"`
	Title   string       `json:"title"`
	Author  string       `json:"author"`
	Tags    List[string] `json:"tags"`
	Version int64        `json:"version"`
	Updated string       `json:"updated"`
	Locked  bool         `json:"locked"`
}

type PageList struct {
	Total int64         `json:"total"`
	Pages []PageSummary `json:"pages"`
}

type VersionItem struct {
	Version int64  `json:"version"`
	Title   string `json:"title"`
	Author  string `json:"author"`
	Updated string `json:"updated"`
}

type VersionDetail struct {
	Version int64        `json:"version"`
	Title   string       `json:"title"`
	Text    string       `json:"text"`
	Author  string       `json:"author"`
	Tags    List[string] `json:"tags"`
	Updated string       `json:"updated"`
}

type Backlink struct {
	Name  string `json:"name"`
	Title string `json:"title"`
}

type Wanted struct {
	Name  string `json:"name"`
	Pages int64  `json:"pages"`
}

type TagCount struct {
	Tag   string `json:"tag"`
	Pages int64  `json:"pages"`
}

type Block struct {
	Heading bool
	Inlines []Inline
}

type Inline struct {
	Kind, Text, URL string
}

// --- storage helpers

func (c *Req) find(name string) (Page, bool) {
	rows := list[Page](c, selectPage+"WHERE name = ?", name)
	if len(rows) == 0 {
		return Page{}, false
	}
	return rows[0], true
}

func (c *Req) page(name string) Page {
	return one[Page](c, selectPage+"WHERE name = ?", name)
}

// links returns the distinct page names linked in text.
func links(text string) []string {
	var out []string
	for _, m := range linkRe.FindAllStringSubmatch(text, -1) {
		if !slices.Contains(out, m[1]) {
			out = append(out, m[1])
		}
	}
	return out
}

// store writes a new version of a page (old == nil creates it) and keeps the links.
func (c *Req) store(name string, old *Page, title, text, author string, tags List[string]) Page {
	now := time.Now().UTC().Format(time.RFC3339)
	version := int64(1)
	if old == nil {
		_, err := c.Exec("INSERT INTO pages (name, title, text, author, tags, version, updated) VALUES (?, ?, ?, ?, ?, ?, ?)",
			name, title, text, author, tags, version, now)
		check(err)
	} else {
		version = old.Version + 1
		_, err := c.Exec("UPDATE pages SET title = ?, text = ?, author = ?, tags = ?, version = ?, updated = ? WHERE name = ?",
			title, text, author, tags, version, now, name)
		check(err)
	}
	_, err := c.Exec("INSERT INTO versions (page, version, title, text, author, tags, updated) VALUES (?, ?, ?, ?, ?, ?, ?)",
		name, version, title, text, author, tags, now)
	check(err)
	_, err = c.Exec("DELETE FROM links WHERE from_page = ?", name)
	check(err)
	for _, target := range links(text) {
		_, err = c.Exec("INSERT INTO links (from_page, to_page) VALUES (?, ?)", name, target)
		check(err)
	}
	return c.page(name)
}

func tagsOf(names []string) List[string] {
	tags := List[string]{}
	for _, t := range names {
		require(tagRe.MatchString(t), 400, "tag: 1 to 30 lower-case letters, digits or hyphens")
		if !slices.Contains(tags, t) {
			tags = append(tags, t)
		}
	}
	slices.Sort(tags)
	return tags
}

// --- rendering

// inline splits one line into plain text, bold, page links and external links.
func inline(s string) []Inline {
	var out []Inline
	last := 0
	for _, m := range inlineRe.FindAllStringSubmatchIndex(s, -1) {
		if m[0] > last {
			out = append(out, Inline{Kind: "text", Text: s[last:m[0]]})
		}
		switch {
		case m[2] >= 0:
			name := s[m[2]:m[3]]
			label := name
			if m[4] >= 0 {
				label = s[m[4]:m[5]]
			}
			out = append(out, Inline{Kind: "link", Text: label, URL: name})
		case m[6] >= 0:
			out = append(out, Inline{Kind: "ext", Text: s[m[6]:m[7]], URL: s[m[8]:m[9]]})
		default:
			out = append(out, Inline{Kind: "bold", Text: s[m[10]:m[11]]})
		}
		last = m[1]
	}
	if last < len(s) {
		out = append(out, Inline{Kind: "text", Text: s[last:]})
	}
	return out
}

// render turns text into blocks: empty lines end paragraphs, "# " starts a heading.
func render(text string) []Block {
	var blocks []Block
	var cur []Inline
	inPara := false
	flush := func() {
		if inPara {
			blocks = append(blocks, Block{Inlines: cur})
			cur = nil
			inPara = false
		}
	}
	for _, line := range strings.Split(text, "\n") {
		line = strings.TrimSuffix(line, "\r")
		switch {
		case strings.TrimSpace(line) == "":
			flush()
		case strings.HasPrefix(line, "# "):
			flush()
			blocks = append(blocks, Block{Heading: true, Inlines: inline(line[2:])})
		default:
			if inPara {
				cur = append(cur, Inline{Kind: "br"})
			}
			cur = append(cur, inline(line)...)
			inPara = true
		}
	}
	flush()
	return blocks
}

var pageTmpl = template.Must(template.New("page").Parse(`<!doctype html><meta charset="utf-8"><title>{{.Title}}</title>
<h1>{{.Title}}</h1>
<p>By {{.Author}}{{if .Tags}} Tags: {{range $i, $t := .Tags}}{{if $i}}, {{end}}{{$t}}{{end}}{{end}}</p>
{{range .Blocks}}{{if .Heading}}<h2>{{template "inline" .Inlines}}</h2>{{else}}<p>{{template "inline" .Inlines}}</p>
{{end}}{{end}}
{{define "inline"}}{{range .}}{{if eq .Kind "br"}}<br>{{else if eq .Kind "bold"}}<strong>{{.Text}}</strong>{{else if eq .Kind "link"}}<a href="/wiki/{{.URL}}">{{.Text}}</a>{{else if eq .Kind "ext"}}<a href="{{.URL}}">{{.Text}}</a>{{else}}{{.Text}}{{end}}{{end}}{{end}}`))

var indexTmpl = template.Must(template.New("index").Parse(`<!doctype html><meta charset="utf-8"><title>Wiki</title>
<h1>Wiki</h1>
<form action="/wiki"><input type="search" name="q" value="{{.Q}}"><button>Search</button></form>
<ul>{{range .Pages}}<li><a href="/wiki/{{.Name}}">{{.Title}}</a></li>{{end}}</ul>`))

// --- endpoints

func listPages(c *Req) any {
	q := c.URL.Query()
	tag, text := q.Get("tag"), q.Get("q")
	require(tag == "" || tagRe.MatchString(tag), 400, "tag: 1 to 30 lower-case letters, digits or hyphens")
	order := sorts[cmp.Or(q.Get("sort"), "name")]
	require(order != "", 400, "sort: name, title or -version")
	limit, err1 := strconv.Atoi(cmp.Or(q.Get("limit"), "20"))
	offset, err2 := strconv.Atoi(cmp.Or(q.Get("offset"), "0"))
	require(err1 == nil && limit >= 1 && limit <= 100, 400, "limit: 1 to 100")
	require(err2 == nil && offset >= 0, 400, "offset: 0 or more")
	args := []any{tag, tag, text, text}
	var total int64
	check(c.QueryRow("SELECT count(*) FROM pages WHERE "+pageFilter, args...).Scan(&total))
	pages := list[PageSummary](c, selectSummaries+"WHERE "+pageFilter+" ORDER BY "+order+" LIMIT ? OFFSET ?",
		append(args, limit, offset)...)
	return PageList{total, pages}
}

func getPage(c *Req) any {
	return c.page(c.PathValue("name"))
}

func putPage(c *Req) any {
	name := c.PathValue("name")
	require(nameRe.MatchString(name), 400, "name: 1 to 60 lower-case letters, digits or hyphens")
	var in struct {
		Title, Text, Author string
		Tags                List[string]
		Version             int64
	}
	has := c.read(&in, "title", "text", "author", "tags", "version")
	require(has["title"] && length(in.Title, 1, 100), 400, "title: 1 to 100 characters")
	require(has["text"] && length(in.Text, 0, 50000), 400, "text: up to 50,000 characters")
	require(has["author"] && length(in.Author, 1, 50), 400, "author: 1 to 50 characters")
	require(len(in.Tags) <= 10, 400, "tags: up to 10")
	tags := tagsOf(in.Tags)
	old, exists := c.find(name)
	if !exists {
		c.Code = 201
		return c.store(name, nil, in.Title, in.Text, in.Author, tags)
	}
	require(!old.Locked || c.Editor, 403, "page is locked")
	require(has["version"] && in.Version == old.Version, 409, "version is not the current one")
	c.Code = 200
	return c.store(name, &old, in.Title, in.Text, in.Author, tags)
}

func deletePage(c *Req) any {
	res := must(c.Exec("DELETE FROM pages WHERE name = ?", c.PathValue("name")))
	n := must(res.RowsAffected())
	require(n > 0, 404, "not found")
	c.Code = 204
	return nil
}

func setLock(c *Req) any {
	var in struct{ Locked bool }
	has := c.read(&in, "locked")
	require(has["locked"], 400, "locked: true or false")
	name := c.PathValue("name")
	c.page(name)
	_, err := c.Exec("UPDATE pages SET locked = ? WHERE name = ?", in.Locked, name)
	check(err)
	return c.page(name)
}

func listVersions(c *Req) any {
	rows := list[VersionItem](c, "SELECT version, title, author, updated FROM versions WHERE page = ? ORDER BY version DESC", c.PathValue("name"))
	require(len(rows) > 0, 404, "not found")
	return rows
}

func getVersion(c *Req) any {
	v, _ := strconv.ParseInt(c.PathValue("version"), 10, 64)
	return one[VersionDetail](c, "SELECT version, title, text, author, tags, updated FROM versions WHERE page = ? AND version = ?", c.PathValue("name"), v)
}

func restore(c *Req) any {
	var in struct {
		Version int64
		Author  string
	}
	has := c.read(&in, "version", "author")
	require(has["version"] && has["author"] && length(in.Author, 1, 50), 400, "version and author required; author: 1 to 50 characters")
	name := c.PathValue("name")
	cur, exists := c.find(name)
	require(exists, 404, "not found")
	require(!cur.Locked || c.Editor, 403, "page is locked")
	old := one[VersionDetail](c, "SELECT version, title, text, author, tags, updated FROM versions WHERE page = ? AND version = ?", name, in.Version)
	return c.store(name, &cur, old.Title, old.Text, in.Author, old.Tags)
}

func backlinks(c *Req) any {
	return list[Backlink](c, "SELECT p.name, p.title FROM links l JOIN pages p ON p.name = l.from_page WHERE l.to_page = ? ORDER BY p.name", c.PathValue("name"))
}

func wantedPages(c *Req) any {
	return list[Wanted](c, "SELECT to_page, count(*) FROM links WHERE to_page NOT IN (SELECT name FROM pages) GROUP BY to_page ORDER BY count(*) DESC, to_page")
}

func tagList(c *Req) any {
	return list[TagCount](c, "SELECT j.value, count(*) FROM pages, json_each(pages.tags) AS j GROUP BY j.value ORDER BY count(*) DESC, j.value")
}

func wikiPage(c *Req) any {
	p := c.page(c.PathValue("name"))
	return HTMLView{T: pageTmpl, Data: struct {
		Title, Author string
		Tags          List[string]
		Blocks        []Block
	}{p.Title, p.Author, p.Tags, render(p.Text)}}
}

func wikiIndex(c *Req) any {
	q := c.URL.Query().Get("q")
	pages := list[PageSummary](c, selectSummaries+"WHERE contains(title, ?) OR contains(text, ?) ORDER BY name", q, q)
	return HTMLView{T: indexTmpl, Data: struct {
		Q     string
		Pages []PageSummary
	}{q, pages}}
}

func main() {
	if len(os.Args) != 3 {
		log.Fatal("usage: service PORT DATADIR")
	}
	check(os.MkdirAll(os.Args[2], 0o755))
	db = must(sql.Open("sqlite", "file:"+os.Args[2]+"/wiki.db?_txlock=immediate&_pragma=busy_timeout(20000)"+
		"&_pragma=journal_mode(WAL)&_pragma=synchronous(NORMAL)&_pragma=foreign_keys(1)"))
	db.SetMaxIdleConns(64)
	must(db.Exec(schema))

	handle("/", 404, false, func(c *Req) any { panic(Error{404, "not found"}) })
	handle("GET /health", 200, false, func(c *Req) any { return "ok" })
	handle("GET /api/pages", 200, false, listPages)
	handle("GET /api/pages/{name}", 200, false, getPage)
	handle("PUT /api/pages/{name}", 200, false, putPage)
	handle("DELETE /api/pages/{name}", 204, true, deletePage)
	handle("PUT /api/pages/{name}/lock", 200, true, setLock)
	handle("GET /api/pages/{name}/versions", 200, false, listVersions)
	handle("GET /api/pages/{name}/versions/{version}", 200, false, getVersion)
	handle("POST /api/pages/{name}/restore", 200, false, restore)
	handle("GET /api/pages/{name}/backlinks", 200, false, backlinks)
	handle("GET /api/wanted", 200, false, wantedPages)
	handle("GET /api/tags", 200, false, tagList)
	handle("GET /wiki/{name}", 200, false, wikiPage)
	handle("GET /wiki", 200, false, wikiIndex)

	log.Fatal((&http.Server{Addr: "127.0.0.1:" + os.Args[1], ReadTimeout: time.Minute}).ListenAndServe())
}
```