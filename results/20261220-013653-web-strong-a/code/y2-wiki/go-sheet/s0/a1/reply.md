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

// handle runs f in one transaction. Pages (paths under /wiki) answer errors as HTML.
func handle(pattern string, status int, editor bool, f func(c *Req) any) {
	http.HandleFunc(pattern, func(w http.ResponseWriter, r *http.Request) {
		isHTML := strings.HasPrefix(r.URL.Path, "/wiki")
		send := func(code int, v any) {
			w.Header().Set("Content-Type", "application/json")
			w.WriteHeader(code)
			json.MarshalWrite(w, v) // nothing after 204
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