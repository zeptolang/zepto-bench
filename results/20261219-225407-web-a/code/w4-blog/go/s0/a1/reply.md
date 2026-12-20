```go
package main

import (
	"bytes"
	"crypto/subtle"
	"database/sql"
	"encoding/json"
	"fmt"
	"html"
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

const maxBody = 1000000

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

func main() {
	if len(os.Args) != 3 {
		fmt.Fprintln(os.Stderr, "usage: service PORT DATADIR")
		os.Exit(2)
	}
	port, dataDir := os.Args[1], os.Args[2]
	adminPassword = os.Getenv("ADMIN_PASSWORD")

	if err := os.MkdirAll(dataDir, 0o755); err != nil {
		log.Fatal(err)
	}
	var err error
	db, err = sql.Open("sqlite", filepath.Join(dataDir, "blog.db"))
	if err != nil {
		log.Fatal(err)
	}
	db.SetMaxOpenConns(1)
	db.SetMaxIdleConns(1)
	db.SetConnMaxLifetime(0)
	if err := initDB(); err != nil {
		log.Fatal(err)
	}

	ln, err := net.Listen("tcp", net.JoinHostPort("127.0.0.1", port))
	if err != nil {
		log.Fatal(err)
	}
	srv := &http.Server{Handler: http.HandlerFunc(route), ReadHeaderTimeout: 10 * time.Second}
	log.Fatal(srv.Serve(ln))
}

func initDB() error {
	stmts := []string{
		"PRAGMA busy_timeout = 5000",
		"PRAGMA journal_mode = WAL",
		`CREATE TABLE IF NOT EXISTS posts (
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			title TEXT NOT NULL,
			author TEXT NOT NULL,
			text TEXT NOT NULL,
			website TEXT,
			email TEXT,
			created_at INTEGER NOT NULL)`,
		`CREATE TABLE IF NOT EXISTS comments (
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			post_id INTEGER NOT NULL,
			author TEXT NOT NULL,
			text TEXT NOT NULL,
			website TEXT,
			email TEXT,
			created_at INTEGER NOT NULL)`,
		`CREATE INDEX IF NOT EXISTS comments_post ON comments (post_id, created_at, id)`,
	}
	for _, s := range stmts {
		if _, err := db.Exec(s); err != nil {
			return err
		}
	}
	return nil
}

// ---------- routing ----------

func route(w http.ResponseWriter, r *http.Request) {
	p := r.URL.Path
	switch {
	case p == "/health":
		if !isGet(r) {
			writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
			return
		}
		w.Header().Set("Content-Type", "text/plain; charset=utf-8")
		w.WriteHeader(http.StatusOK)
		io.WriteString(w, "ok\n")
	case p == "/api" || strings.HasPrefix(p, "/api/"):
		handleAPI(w, r)
	case p == "/":
		if !isGet(r) {
			pageError(w, http.StatusMethodNotAllowed, "Method not allowed")
			return
		}
		handleIndex(w, r)
	case strings.HasPrefix(p, "/posts/"):
		handlePostPage(w, r)
	default:
		pageError(w, http.StatusNotFound, "Not found")
	}
}

func isGet(r *http.Request) bool {
	return r.Method == http.MethodGet || r.Method == http.MethodHead
}

func handleAPI(w http.ResponseWriter, r *http.Request) {
	parts := strings.Split(strings.TrimPrefix(r.URL.Path, "/api/"), "/")
	switch {
	case len(parts) == 1 && parts[0] == "posts":
		switch r.Method {
		case http.MethodGet:
			listPostsAPI(w, r)
		case http.MethodPost:
			createPost(w, r)
		default:
			writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
		}
	case len(parts) == 2 && parts[0] == "posts":
		switch r.Method {
		case http.MethodGet:
			id, ok := parseID(parts[1])
			if !ok {
				writeErr(w, http.StatusNotFound, "post not found")
				return
			}
			getPostAPI(w, r, id)
		case http.MethodDelete:
			if !isAdmin(r) {
				writeErr(w, http.StatusUnauthorized, "unauthorized")
				return
			}
			id, ok := parseID(parts[1])
			if !ok {
				writeErr(w, http.StatusNotFound, "post not found")
				return
			}
			deletePost(w, id)
		default:
			writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
		}
	case len(parts) == 3 && parts[0] == "posts" && parts[2] == "comments":
		if r.Method != http.MethodPost {
			writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
			return
		}
		id, ok := parseID(parts[1])
		if !ok {
			writeErr(w, http.StatusNotFound, "post not found")
			return
		}
		createComment(w, r, id)
	case len(parts) == 2 && parts[0] == "comments":
		if r.Method != http.MethodDelete {
			writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
			return
		}
		if !isAdmin(r) {
			writeErr(w, http.StatusUnauthorized, "unauthorized")
			return
		}
		id, ok := parseID(parts[1])
		if !ok {
			writeErr(w, http.StatusNotFound, "comment not found")
			return
		}
		deleteComment(w, id)
	default:
		writeErr(w, http.StatusNotFound, "not found")
	}
}

// ---------- helpers ----------

func writeJSON(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	w.WriteHeader(status)
	json.NewEncoder(w).Encode(v)
}

func writeErr(w http.ResponseWriter, status int, msg string) {
	writeJSON(w, status, map[string]string{"error": msg})
}

func dbFail(w http.ResponseWriter, err error) {
	log.Printf("database error: %v", err)
	writeErr(w, http.StatusInternalServerError, "internal error")
}

func writeHTML(w http.ResponseWriter, status int, body string) {
	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	w.WriteHeader(status)
	io.WriteString(w, body)
}

func pageError(w http.ResponseWriter, status int, msg string) {
	var b strings.Builder
	b.WriteString("<!DOCTYPE html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n")
	fmt.Fprintf(&b, "<title>%s</title>\n</head>\n<body>\n", esc(msg))
	fmt.Fprintf(&b, "<h1>%s</h1>\n", esc(msg))
	b.WriteString("<p><a href=\"/\">Back to the blog</a></p>\n</body>\n</html>\n")
	writeHTML(w, status, b.String())
}

func esc(s string) string {
	return html.EscapeString(s)
}

// parseDigits accepts only plain decimal digits.
func parseDigits(s string) (int64, bool) {
	if s == "" || len(s) > 18 {
		return 0, false
	}
	for i := 0; i < len(s); i++ {
		if s[i] < '0' || s[i] > '9' {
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

func isAdmin(r *http.Request) bool {
	if adminPassword == "" {
		return false
	}
	got := r.Header.Get("X-Admin-Password")
	return subtle.ConstantTimeCompare([]byte(got), []byte(adminPassword)) == 1
}

func containsFold(s, sub string) bool {
	return strings.Contains(strings.ToLower(s), strings.ToLower(sub))
}

func nullable(p *string) any {
	if p == nil {
		return nil
	}
	return *p
}

func nullPtr(ns sql.NullString) *string {
	if !ns.Valid {
		return nil
	}
	s := ns.String
	return &s
}

func firstRunes(s string, n int) string {
	if utf8.RuneCountInString(s) <= n {
		return s
	}
	return string([]rune(s)[:n])
}

// ---------- input validation ----------

func readObject(r *http.Request) (map[string]json.RawMessage, int, string) {
	data, err := io.ReadAll(io.LimitReader(r.Body, maxBody+1))
	if err != nil {
		return nil, http.StatusBadRequest, "cannot read body"
	}
	if len(data) > maxBody {
		return nil, http.StatusRequestEntityTooLarge, "request body too large"
	}
	var m map[string]json.RawMessage
	if err := json.Unmarshal(data, &m); err != nil || m == nil {
		return nil, http.StatusBadRequest, "body must be a JSON object"
	}
	return m, 0, ""
}

// rawString returns the string value of key; present is false when the key
// is missing or null; ok is false when the value has the wrong type.
func rawString(m map[string]json.RawMessage, key string) (string, bool, bool) {
	raw, has := m[key]
	if !has {
		return "", false, true
	}
	t := bytes.TrimSpace(raw)
	if bytes.Equal(t, []byte("null")) {
		return "", false, true
	}
	var s string
	if err := json.Unmarshal(t, &s); err != nil {
		return "", false, false
	}
	return s, true, true
}

func reqStr(m map[string]json.RawMessage, key string, min, max int) (string, bool) {
	s, present, ok := rawString(m, key)
	if !ok || !present {
		return "", false
	}
	n := utf8.RuneCountInString(s)
	if n < min || n > max {
		return "", false
	}
	return s, true
}

func optStr(m map[string]json.RawMessage, key string, max int) (*string, bool) {
	s, present, ok := rawString(m, key)
	if !ok {
		return nil, false
	}
	if !present {
		return nil, true
	}
	if utf8.RuneCountInString(s) > max {
		return nil, false
	}
	return &s, true
}

func optWebsite(m map[string]json.RawMessage) (*string, bool) {
	s, present, ok := rawString(m, "website")
	if !ok {
		return nil, false
	}
	if !present {
		return nil, true
	}
	if utf8.RuneCountInString(s) > 300 {
		return nil, false
	}
	if !strings.HasPrefix(s, "http://") && !strings.HasPrefix(s, "https://") {
		return nil, false
	}
	return &s, true
}

// ---------- database access ----------

func postExists(id int64) (bool, error) {
	var n int
	err := db.QueryRow(`SELECT COUNT(*) FROM posts WHERE id = ?`, id).Scan(&n)
	if err != nil {
		return false, err
	}
	return n > 0, nil
}

func getPost(id int64) (Post, bool, error) {
	var p Post
	var web, em sql.NullString
	err := db.QueryRow(`SELECT id, title, author, text, website, email, created_at FROM posts WHERE id = ?`, id).
		Scan(&p.ID, &p.Title, &p.Author, &p.Text, &web, &em, &p.CreatedAt)
	if err == sql.ErrNoRows {
		return Post{}, false, nil
	}
	if err != nil {
		return Post{}, false, err
	}
	p.Website = nullPtr(web)
	p.Email = nullPtr(em)
	return p, true, nil
}

func getComments(postID int64) ([]Comment, error) {
	rows, err := db.Query(`SELECT id, post_id, author, text, website, email, created_at
		FROM comments WHERE post_id = ? ORDER BY created_at, id`, postID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []Comment{}
	for rows.Next() {
		var c Comment
		var web, em sql.NullString
		if err := rows.Scan(&c.ID, &c.PostID, &c.Author, &c.Text, &web, &em, &c.CreatedAt); err != nil {
			return nil, err
		}
		c.Website = nullPtr(web)
		c.Email = nullPtr(em)
		out = append(out, c)
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	return out, nil
}

// queryPosts returns posts filtered by author (exact), and by search text
// (title or text contains it, ignoring case), ordered by col and dir with
// id in the same direction, then paginated.
func queryPosts(author *string, col, dir, search string, limit, offset int) ([]Post, error) {
	var sb strings.Builder
	sb.WriteString(`SELECT id, title, author, text, website, email, created_at FROM posts`)
	var args []any
	if author != nil {
		sb.WriteString(` WHERE author = ?`)
		args = append(args, *author)
	}
	fmt.Fprintf(&sb, ` ORDER BY %s %s, id %s`, col, dir, dir)
	sqlPaged := search == ""
	if sqlPaged {
		sb.WriteString(` LIMIT ? OFFSET ?`)
		args = append(args, limit, offset)
	}
	rows, err := db.Query(sb.String(), args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	out := []Post{}
	skipped := 0
	for rows.Next() {
		var p Post
		var web, em sql.NullString
		if err := rows.Scan(&p.ID, &p.Title, &p.Author, &p.Text, &web, &em, &p.CreatedAt); err != nil {
			return nil, err
		}
		p.Website = nullPtr(web)
		p.Email = nullPtr(em)
		if !sqlPaged {
			if !containsFold(p.Title, search) && !containsFold(p.Text, search) {
				continue
			}
			if skipped < offset {
				skipped++
				continue
			}
			if len(out) >= limit {
				break
			}
		}
		out = append(out, p)
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	return out, nil
}

// ---------- JSON views ----------

func postView(p Post, admin bool) map[string]any {
	m := map[string]any{
		"id":         p.ID,
		"title":      p.Title,
		"author":     p.Author,
		"text":       p.Text,
		"website":    p.Website,
		"created_at": p.CreatedAt,
	}
	if admin {
		m["email"] = p.Email
	}
	return m
}

func commentView(c Comment, admin bool) map[string]any {
	m := map[string]any{
		"id":         c.ID,
		"post_id":    c.PostID,
		"author":     c.Author,
		"text":       c.Text,
		"website":    c.Website,
		"created_at": c.CreatedAt,
	}
	if admin {
		m["email"] = c.Email
	}
	return m
}

func postDetail(p Post, comments []Comment, admin bool) map[string]any {
	v := postView(p, admin)
	cs := make([]map[string]any, 0, len(comments))
	for _, c := range comments {
		cs = append(cs, commentView(c, admin))
	}
	v["comments"] = cs
	return v
}

// ---------- API handlers ----------

func listPostsAPI(w http.ResponseWriter, r *http.Request) {
	q := r.URL.Query()

	var author *string
	if q.Has("author") {
		a := q.Get("author")
		author = &a
	}
	search := q.Get("q")

	sortCol := "created_at"
	if q.Has("sort") {
		switch v := q.Get("sort"); v {
		case "created_at", "title", "author":
			sortCol = v
		default:
			writeErr(w, http.StatusBadRequest, "invalid sort")
			return
		}
	}

	dir := "DESC"
	if q.Has("order") {
		switch q.Get("order") {
		case "desc":
			dir = "DESC"
		case "asc":
			dir = "ASC"
		default:
			writeErr(w, http.StatusBadRequest, "invalid order")
			return
		}
	}

	limit := int64(20)
	if q.Has("limit") {
		n, ok := parseDigits(q.Get("limit"))
		if !ok || n < 1 || n > 100 {
			writeErr(w, http.StatusBadRequest, "invalid limit")
			return
		}
		limit = n
	}

	offset := int64(0)
	if q.Has("offset") {
		n, ok := parseDigits(q.Get("offset"))
		if !ok {
			writeErr(w, http.StatusBadRequest, "invalid offset")
			return
		}
		offset = n
	}

	posts, err := queryPosts(author, sortCol, dir, search, int(limit), int(offset))
	if err != nil {
		dbFail(w, err)
		return
	}
	admin := isAdmin(r)
	out := make([]map[string]any, 0, len(posts))
	for _, p := range posts {
		out = append(out, postView(p, admin))
	}
	writeJSON(w, http.StatusOK, map[string]any{"posts": out})
}

func createPost(w http.ResponseWriter, r *http.Request) {
	m, status, msg := readObject(r)
	if status != 0 {
		writeErr(w, status, msg)
		return
	}
	title, ok1 := reqStr(m, "title", 1, 200)
	author, ok2 := reqStr(m, "author", 1, 50)
	text, ok3 := reqStr(m, "text", 1, 10000)
	website, ok4 := optWebsite(m)
	email, ok5 := optStr(m, "email", 100)
	if !(ok1 && ok2 && ok3 && ok4 && ok5) {
		writeErr(w, http.StatusBadRequest, "invalid fields")
		return
	}

	now := time.Now().UnixMilli()
	res, err := db.Exec(`INSERT INTO posts (title, author, text, website, email, created_at) VALUES (?, ?, ?, ?, ?, ?)`,
		title, author, text, nullable(website), nullable(email), now)
	if err != nil {
		dbFail(w, err)
		return
	}
	id, err := res.LastInsertId()
	if err != nil {
		dbFail(w, err)
		return
	}
	p := Post{ID: id, Title: title, Author: author, Text: text, Website: website, Email: email, CreatedAt: now}
	writeJSON(w, http.StatusCreated, postView(p, false))
}

func getPostAPI(w http.ResponseWriter, r *http.Request, id int64) {
	p, found, err := getPost(id)
	if err != nil {
		dbFail(w, err)
		return
	}
	if !found {
		writeErr(w, http.StatusNotFound, "post not found")
		return
	}
	comments, err := getComments(id)
	if err != nil {
		dbFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, postDetail(p, comments, isAdmin(r)))
}

func createComment(w http.ResponseWriter, r *http.Request, postID int64) {
	exists, err := postExists(postID)
	if err != nil {
		dbFail(w, err)
		return
	}
	if !exists {
		writeErr(w, http.StatusNotFound, "post not found")
		return
	}
	m, status, msg := readObject(r)
	if status != 0 {
		writeErr(w, status, msg)
		return
	}
	author, ok1 := reqStr(m, "author", 1, 50)
	text, ok2 := reqStr(m, "text", 1, 2000)
	website, ok3 := optWebsite(m)
	email, ok4 := optStr(m, "email", 100)
	if !(ok1 && ok2 && ok3 && ok4) {
		writeErr(w, http.StatusBadRequest, "invalid fields")
		return
	}

	now := time.Now().UnixMilli()
	res, err := db.Exec(`INSERT INTO comments (post_id, author, text, website, email, created_at)
		SELECT ?, ?, ?, ?, ?, ? WHERE EXISTS (SELECT 1 FROM posts WHERE id = ?)`,
		postID, author, text, nullable(website), nullable(email), now, postID)
	if err != nil {
		dbFail(w, err)
		return
	}
	n, err := res.RowsAffected()
	if err != nil {
		dbFail(w, err)
		return
	}
	if n == 0 {
		writeErr(w, http.StatusNotFound, "post not found")
		return
	}
	id, err := res.LastInsertId()
	if err != nil {
		dbFail(w, err)
		return
	}
	c := Comment{ID: id, PostID: postID, Author: author, Text: text, Website: website, Email: email, CreatedAt: now}
	writeJSON(w, http.StatusCreated, commentView(c, false))
}

func deletePost(w http.ResponseWriter, id int64) {
	tx, err := db.Begin()
	if err != nil {
		dbFail(w, err)
		return
	}
	defer tx.Rollback()
	res, err := tx.Exec(`DELETE FROM posts WHERE id = ?`, id)
	if err != nil {
		dbFail(w, err)
		return
	}
	n, err := res.RowsAffected()
	if err != nil {
		dbFail(w, err)
		return
	}
	if n == 0 {
		writeErr(w, http.StatusNotFound, "post not found")
		return
	}
	if _, err := tx.Exec(`DELETE FROM comments WHERE post_id = ?`, id); err != nil {
		dbFail(w, err)
		return
	}
	if err := tx.Commit(); err != nil {
		dbFail(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

func deleteComment(w http.ResponseWriter, id int64) {
	res, err := db.Exec(`DELETE FROM comments WHERE id = ?`, id)
	if err != nil {
		dbFail(w, err)
		return
	}
	n, err := res.RowsAffected()
	if err != nil {
		dbFail(w, err)
		return
	}
	if n == 0 {
		writeErr(w, http.StatusNotFound, "comment not found")
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

// ---------- HTML pages ----------

func textHTML(s string) string {
	s = strings.ReplaceAll(s, "\r\n", "\n")
	s = strings.ReplaceAll(s, "\r", "\n")
	return strings.ReplaceAll(esc(s), "\n", "<br>")
}

func authorHTML(name string, website *string) string {
	e := esc(name)
	if website == nil {
		return e
	}
	return fmt.Sprintf(`<a href="%s" rel="nofollow noopener noreferrer">%s</a>`, esc(*website), e)
}

func handleIndex(w http.ResponseWriter, r *http.Request) {
	q := r.URL.Query().Get("q")
	posts, err := queryPosts(nil, "created_at", "DESC", q, 20, 0)
	if err != nil {
		pageError(w, http.StatusInternalServerError, "Internal error")
		return
	}

	var b strings.Builder
	b.WriteString("<!DOCTYPE html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n")
	b.WriteString("<title>Blog</title>\n</head>\n<body>\n")
	b.WriteString("<h1>Blog</h1>\n")
	fmt.Fprintf(&b, `<form method="get" action="/"><input type="text" name="q" value="%s"> <button type="submit">Search</button></form>`+"\n", esc(q))
	if q != "" {
		fmt.Fprintf(&b, "<p>Results for: %s</p>\n", esc(q))
	}
	if len(posts) == 0 {
		b.WriteString("<p>No posts found.</p>\n")
	} else {
		b.WriteString("<ul>\n")
		for _, p := range posts {
			fmt.Fprintf(&b, "<li><a href=\"/posts/%d\">%s</a> <span class=\"author\">%s</span></li>\n",
				p.ID, esc(p.Title), esc(p.Author))
		}
		b.WriteString("</ul>\n")
	}
	b.WriteString("</body>\n</html>\n")
	writeHTML(w, http.StatusOK, b.String())
}

func handlePostPage(w http.ResponseWriter, r *http.Request) {
	if !isGet(r) {
		pageError(w, http.StatusMethodNotAllowed, "Method not allowed")
		return
	}
	id, ok := parseID(strings.TrimPrefix(r.URL.Path, "/posts/"))
	if !ok {
		pageError(w, http.StatusNotFound, "Post not found")
		return
	}
	p, found, err := getPost(id)
	if err != nil {
		pageError(w, http.StatusInternalServerError, "Internal error")
		return
	}
	if !found {
		pageError(w, http.StatusNotFound, "Post not found")
		return
	}
	comments, err := getComments(id)
	if err != nil {
		pageError(w, http.StatusInternalServerError, "Internal error")
		return
	}

	data, err := json.Marshal(postDetail(p, comments, false))
	if err != nil {
		pageError(w, http.StatusInternalServerError, "Internal error")
		return
	}
	desc := firstRunes(p.Text, 150)
	ts := time.UnixMilli(p.CreatedAt).UTC().Format(time.RFC3339)

	var b strings.Builder
	b.WriteString("<!DOCTYPE html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n")
	fmt.Fprintf(&b, "<title>%s</title>\n", esc(p.Title))
	fmt.Fprintf(&b, "<meta name=\"description\" content=\"%s\">\n", esc(desc))
	b.WriteString("</head>\n<body>\n")
	b.WriteString("<p><a href=\"/\">Blog</a></p>\n")
	fmt.Fprintf(&b, "<h1>%s</h1>\n", esc(p.Title))
	fmt.Fprintf(&b, "<p class=\"meta\">by %s on <time datetime=\"%s\">%s</time></p>\n",
		authorHTML(p.Author, p.Website), ts, ts)
	fmt.Fprintf(&b, "<div class=\"text\">%s</div>\n", textHTML(p.Text))
	b.WriteString("<h2>Comments</h2>\n")
	if len(comments) == 0 {
		b.WriteString("<p>No comments yet.</p>\n")
	}
	for _, c := range comments {
		cts := time.UnixMilli(c.CreatedAt).UTC().Format(time.RFC3339)
		b.WriteString("<div class=\"comment\">\n")
		fmt.Fprintf(&b, "<p class=\"meta\">%s on <time datetime=\"%s\">%s</time></p>\n",
			authorHTML(c.Author, c.Website), cts, cts)
		fmt.Fprintf(&b, "<div class=\"text\">%s</div>\n", textHTML(c.Text))
		b.WriteString("</div>\n")
	}
	fmt.Fprintf(&b, "<script type=\"application/json\" id=\"post-data\">%s</script>\n", data)
	b.WriteString("</body>\n</html>\n")
	writeHTML(w, http.StatusOK, b.String())
}
```