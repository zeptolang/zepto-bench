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

var pageTmpl = template.Must(template.New("page").Parse(`{{define "span"}}{{if .Break}}<br>{{else if .Bold}}<strong>{{.Text}}</strong>{{else if .Href}}<a href="{{.Href}}">{{.Text}}</a>{{else}}{{.Text}}{{end}}{{end}}<!doctype html>
<meta charset="utf-8">
<title>{{.Page.Title}}</title>
<h1>{{.Page.Title}}</h1>
<p>By {{.Page.Author}}, version {{.Page.Version}}, updated {{.Page.Updated}}</p>
<p>Tags:{{range .Page.Tags}} <span>{{.}}</span>{{else}} none{{end}}</p>
{{range .Blocks}}{{if .Heading}}<h2>{{range .Spans}}{{template "span" .}}{{end}}</h2>{{else}}<p>{{range .Spans}}{{template "span" .}}{{end}}</p>{{end}}
{{end}}`))

var searchTmpl = template.Must(template.New("search").Parse(`<!doctype html>
<meta charset="utf-8">
<title>Wiki</title>
<h1>Wiki</h1>
<form action="/wiki"><input name="q" value="{{.Q}}"> <button>Search</button></form>
<ul>{{range .Pages}}<li><a href="/wiki/{{.Name}}">{{.Title}}</a></li>{{else}}<li>No pages found.</li>{{end}}</ul>`))

var errorTmpl = template.Must(template.New("error").Parse(`<!doctype html>
<meta charset="utf-8">
<title>{{.}}</title>
<h1>{{.}}</h1>`))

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

type span struct {
	Text  string
	Bold  bool
	Href  string
	Break bool
}

type block struct {
	Heading bool
	Spans   []span
}

type pageView struct {
	Page   Page
	Blocks []block
}

type searchView struct {
	Q     string
	Pages []pageRef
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
		must(c.Exec(`INSERT INTO pages (name, title, text, author, tags, version, updated, locked) VALUES (?, ?, ?, ?, ?, ?, ?, 0)`,
			p.Name, p.Title, p.Text, p.Author, tags, p.Version, p.Updated))
	}
	must(c.Exec(`INSERT INTO revisions (name, version, title, text, author, tags, updated) VALUES (?, ?, ?, ?, ?, ?, ?)`,
		p.Name, p.Version, p.Title, p.Text, p.Author, tags, p.Updated))
}

func allPages(c *Req) []Page {
	return collect(c, func(r *sql.Rows) Page {
		var p Page
		var tags string
		check(r.Scan(&p.Name, &p.Title, &p.Text, &tags))
		p.Tags = parseTags(tags)
		return p
	}, "SELECT name, title, text, tags FROM pages ORDER BY name")
}

func scanSummary(r *sql.Rows) pageSummary {
	var s pageSummary
	var tags string
	var locked int64
	check(r.Scan(&s.Name, &s.Title, &s.Author, &tags, &s.Version, &s.Updated, &locked))
	s.Tags = parseTags(tags)
	s.Locked = locked != 0
	return s
}

// --- links

func linkTargets(text string) []string {
	var out []string
	for _, m := range linkRe.FindAllStringSubmatch(text, -1) {
		out = append(out, m[1])
	}
	return out
}

func inlineSpans(line string) []span {
	var spans []span
	last := 0
	for _, m := range inlineRe.FindAllStringSubmatchIndex(line, -1) {
		if m[0] > last {
			spans = append(spans, span{Text: line[last:m[0]]})
		}
		switch {
		case m[2] >= 0:
			name := line[m[2]:m[3]]
			text := name
			if m[4] >= 0 && m[5] > m[4] {
				text = line[m[4]:m[5]]
			}
			spans = append(spans, span{Text: text, Href: "/wiki/" + name})
		case m[6] >= 0:
			spans = append(spans, span{Text: line[m[6]:m[7]], Href: line[m[8]:m[9]]})
		default:
			spans = append(spans, span{Text: line[m[10]:m[11]], Bold: true})
		}
		last = m[1]
	}
	if last < len(line) {
		spans = append(spans, span{Text: line[last:]})
	}
	return spans
}

func renderBlocks(text string) []block {
	var blocks []block
	var para *block
	flush := func() {
		if para != nil {
			blocks = append(blocks, *para)
			para = nil
		}
	}
	for _, line := range strings.Split(strings.ReplaceAll(text, "\r\n", "\n"), "\n") {
		switch {
		case strings.TrimSpace(line) == "":
			flush()
		case strings.HasPrefix(line, "# "):
			flush()
			blocks = append(blocks, block{Heading: true, Spans: inlineSpans(line[2:])})
		default:
			if para == nil {
				para = &block{}
			} else {
				para.Spans = append(para.Spans, span{Break: true})
			}
			para.Spans = append(para.Spans, inlineSpans(line)...)
		}
	}
	flush()
	return blocks
}

// --- API handlers

func listPages(c *Req) (int, any) {
	q := c.URL.Query()
	sortBy := cmp.Or(q.Get("sort"), "name")
	order, ok := map[string]string{
		"name":     "name",
		"title":    "title, name",
		"-version": "version DESC, name",
	}[sortBy]
	require(ok, 400, "sort: name, title or -version")
	limit, offset := 20, 0
	if s := q.Get("limit"); s != "" {
		n, err := strconv.Atoi(s)
		require(err == nil && n >= 1 && n <= 100, 400, "limit: 1 to 100")
		limit = n
	}
	if s := q.Get("offset"); s != "" {
		n, err := strconv.Atoi(s)
		require(err == nil && n >= 0, 400, "offset: 0 or more")
		offset = n
	}
	tag, text := q.Get("tag"), q.Get("q")
	where := `(? = '' OR EXISTS (SELECT 1 FROM json_each(pages.tags) WHERE value = ?)) AND (contains(title, ?) OR contains(text, ?))`
	args := []any{tag, tag, text, text}
	var total int64
	check(c.QueryRow("SELECT count(*) FROM pages WHERE "+where, args...).Scan(&total))
	items := collect(c, scanSummary,
		"SELECT name, title, author, tags, version, updated, locked FROM pages WHERE "+where+" ORDER BY "+order+" LIMIT ? OFFSET ?",
		append(args, limit, offset)...)
	return 200, map[string]any{"total": total, "pages": items}
}

func getPage(c *Req) (int, any) {
	p, ok := c.page(c.PathValue("name"))
	require(ok, 404, "page not found")
	return 200, p
}

func putPage(c *Req) (int, any) {
	name := c.PathValue("name")
	require(nameRe.MatchString(name), 400, "page name: 1 to 60 lower-case letters, digits and hyphens")
	cur, exists := c.page(name)
	if exists && cur.Locked {
		c.requireEditor()
	}
	m := c.fields()
	var title, text, author string
	var tags []string
	var version int64
	require(member(m, "title", &title) && length(title, 1, 100), 400, "title: 1 to 100 characters")
	require(member(m, "text", &text) && length(text, 0, 50000), 400, "text: up to 50000 characters")
	require(member(m, "author", &author) && length(author, 1, 50), 400, "author: 1 to 50 characters")
	member(m, "tags", &tags)
	require(len(tags) <= 10, 400, "tags: up to 10")
	for _, t := range tags {
		require(tagRe.MatchString(t), 400, "tags: 1 to 30 lower-case letters, digits and hyphens")
	}
	hasVersion := member(m, "version", &version)

	p := Page{Name: name, Title: title, Text: text, Author: author, Tags: normalizeTags(tags), Updated: now()}
	if !exists {
		p.Version = 1
		c.store(p, false)
		return 201, p
	}
	require(hasVersion && version == cur.Version, 409, "version conflict: the page has changed, reload it")
	p.Version = cur.Version + 1
	p.Locked = cur.Locked
	c.store(p, true)
	return 200, p
}

func deletePage(c *Req) (int, any) {
	c.requireEditor()
	name := c.PathValue("name")
	_, ok := c.page(name)
	require(ok, 404, "page not found")
	must(c.Exec(`DELETE FROM revisions WHERE name = ?`, name))
	must(c.Exec(`DELETE FROM pages WHERE name = ?`, name))
	return 204, nil
}

func setLock(c *Req) (int, any) {
	c.requireEditor()
	name := c.PathValue("name")
	p, ok := c.page(name)
	require(ok, 404, "page not found")
	var locked bool
	require(member(c.fields(), "locked", &locked), 400, "locked: true or false")
	must(c.Exec(`UPDATE pages SET locked = ? WHERE name = ?`, b2i(locked), name))
	p.Locked = locked
	return 200, p
}

func listVersions(c *Req) (int, any) {
	_, ok := c.page(c.PathValue("name"))
	require(ok, 404, "page not found")
	items := collect(c, func(r *sql.Rows) versionItem {
		var v versionItem
		check(r.Scan(&v.Version, &v.Title, &v.Author, &v.Updated))
		return v
	}, `SELECT version, title, author, updated FROM revisions WHERE name = ? ORDER BY version DESC`, c.PathValue("name"))
	return 200, items
}

func getVersion(c *Req) (int, any) {
	name := c.PathValue("name")
	_, ok := c.page(name)
	require(ok, 404, "page not found")
	n, err := strconv.ParseInt(c.PathValue("version"), 10, 64)
	require(err == nil, 404, "version not found")
	rev, ok := c.revision(name, n)
	require(ok, 404, "version not found")
	return 200, rev
}

func restore(c *Req) (int, any) {
	name := c.PathValue("name")
	cur, ok := c.page(name)
	require(ok, 404, "page not found")
	if cur.Locked {
		c.requireEditor()
	}
	m := c.fields()
	var version int64
	var author string
	require(member(m, "version", &version), 400, "version: a number")
	require(member(m, "author", &author) && length(author, 1, 50), 400, "author: 1 to 50 characters")
	rev, ok := c.revision(name, version)
	require(ok, 404, "version not found")
	p := Page{
		Name:    name,
		Title:   rev.Title,
		Text:    rev.Text,
		Author:  author,
		Tags:    rev.Tags,
		Version: cur.Version + 1,
		Updated: now(),
		Locked:  cur.Locked,
	}
	c.store(p, true)
	return 200, p
}

func backlinks(c *Req) (int, any) {
	target := c.PathValue("name")
	out := []pageRef{}
	for _, p := range allPages(c) {
		if slices.Contains(linkTargets(p.Text), target) {
			out = append(out, pageRef{Name: p.Name, Title: p.Title})
		}
	}
	return 200, out
}

func wanted(c *Req) (int, any) {
	pages := allPages(c)
	exists := map[string]bool{}
	for _, p := range pages {
		exists[p.Name] = true
	}
	count := map[string]int64{}
	for _, p := range pages {
		seen := map[string]bool{}
		for _, t := range linkTargets(p.Text) {
			if !exists[t] && !seen[t] {
				seen[t] = true
				count[t]++
			}
		}
	}
	out := []wantedItem{}
	for n, k := range count {
		out = append(out, wantedItem{Name: n, Pages: k})
	}
	slices.SortFunc(out, func(a, b wantedItem) int {
		if a.Pages != b.Pages {
			return cmp.Compare(b.Pages, a.Pages)
		}
		return strings.Compare(a.Name, b.Name)
	})
	return 200, out
}

func listTags(c *Req) (int, any) {
	out := collect(c, func(r *sql.Rows) tagCount {
		var t tagCount
		check(r.Scan(&t.Tag, &t.Pages))
		return t
	}, `SELECT j.value, count(*) FROM pages, json_each(pages.tags) AS j GROUP BY j.value ORDER BY count(*) DESC, j.value`)
	return 200, out
}

// --- HTML handlers

func wikiPage(c *Req) (int, any) {
	p, ok := c.page(c.PathValue("name"))
	require(ok, 404, "page not found")
	return 200, htmlPage{pageTmpl, pageView{Page: p, Blocks: renderBlocks(p.Text)}}
}

func wikiSearch(c *Req) (int, any) {
	q := c.URL.Query().Get("q")
	pages := collect(c, func(r *sql.Rows) pageRef {
		var p pageRef
		check(r.Scan(&p.Name, &p.Title))
		return p
	}, "SELECT name, title FROM pages WHERE contains(title, ?) OR contains(text, ?) ORDER BY name", q, q)
	return 200, htmlPage{searchTmpl, searchView{Q: q, Pages: pages}}
}

func main() {
	if len(os.Args) != 3 {
		log.Fatal("usage: service PORT DATADIR")
	}
	sqlite.MustRegisterDeterministicScalarFunction("contains", 2, func(_ *sqlite.FunctionContext, a []driver.Value) (driver.Value, error) {
		return strings.Contains(strings.ToLower(a[0].(string)), strings.ToLower(a[1].(string))), nil
	})
	if err := os.MkdirAll(os.Args[2], 0o755); err != nil {
		log.Fatal(err)
	}
	var err error
	db, err = sql.Open("sqlite", "file:"+os.Args[2]+"/wiki.db?_txlock=immediate&_pragma=busy_timeout(20000)&_pragma=journal_mode(WAL)&_pragma=synchronous(NORMAL)&_pragma=foreign_keys(1)")
	if err != nil {
		log.Fatal(err)
	}
	for _, s := range statements {
		if _, err := db.Exec(s); err != nil {
			log.Fatal(err)
		}
	}

	route("/", false, func(c *Req) (int, any) { panic(apiError{404, "not found"}) })
	route("GET /health", false, func(c *Req) (int, any) { return 200, map[string]string{"status": "ok"} })
	route("GET /api/pages", false, listPages)
	route("GET /api/pages/{name}", false, getPage)
	route("PUT /api/pages/{name}", false, putPage)
	route("DELETE /api/pages/{name}", false, deletePage)
	route("PUT /api/pages/{name}/lock", false, setLock)
	route("GET /api/pages/{name}/versions", false, listVersions)
	route("GET /api/pages/{name}/versions/{version}", false, getVersion)
	route("POST /api/pages/{name}/restore", false, restore)
	route("GET /api/pages/{name}/backlinks", false, backlinks)
	route("GET /api/tags", false, listTags)
	route("GET /api/wanted", false, wanted)
	route("GET /wiki/{name}", true, wikiPage)
	route("GET /wiki", true, wikiSearch)

	log.Fatal((&http.Server{Addr: "127.0.0.1:" + os.Args[1], ReadTimeout: time.Minute}).ListenAndServe())
}
```