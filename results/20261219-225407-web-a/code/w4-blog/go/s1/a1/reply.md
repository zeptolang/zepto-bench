```go
package main

import (
	"crypto/subtle"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"time"
	"unicode/utf8"

	_ "modernc.org/sqlite"
)

const maxBodyBytes = 1000000

var (
	db            *sql.DB
	adminPassword string
)

type Post struct {
	ID        int64
	Title     string
	Author    string
	Text      string
	Website   *string
	Email     *string
	CreatedAt int64
}

type Comment struct {
	ID        int64
	PostID    int64
	Author    string
	Text      string
	Website   *string
	Email     *string
	CreatedAt int64
}

type postQuery struct {
	author  *string
	q       *string
	sortCol string
	order   string
	limit   int
	offset  int
}

func main() {
	if len(os.Args) != 3 {
		fmt.Fprintln(os.Stderr, "usage: service PORT DATADIR")
		os.Exit(2)
	}
	port, dataDir := os.Args[1], os.Args[2]
	adminPassword = os.Getenv("ADMIN_PASSWORD")

	if err := os.MkdirAll(dataDir, 0o755); err != nil {
		log.Fatalf("data dir: %v", err)
	}
	dbPath, err := filepath.Abs(filepath.Join(dataDir, "blog.db"))
	if err != nil {
		log.Fatalf("db path: %v", err)
	}
	db, err = sql.Open("sqlite", dbPath)
	if err != nil {
		log.Fatalf("open db: %v", err)
	}
	db.SetMaxOpenConns(1)
	db.SetMaxIdleConns(1)
	db.SetConnMaxLifetime(0)

	stmts := []string{
		"PRAGMA busy_timeout = 5000",
		"PRAGMA journal_mode = WAL",
		"PRAGMA foreign_keys = ON",
		`CREATE TABLE IF NOT EXISTS posts (
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			title TEXT NOT NULL,
			author TEXT NOT NULL,
			text TEXT NOT NULL,
			website TEXT,
			email TEXT,
			created_at INTEGER NOT NULL
		)`,
		`CREATE TABLE IF NOT EXISTS comments (
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			post_id INTEGER NOT NULL REFERENCES posts(id),
			author TEXT NOT NULL,
			text TEXT NOT NULL,
			website TEXT,
			email TEXT,
			created_at INTEGER NOT NULL
		)`,
		`CREATE INDEX IF NOT EXISTS comments_post_idx ON comments(post_id, created_at, id)`,
	}
	for _, s := range stmts {
		if _, err := db.Exec(s); err != nil {
			log.Fatalf("init db: %v", err)
		}
	}

	ln, err := net.Listen("tcp", net.JoinHostPort("127.0.0.1", port))
	if err != nil {
		log.Fatalf("listen: %v", err)
	}
	srv := &http.Server{
		Handler:           http.HandlerFunc(serve),
		ReadHeaderTimeout: 10 * time.Second,
	}
	log.Fatal(srv.Serve(ln))
}

func serve(w http.ResponseWriter, r *http.Request) {
	p := r.URL.Path
	isGet := r.Method == http.MethodGet || r.Method == http.MethodHead
	switch {
	case p == "/health":
		if !isGet {
			http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
			return
		}
		w.Header().Set("Content-Type", "text/plain; charset=utf-8")
		io.WriteString(w, "ok\n")
	case p == "/":
		if !isGet {
			http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
			return
		}
		homePage(w, r)
	case strings.HasPrefix(p, "/posts/"):
		if !isGet {
			http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
			return
		}
		postPage(w, strings.TrimPrefix(p, "/posts/"))
	case p == "/api" || strings.HasPrefix(p, "/api/"):
		apiRoute(w, r)
	default:
		notFoundPage(w)
	}
}

// ---------- JSON helpers ----------

func writeJSON(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	w.WriteHeader(status)
	json.NewEncoder(w).Encode(v)
}

func writeErr(w http.ResponseWriter, status int, msg string) {
	writeJSON(w, status, map[string]string{"error": msg})
}

func methodNotAllowed(w http.ResponseWriter, allow string) {
	w.Header().Set("Allow", allow)
	writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
}

func serverError(w http.ResponseWriter, err error) {
	log.Printf("error: %v", err)
	writeErr(w, http.StatusInternalServerError, "internal error")
}

func strOrNil(p *string) any {
	if p == nil {
		return nil
	}
	return *p
}

func nullStr(p *string) any {
	if p == nil {
		return nil
	}
	return *p
}

func postJSON(p *Post, admin bool) map[string]any {
	m := map[string]any{
		"id":         p.ID,
		"title":      p.Title,
		"author":     p.Author,
		"text":       p.Text,
		"website":    strOrNil(p.Website),
		"created_at": p.CreatedAt,
	}
	if admin {
		m["email"] = strOrNil(p.Email)
	}
	return m
}

func commentJSON(c *Comment, admin bool) map[string]any {
	m := map[string]any{
		"id":         c.ID,
		"post_id":    c.PostID,
		"author":     c.Author,
		"text":       c.Text,
		"website":    strOrNil(c.Website),
		"created_at": c.CreatedAt,
	}
	if admin {
		m["email"] = strOrNil(c.Email)
	}
	return m
}

func commentList(cs []*Comment, admin bool) []any {
	out := make([]any, 0, len(cs))
	for _, c := range cs {
		out = append(out, commentJSON(c, admin))
	}
	return out
}

// ---------- request parsing ----------

func isAdmin(r *http.Request) bool {
	if adminPassword == "" {
		return false
	}
	got := r.Header.Get("X-Admin-Password")
	return subtle.ConstantTimeCompare([]byte(got), []byte(adminPassword)) == 1
}

// readObject reads the body and checks that it is a JSON object.
// On failure it writes the error response and returns false.
func readObject(w http.ResponseWriter, r *http.Request) (map[string]json.RawMessage, bool) {
	body, err := io.ReadAll(http.MaxBytesReader(w, r.Body, maxBodyBytes))
	if err != nil {
		var mbe *http.MaxBytesError
		if errors.As(err, &mbe) {
			writeErr(w, http.StatusRequestEntityTooLarge, "request body too large")
		} else {
			writeErr(w, http.StatusBadRequest, "invalid body")
		}
		return nil, false
	}
	var m map[string]json.RawMessage
	if err := json.Unmarshal(body, &m); err != nil || m == nil {
		writeErr(w, http.StatusBadRequest, "body must be a JSON object")
		return nil, false
	}
	return m, true
}

func isNullRaw(raw json.RawMessage) bool {
	return len(raw) == 0 || string(raw) == "null"
}

// reqString returns a required string whose length in characters is within [min, max].
func reqString(m map[string]json.RawMessage, key string, min, max int) (string, bool) {
	raw, ok := m[key]
	if !ok || isNullRaw(raw) {
		return "", false
	}
	var s string
	if json.Unmarshal(raw, &s) != nil {
		return "", false
	}
	n := utf8.RuneCountInString(s)
	if n < min || n > max {
		return "", false
	}
	return s, true
}

// optString returns an optional string of at most max characters.
func optString(m map[string]json.RawMessage, key string, max int) (*string, bool) {
	raw, ok := m[key]
	if !ok || isNullRaw(raw) {
		return nil, true
	}
	var s string
	if json.Unmarshal(raw, &s) != nil {
		return nil, false
	}
	if utf8.RuneCountInString(s) > max {
		return nil, false
	}
	return &s, true
}

func optWebsite(m map[string]json.RawMessage) (*string, bool) {
	s, ok := optString(m, "website", 300)
	if !ok {
		return nil, false
	}
	if s != nil && !(strings.HasPrefix(*s, "http://") || strings.HasPrefix(*s, "https://")) {
		return nil, false
	}
	return s, true
}

// parseDigits accepts only a non-empty string of ASCII digits.
func parseDigits(s string) (int64, bool) {
	if s == "" {
		return 0, false
	}
	for _, c := range s {
		if c < '0' || c > '9' {
			return 0, false
		}
	}
	n, err := strconv.ParseInt(s, 10, 64)
	if err != nil {
		return 0, false
	}
	return n, true
}

func parseID(s string) (int64, bool) {
	n, ok := parseDigits(s)
	if !ok || n <= 0 {
		return 0, false
	}
	return n, true
}

// ---------- routing ----------

func apiRoute(w http.ResponseWriter, r *http.Request) {
	rest := strings.TrimPrefix(strings.TrimPrefix(r.URL.Path, "/api"), "/")
	parts := strings.Split(rest, "/")
	m := r.Method

	switch {
	case len(parts) == 1 && parts[0] == "posts":
		switch m {
		case http.MethodGet:
			listPosts(w, r)
		case http.MethodPost:
			createPost(w, r)
		default:
			methodNotAllowed(w, "GET, POST")
		}

	case len(parts) == 2 && parts[0] == "posts":
		id, ok := parseID(parts[1])
		if !ok {
			writeErr(w, http.StatusNotFound, "not found")
			return
		}
		switch m {
		case http.MethodGet:
			getPost(w, r, id)
		case http.MethodDelete:
			deletePost(w, r, id)
		default:
			methodNotAllowed(w, "GET, DELETE")
		}

	case len(parts) == 3 && parts[0] == "posts" && parts[2] == "comments":
		id, ok := parseID(parts[1])
		if !ok {
			writeErr(w, http.StatusNotFound, "post not found")
			return
		}
		if m != http.MethodPost {
			methodNotAllowed(w, "POST")
			return
		}
		createComment(w, r, id)

	case len(parts) == 2 && parts[0] == "comments":
		id, ok := parseID(parts[1])
		if !ok {
			writeErr(w, http.StatusNotFound, "not found")
			return
		}
		if m != http.MethodDelete {
			methodNotAllowed(w, "DELETE")
			return
		}
		deleteComment(w, r, id)

	default:
		writeErr(w, http.StatusNotFound, "not found")
	}
}

// ---------- database access ----------

type rowScanner interface {
	Scan(dest ...any) error
}

func nullPtr(n sql.NullString) *string {
	if !n.Valid {
		return nil
	}
	s := n.String
	return &s
}

func scanPost(s rowScanner) (*Post, error) {
	var p Post
	var web, em sql.NullString
	if err := s.Scan(&p.ID, &p.Title, &p.Author, &p.Text, &web, &em, &p.CreatedAt); err != nil {
		return nil, err
	}
	p.Website = nullPtr(web)
	p.Email = nullPtr(em)
	return &p, nil
}

func scanComment(s rowScanner) (*Comment, error) {
	var c Comment
	var web, em sql.NullString
	if err := s.Scan(&c.ID, &c.PostID, &c.Author, &c.Text, &web, &em, &c.CreatedAt); err != nil {
		return nil, err
	}
	c.Website = nullPtr(web)
	c.Email = nullPtr(em)
	return &c, nil
}

func loadPost(id int64) (*Post, error) {
	row := db.QueryRow(`SELECT id, title, author, text, website, email, created_at FROM posts WHERE id = ?`, id)
	return scanPost(row)
}

func loadComments(postID int64) ([]*Comment, error) {
	rows, err := db.Query(`SELECT id, post_id, author, text, website, email, created_at
		FROM comments WHERE post_id = ? ORDER BY created_at ASC, id ASC`, postID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []*Comment
	for rows.Next() {
		c, err := scanComment(rows)
		if err != nil {
			return nil, err
		}
		out = append(out, c)
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	return out, nil
}

func matchPost(p *Post, q string) bool {
	lq := strings.ToLower(q)
	return strings.Contains(strings.ToLower(p.Title), lq) || strings.Contains(strings.ToLower(p.Text), lq)
}

func findPosts(pq postQuery) ([]*Post, error) {
	query := `SELECT id, title, author, text, website, email, created_at FROM posts`
	var args []any
	if pq.author != nil {
		query += ` WHERE author = ?`
		args = append(args, *pq.author)
	}
	query += fmt.Sprintf(` ORDER BY %s %s, id %s`, pq.sortCol, pq.order, pq.order)

	rows, err := db.Query(query, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	var all []*Post
	for rows.Next() {
		p, err := scanPost(rows)
		if err != nil {
			return nil, err
		}
		if pq.q != nil && !matchPost(p, *pq.q) {
			continue
		}
		all = append(all, p)
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	if pq.offset >= len(all) {
		return []*Post{}, nil
	}
	end := pq.offset + pq.limit
	if end > len(all) {
		end = len(all)
	}
	return all[pq.offset:end], nil
}

// ---------- API handlers ----------

func listPosts(w http.ResponseWriter, r *http.Request) {
	qs := r.URL.Query()
	pq := postQuery{sortCol: "created_at", order: "desc", limit: 20, offset: 0}

	if qs.Has("author") {
		a := qs.Get("author")
		pq.author = &a
	}
	if qs.Has("q") {
		s := qs.Get("q")
		pq.q = &s
	}
	if qs.Has("sort") {
		switch v := qs.Get("sort"); v {
		case "created_at", "title", "author":
			pq.sortCol = v
		default:
			writeErr(w, http.StatusBadRequest, "invalid sort")
			return
		}
	}
	if qs.Has("order") {
		switch v := qs.Get("order"); v {
		case "desc", "asc":
			pq.order = v
		default:
			writeErr(w, http.StatusBadRequest, "invalid order")
			return
		}
	}
	if qs.Has("limit") {
		n, ok := parseDigits(qs.Get("limit"))
		if !ok || n < 1 || n > 100 {
			writeErr(w, http.StatusBadRequest, "invalid limit")
			return
		}
		pq.limit = int(n)
	}
	if qs.Has("offset") {
		n, ok := parseDigits(qs.Get("offset"))
		if !ok {
			writeErr(w, http.StatusBadRequest, "invalid offset")
			return
		}
		pq.offset = int(n)
	}

	posts, err := findPosts(pq)
	if err != nil {
		serverError(w, err)
		return
	}
	admin := isAdmin(r)
	out := make([]any, 0, len(posts))
	for _, p := range posts {
		out = append(out, postJSON(p, admin))
	}
	writeJSON(w, http.StatusOK, map[string]any{"posts": out})
}

func createPost(w http.ResponseWriter, r *http.Request) {
	m, ok := readObject(w, r)
	if !ok {
		return
	}
	title, ok1 := reqString(m, "title", 1, 200)
	author, ok2 := reqString(m, "author", 1, 50)
	text, ok3 := reqString(m, "text", 1, 10000)
	website, ok4 := optWebsite(m)
	email, ok5 := optString(m, "email", 100)
	if !(ok1 && ok2 && ok3 && ok4 && ok5) {
		writeErr(w, http.StatusBadRequest, "invalid field")
		return
	}
	now := time.Now().UnixMilli()
	res, err := db.Exec(`INSERT INTO posts (title, author, text, website, email, created_at) VALUES (?, ?, ?, ?, ?, ?)`,
		title, author, text, nullStr(website), nullStr(email), now)
	if err != nil {
		serverError(w, err)
		return
	}
	id, err := res.LastInsertId()
	if err != nil {
		serverError(w, err)
		return
	}
	p := &Post{ID: id, Title: title, Author: author, Text: text, Website: website, CreatedAt: now}
	writeJSON(w, http.StatusCreated, postJSON(p, false))
}

func createComment(w http.ResponseWriter, r *http.Request, postID int64) {
	m, ok := readObject(w, r)
	if !ok {
		return
	}
	author, ok1 := reqString(m, "author", 1, 50)
	text, ok2 := reqString(m, "text", 1, 2000)
	website, ok3 := optWebsite(m)
	email, ok4 := optString(m, "email", 100)
	if !(ok1 && ok2 && ok3 && ok4) {
		writeErr(w, http.StatusBadRequest, "invalid field")
		return
	}
	now := time.Now().UnixMilli()
	res, err := db.Exec(`INSERT INTO comments (post_id, author, text, website, email, created_at)
		SELECT id, ?, ?, ?, ?, ? FROM posts WHERE id = ?`,
		author, text, nullStr(website), nullStr(email), now, postID)
	if err != nil {
		serverError(w, err)
		return
	}
	n, err := res.RowsAffected()
	if err != nil {
		serverError(w, err)
		return
	}
	if n == 0 {
		writeErr(w, http.StatusNotFound, "post not found")
		return
	}
	id, err := res.LastInsertId()
	if err != nil {
		serverError(w, err)
		return
	}
	c := &Comment{ID: id, PostID: postID, Author: author, Text: text, Website: website, CreatedAt: now}
	writeJSON(w, http.StatusCreated, commentJSON(c, false))
}

func getPost(w http.ResponseWriter, r *http.Request, id int64) {
	admin := isAdmin(r)
	p, err := loadPost(id)
	if errors.Is(err, sql.ErrNoRows) {
		writeErr(w, http.StatusNotFound, "post not found")
		return
	}
	if err != nil {
		serverError(w, err)
		return
	}
	cs, err := loadComments(id)
	if err != nil {
		serverError(w, err)
		return
	}
	out := postJSON(p, admin)
	out["comments"] = commentList(cs, admin)
	writeJSON(w, http.StatusOK, out)
}

func deletePost(w http.ResponseWriter, r *http.Request, id int64) {
	if !isAdmin(r) {
		writeErr(w, http.StatusUnauthorized, "unauthorized")
		return
	}
	tx, err := db.Begin()
	if err != nil {
		serverError(w, err)
		return
	}
	defer tx.Rollback()
	if _, err := tx.Exec(`DELETE FROM comments WHERE post_id = ?`, id); err != nil {
		serverError(w, err)
		return
	}
	res, err := tx.Exec(`DELETE FROM posts WHERE id = ?`, id)
	if err != nil {
		serverError(w, err)
		return
	}
	n, err := res.RowsAffected()
	if err != nil {
		serverError(w, err)
		return
	}
	if n == 0 {
		writeErr(w, http.StatusNotFound, "post not found")
		return
	}
	if err := tx.Commit(); err != nil {
		serverError(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

func deleteComment(w http.ResponseWriter, r *http.Request, id int64) {
	if !isAdmin(r) {
		writeErr(w, http.StatusUnauthorized, "unauthorized")
		return
	}
	res, err := db.Exec(`DELETE FROM comments WHERE id = ?`, id)
	if err != nil {
		serverError(w, err)
		return
	}
	n, err := res.RowsAffected()
	if err != nil {
		serverError(w, err)
		return
	}
	if n == 0 {
		writeErr(w, http.StatusNotFound, "comment not found")
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

// ---------- HTML pages ----------

var htmlEsc = strings.NewReplacer("&", "&amp;", "<", "&lt;", ">", "&gt;", `"`, "&quot;")

func esc(s string) string {
	return htmlEsc.Replace(s)
}

// textHTML escapes a text and turns line breaks into <br>.
func textHTML(s string) string {
	s = strings.ReplaceAll(s, "\r\n", "\n")
	s = strings.ReplaceAll(s, "\r", "\n")
	return strings.ReplaceAll(esc(s), "\n", "<br>")
}

func authorHTML(name string, website *string) string {
	if website == nil {
		return esc(name)
	}
	return `<a href="` + esc(*website) + `">` + esc(name) + `</a>`
}

func firstRunes(s string, n int) string {
	r := []rune(s)
	if len(r) > n {
		r = r[:n]
	}
	return string(r)
}

func writeHTML(w http.ResponseWriter, status int, body string) {
	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	w.WriteHeader(status)
	io.WriteString(w, body)
}

func notFoundPage(w http.ResponseWriter) {
	writeHTML(w, http.StatusNotFound, "<!DOCTYPE html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n<title>Not found</title>\n</head>\n<body>\n<h1>Not found</h1>\n<p><a href=\"/\">Back to the blog</a></p>\n</body>\n</html>\n")
}

func homePage(w http.ResponseWriter, r *http.Request) {
	search := r.URL.Query().Get("q")
	pq := postQuery{sortCol: "created_at", order: "desc", limit: 20, offset: 0}
	if search != "" {
		pq.q = &search
	}
	posts, err := findPosts(pq)
	if err != nil {
		log.Printf("error: %v", err)
		http.Error(w, "internal error", http.StatusInternalServerError)
		return
	}

	var b strings.Builder
	b.WriteString("<!DOCTYPE html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n<title>Blog</title>\n</head>\n<body>\n")
	b.WriteString("<h1>Blog</h1>\n")
	b.WriteString(`<form method="get" action="/"><input type="text" name="q" value="` + esc(search) + `"><button type="submit">Search</button></form>` + "\n")
	if search != "" {
		b.WriteString("<p>Results for: " + esc(search) + "</p>\n")
	}
	if len(posts) == 0 {
		b.WriteString("<p>No posts.</p>\n")
	} else {
		b.WriteString("<ul class=\"posts\">\n")
		for _, p := range posts {
			fmt.Fprintf(&b, `<li><a href="/posts/%d">%s</a> <span class="author">%s</span></li>`+"\n",
				p.ID, esc(p.Title), esc(p.Author))
		}
		b.WriteString("</ul>\n")
	}
	b.WriteString("</body>\n</html>\n")
	writeHTML(w, http.StatusOK, b.String())
}

func postPage(w http.ResponseWriter, idStr string) {
	id, ok := parseID(idStr)
	if !ok {
		notFoundPage(w)
		return
	}
	p, err := loadPost(id)
	if errors.Is(err, sql.ErrNoRows) {
		notFoundPage(w)
		return
	}
	if err != nil {
		log.Printf("error: %v", err)
		http.Error(w, "internal error", http.StatusInternalServerError)
		return
	}
	cs, err := loadComments(id)
	if err != nil {
		log.Printf("error: %v", err)
		http.Error(w, "internal error", http.StatusInternalServerError)
		return
	}

	data := postJSON(p, false)
	data["comments"] = commentList(cs, false)
	js, err := json.Marshal(data)
	if err != nil {
		log.Printf("error: %v", err)
		http.Error(w, "internal error", http.StatusInternalServerError)
		return
	}

	var b strings.Builder
	desc := firstRunes(p.Text, 150)
	b.WriteString("<!DOCTYPE html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n")
	b.WriteString("<title>" + esc(p.Title) + "</title>\n")
	b.WriteString(`<meta name="description" content="` + esc(desc) + "\">\n")
	b.WriteString("</head>\n<body>\n")
	b.WriteString(`<p><a href="/">Blog</a></p>` + "\n")
	b.WriteString("<h1>" + esc(p.Title) + "</h1>\n")
	b.WriteString(`<p class="author">by ` + authorHTML(p.Author, p.Website) + "</p>\n")
	b.WriteString(`<div class="text">` + textHTML(p.Text) + "</div>\n")
	b.WriteString("<h2>Comments</h2>\n")
	b.WriteString("<ul class=\"comments\">\n")
	for _, c := range cs {
		b.WriteString(`<li><p class="author">` + authorHTML(c.Author, c.Website) + "</p>")
		b.WriteString(`<div class="text">` + textHTML(c.Text) + "</div></li>\n")
	}
	b.WriteString("</ul>\n")
	b.WriteString(`<script type="application/json" id="post-data">` + string(js) + "</script>\n")
	b.WriteString("</body>\n</html>\n")

	writeHTML(w, http.StatusOK, b.String())
}
```