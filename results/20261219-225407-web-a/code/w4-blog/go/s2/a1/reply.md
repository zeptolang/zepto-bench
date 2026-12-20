```go
package main

import (
	"crypto/subtle"
	"database/sql"
	"encoding/json"
	"errors"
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

const maxBodyBytes = 1000000

type app struct {
	db        *sql.DB
	adminPass string
}

type post struct {
	ID        int64
	Title     string
	Author    string
	Text      string
	Website   sql.NullString
	Email     sql.NullString
	CreatedAt int64
}

type comment struct {
	ID        int64
	PostID    int64
	Author    string
	Text      string
	Website   sql.NullString
	Email     sql.NullString
	CreatedAt int64
}

var schema = []string{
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
		post_id INTEGER NOT NULL,
		author TEXT NOT NULL,
		text TEXT NOT NULL,
		website TEXT,
		email TEXT,
		created_at INTEGER NOT NULL
	)`,
	`CREATE INDEX IF NOT EXISTS comments_post_idx ON comments(post_id)`,
}

func main() {
	if len(os.Args) != 3 {
		fmt.Fprintln(os.Stderr, "usage: service PORT DATADIR")
		os.Exit(2)
	}
	port, dataDir := os.Args[1], os.Args[2]

	if err := os.MkdirAll(dataDir, 0o755); err != nil {
		log.Fatalf("data directory: %v", err)
	}
	dbPath, err := filepath.Abs(filepath.Join(dataDir, "blog.db"))
	if err != nil {
		log.Fatalf("database path: %v", err)
	}
	db, err := sql.Open("sqlite", dbPath)
	if err != nil {
		log.Fatalf("open database: %v", err)
	}
	// A single connection serializes all access and avoids lock errors.
	db.SetMaxOpenConns(1)
	for _, s := range schema {
		if _, err := db.Exec(s); err != nil {
			log.Fatalf("schema: %v", err)
		}
	}

	a := &app{db: db, adminPass: os.Getenv("ADMIN_PASSWORD")}

	ln, err := net.Listen("tcp", net.JoinHostPort("127.0.0.1", port))
	if err != nil {
		log.Fatalf("listen: %v", err)
	}
	srv := &http.Server{Handler: a, ReadHeaderTimeout: 10 * time.Second}
	log.Fatal(srv.Serve(ln))
}

func (a *app) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("X-Content-Type-Options", "nosniff")
	switch {
	case r.URL.Path == "/health":
		if r.Method != http.MethodGet && r.Method != http.MethodHead {
			w.Header().Set("Allow", "GET, HEAD")
			http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
			return
		}
		w.Header().Set("Content-Type", "text/plain; charset=utf-8")
		w.WriteHeader(http.StatusOK)
		io.WriteString(w, "ok\n")
	case r.URL.Path == "/api" || strings.HasPrefix(r.URL.Path, "/api/"):
		a.serveAPI(w, r)
	default:
		a.servePage(w, r)
	}
}

// ---------- API ----------

func (a *app) serveAPI(w http.ResponseWriter, r *http.Request) {
	parts := strings.Split(strings.Trim(r.URL.Path, "/"), "/")
	switch {
	case len(parts) == 2 && parts[1] == "posts":
		switch r.Method {
		case http.MethodPost:
			a.createPost(w, r)
		case http.MethodGet:
			a.listPosts(w, r)
		default:
			apiError(w, http.StatusMethodNotAllowed, "method not allowed")
		}

	case len(parts) == 3 && parts[1] == "posts":
		id, ok := parseID(parts[2])
		switch r.Method {
		case http.MethodGet:
			if !ok {
				apiError(w, http.StatusNotFound, "post not found")
				return
			}
			a.getPost(w, r, id)
		case http.MethodDelete:
			if !a.isAdmin(r) {
				apiError(w, http.StatusUnauthorized, "unauthorized")
				return
			}
			if !ok {
				apiError(w, http.StatusNotFound, "post not found")
				return
			}
			a.deletePost(w, id)
		default:
			apiError(w, http.StatusMethodNotAllowed, "method not allowed")
		}

	case len(parts) == 4 && parts[1] == "posts" && parts[3] == "comments":
		if r.Method != http.MethodPost {
			apiError(w, http.StatusMethodNotAllowed, "method not allowed")
			return
		}
		id, ok := parseID(parts[2])
		if !ok {
			apiError(w, http.StatusNotFound, "post not found")
			return
		}
		a.createComment(w, r, id)

	case len(parts) == 3 && parts[1] == "comments":
		if r.Method != http.MethodDelete {
			apiError(w, http.StatusMethodNotAllowed, "method not allowed")
			return
		}
		if !a.isAdmin(r) {
			apiError(w, http.StatusUnauthorized, "unauthorized")
			return
		}
		id, ok := parseID(parts[2])
		if !ok {
			apiError(w, http.StatusNotFound, "comment not found")
			return
		}
		a.deleteComment(w, id)

	default:
		apiError(w, http.StatusNotFound, "not found")
	}
}

func (a *app) isAdmin(r *http.Request) bool {
	if a.adminPass == "" {
		return false
	}
	got := r.Header.Get("X-Admin-Password")
	return subtle.ConstantTimeCompare([]byte(got), []byte(a.adminPass)) == 1
}

func (a *app) createPost(w http.ResponseWriter, r *http.Request) {
	m, ok := readBody(w, r)
	if !ok {
		return
	}
	title, err := reqString(m, "title", 1, 200)
	if err != nil {
		apiError(w, http.StatusBadRequest, err.Error())
		return
	}
	author, err := reqString(m, "author", 1, 50)
	if err != nil {
		apiError(w, http.StatusBadRequest, err.Error())
		return
	}
	text, err := reqString(m, "text", 1, 10000)
	if err != nil {
		apiError(w, http.StatusBadRequest, err.Error())
		return
	}
	website, err := optWebsite(m)
	if err != nil {
		apiError(w, http.StatusBadRequest, err.Error())
		return
	}
	email, err := optEmail(m)
	if err != nil {
		apiError(w, http.StatusBadRequest, err.Error())
		return
	}

	now := time.Now().UnixMilli()
	res, err := a.db.Exec(
		`INSERT INTO posts (title, author, text, website, email, created_at) VALUES (?, ?, ?, ?, ?, ?)`,
		title, author, text, website, email, now)
	if err != nil {
		serverError(w, err)
		return
	}
	id, err := res.LastInsertId()
	if err != nil {
		serverError(w, err)
		return
	}
	p := post{ID: id, Title: title, Author: author, Text: text, Website: website, Email: email, CreatedAt: now}
	writeJSON(w, http.StatusCreated, postOut(p, false))
}

func (a *app) createComment(w http.ResponseWriter, r *http.Request, postID int64) {
	m, ok := readBody(w, r)
	if !ok {
		return
	}
	author, err := reqString(m, "author", 1, 50)
	if err != nil {
		apiError(w, http.StatusBadRequest, err.Error())
		return
	}
	text, err := reqString(m, "text", 1, 2000)
	if err != nil {
		apiError(w, http.StatusBadRequest, err.Error())
		return
	}
	website, err := optWebsite(m)
	if err != nil {
		apiError(w, http.StatusBadRequest, err.Error())
		return
	}
	email, err := optEmail(m)
	if err != nil {
		apiError(w, http.StatusBadRequest, err.Error())
		return
	}

	tx, err := a.db.Begin()
	if err != nil {
		serverError(w, err)
		return
	}
	defer tx.Rollback()

	var one int
	err = tx.QueryRow(`SELECT 1 FROM posts WHERE id = ?`, postID).Scan(&one)
	if errors.Is(err, sql.ErrNoRows) {
		apiError(w, http.StatusNotFound, "post not found")
		return
	}
	if err != nil {
		serverError(w, err)
		return
	}

	now := time.Now().UnixMilli()
	res, err := tx.Exec(
		`INSERT INTO comments (post_id, author, text, website, email, created_at) VALUES (?, ?, ?, ?, ?, ?)`,
		postID, author, text, website, email, now)
	if err != nil {
		serverError(w, err)
		return
	}
	id, err := res.LastInsertId()
	if err != nil {
		serverError(w, err)
		return
	}
	if err := tx.Commit(); err != nil {
		serverError(w, err)
		return
	}
	c := comment{ID: id, PostID: postID, Author: author, Text: text, Website: website, Email: email, CreatedAt: now}
	writeJSON(w, http.StatusCreated, commentOut(c, false))
}

func (a *app) listPosts(w http.ResponseWriter, r *http.Request) {
	qs := r.URL.Query()

	sortCol := "created_at"
	if qs.Has("sort") {
		switch v := qs.Get("sort"); v {
		case "created_at", "title", "author":
			sortCol = v
		default:
			apiError(w, http.StatusBadRequest, "invalid sort")
			return
		}
	}

	dir := "DESC"
	if qs.Has("order") {
		switch v := qs.Get("order"); v {
		case "desc":
			dir = "DESC"
		case "asc":
			dir = "ASC"
		default:
			apiError(w, http.StatusBadRequest, "invalid order")
			return
		}
	}

	limit := int64(20)
	if qs.Has("limit") {
		n, ok := parseDigits(qs.Get("limit"))
		if !ok || n < 1 || n > 100 {
			apiError(w, http.StatusBadRequest, "invalid limit")
			return
		}
		limit = n
	}

	offset := int64(0)
	if qs.Has("offset") {
		n, ok := parseDigits(qs.Get("offset"))
		if !ok {
			apiError(w, http.StatusBadRequest, "invalid offset")
			return
		}
		offset = n
	}

	hasAuthor := qs.Has("author")
	author := qs.Get("author")
	q := qs.Get("q")
	hasQ := qs.Has("q")

	posts, err := a.queryPosts(hasAuthor, author, hasQ, q, sortCol, dir, int(limit), int(offset))
	if err != nil {
		serverError(w, err)
		return
	}
	admin := a.isAdmin(r)
	out := make([]map[string]any, 0, len(posts))
	for _, p := range posts {
		out = append(out, postOut(p, admin))
	}
	writeJSON(w, http.StatusOK, map[string]any{"posts": out})
}

func (a *app) getPost(w http.ResponseWriter, r *http.Request, id int64) {
	p, cs, err := a.loadPost(id)
	if errors.Is(err, sql.ErrNoRows) {
		apiError(w, http.StatusNotFound, "post not found")
		return
	}
	if err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, postDetail(p, cs, a.isAdmin(r)))
}

func (a *app) deletePost(w http.ResponseWriter, id int64) {
	tx, err := a.db.Begin()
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
		apiError(w, http.StatusNotFound, "post not found")
		return
	}
	if err := tx.Commit(); err != nil {
		serverError(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

func (a *app) deleteComment(w http.ResponseWriter, id int64) {
	res, err := a.db.Exec(`DELETE FROM comments WHERE id = ?`, id)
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
		apiError(w, http.StatusNotFound, "comment not found")
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

// ---------- data access ----------

// queryPosts returns posts filtered by author (exact) and q (title or text,
// case-insensitive), sorted by sortCol and dir with id as tiebreaker.
func (a *app) queryPosts(hasAuthor bool, author string, hasQ bool, q, sortCol, dir string, limit, offset int) ([]post, error) {
	query := `SELECT id, title, author, text, website, email, created_at FROM posts`
	var args []any
	if hasAuthor {
		query += ` WHERE author = ?`
		args = append(args, author)
	}
	query += ` ORDER BY ` + sortCol + ` ` + dir + `, id ` + dir
	if !hasQ {
		query += ` LIMIT ? OFFSET ?`
		args = append(args, limit, offset)
	}

	rows, err := a.db.Query(query, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	needle := strings.ToLower(q)
	result := []post{}
	skipped := 0
	for rows.Next() {
		var p post
		if err := rows.Scan(&p.ID, &p.Title, &p.Author, &p.Text, &p.Website, &p.Email, &p.CreatedAt); err != nil {
			return nil, err
		}
		if hasQ {
			if !strings.Contains(strings.ToLower(p.Title), needle) &&
				!strings.Contains(strings.ToLower(p.Text), needle) {
				continue
			}
			if skipped < offset {
				skipped++
				continue
			}
			if len(result) >= limit {
				break
			}
		}
		result = append(result, p)
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	return result, nil
}

func (a *app) loadPost(id int64) (post, []comment, error) {
	var p post
	err := a.db.QueryRow(
		`SELECT id, title, author, text, website, email, created_at FROM posts WHERE id = ?`, id).
		Scan(&p.ID, &p.Title, &p.Author, &p.Text, &p.Website, &p.Email, &p.CreatedAt)
	if err != nil {
		return p, nil, err
	}

	rows, err := a.db.Query(
		`SELECT id, post_id, author, text, website, email, created_at FROM comments
		 WHERE post_id = ? ORDER BY created_at ASC, id ASC`, id)
	if err != nil {
		return p, nil, err
	}
	defer rows.Close()

	comments := []comment{}
	for rows.Next() {
		var c comment
		if err := rows.Scan(&c.ID, &c.PostID, &c.Author, &c.Text, &c.Website, &c.Email, &c.CreatedAt); err != nil {
			return p, nil, err
		}
		comments = append(comments, c)
	}
	if err := rows.Err(); err != nil {
		return p, nil, err
	}
	return p, comments, nil
}

// ---------- output shaping ----------

func nullStr(n sql.NullString) any {
	if n.Valid {
		return n.String
	}
	return nil
}

func postOut(p post, admin bool) map[string]any {
	m := map[string]any{
		"id":         p.ID,
		"title":      p.Title,
		"author":     p.Author,
		"text":       p.Text,
		"website":    nullStr(p.Website),
		"created_at": p.CreatedAt,
	}
	if admin {
		m["email"] = nullStr(p.Email)
	}
	return m
}

func commentOut(c comment, admin bool) map[string]any {
	m := map[string]any{
		"id":         c.ID,
		"post_id":    c.PostID,
		"author":     c.Author,
		"text":       c.Text,
		"website":    nullStr(c.Website),
		"created_at": c.CreatedAt,
	}
	if admin {
		m["email"] = nullStr(c.Email)
	}
	return m
}

func postDetail(p post, cs []comment, admin bool) map[string]any {
	m := postOut(p, admin)
	list := make([]any, 0, len(cs))
	for _, c := range cs {
		list = append(list, commentOut(c, admin))
	}
	m["comments"] = list
	return m
}

// ---------- input validation ----------

func readBody(w http.ResponseWriter, r *http.Request) (map[string]json.RawMessage, bool) {
	data, err := io.ReadAll(http.MaxBytesReader(w, r.Body, maxBodyBytes))
	if err != nil {
		var mbe *http.MaxBytesError
		if errors.As(err, &mbe) {
			apiError(w, http.StatusRequestEntityTooLarge, "request body too large")
		} else {
			apiError(w, http.StatusBadRequest, "cannot read request body")
		}
		return nil, false
	}
	var m map[string]json.RawMessage
	if err := json.Unmarshal(data, &m); err != nil || m == nil {
		apiError(w, http.StatusBadRequest, "body must be a JSON object")
		return nil, false
	}
	return m, true
}

func isJSONNull(raw json.RawMessage) bool {
	return strings.TrimSpace(string(raw)) == "null"
}

// getStr returns the string value of key; present is false when the key is
// missing or null.
func getStr(m map[string]json.RawMessage, key string) (string, bool, error) {
	raw, ok := m[key]
	if !ok || isJSONNull(raw) {
		return "", false, nil
	}
	var s string
	if err := json.Unmarshal(raw, &s); err != nil {
		return "", false, fmt.Errorf("%s must be a string", key)
	}
	return s, true, nil
}

func reqString(m map[string]json.RawMessage, key string, min, max int) (string, error) {
	s, ok, err := getStr(m, key)
	if err != nil {
		return "", err
	}
	if !ok {
		return "", fmt.Errorf("missing %s", key)
	}
	n := utf8.RuneCountInString(s)
	if n < min || n > max {
		return "", fmt.Errorf("%s must be %d to %d characters", key, min, max)
	}
	return s, nil
}

func optWebsite(m map[string]json.RawMessage) (sql.NullString, error) {
	s, ok, err := getStr(m, "website")
	if err != nil {
		return sql.NullString{}, err
	}
	if !ok {
		return sql.NullString{}, nil
	}
	if utf8.RuneCountInString(s) > 300 {
		return sql.NullString{}, errors.New("website must be at most 300 characters")
	}
	if !strings.HasPrefix(s, "http://") && !strings.HasPrefix(s, "https://") {
		return sql.NullString{}, errors.New("website must begin with http:// or https://")
	}
	return sql.NullString{String: s, Valid: true}, nil
}

func optEmail(m map[string]json.RawMessage) (sql.NullString, error) {
	s, ok, err := getStr(m, "email")
	if err != nil {
		return sql.NullString{}, err
	}
	if !ok {
		return sql.NullString{}, nil
	}
	if utf8.RuneCountInString(s) > 100 {
		return sql.NullString{}, errors.New("email must be at most 100 characters")
	}
	return sql.NullString{String: s, Valid: true}, nil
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

// ---------- responses ----------

func writeJSON(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(v)
}

func apiError(w http.ResponseWriter, status int, msg string) {
	writeJSON(w, status, map[string]string{"error": msg})
}

func serverError(w http.ResponseWriter, err error) {
	log.Printf("internal error: %v", err)
	apiError(w, http.StatusInternalServerError, "internal error")
}

func writeHTML(w http.ResponseWriter, status int, s string) {
	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	w.WriteHeader(status)
	io.WriteString(w, s)
}

func pageError(w http.ResponseWriter, err error) {
	log.Printf("internal error: %v", err)
	http.Error(w, "internal error", http.StatusInternalServerError)
}

func notFoundPage(w http.ResponseWriter) {
	writeHTML(w, http.StatusNotFound,
		"<!DOCTYPE html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n<title>Not found</title>\n</head>\n<body>\n<h1>Not found</h1>\n<p><a href=\"/\">Back to the blog</a></p>\n</body>\n</html>\n")
}

// ---------- HTML pages ----------

func (a *app) servePage(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet && r.Method != http.MethodHead {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	switch {
	case r.URL.Path == "/":
		a.homePage(w, r)
	case strings.HasPrefix(r.URL.Path, "/posts/"):
		id, ok := parseID(strings.TrimPrefix(r.URL.Path, "/posts/"))
		if !ok {
			notFoundPage(w)
			return
		}
		a.postPage(w, id)
	default:
		notFoundPage(w)
	}
}

func (a *app) homePage(w http.ResponseWriter, r *http.Request) {
	q := r.URL.Query().Get("q")
	searching := q != ""

	posts, err := a.queryPosts(false, "", searching, q, "created_at", "DESC", 20, 0)
	if err != nil {
		pageError(w, err)
		return
	}

	var b strings.Builder
	b.WriteString("<!DOCTYPE html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n<title>Blog</title>\n</head>\n<body>\n")
	b.WriteString("<h1><a href=\"/\">Blog</a></h1>\n")
	b.WriteString("<form method=\"get\" action=\"/\"><input type=\"text\" name=\"q\" value=\"")
	b.WriteString(html.EscapeString(q))
	b.WriteString("\"> <button type=\"submit\">Search</button></form>\n")
	if searching {
		b.WriteString("<p>Results for: ")
		b.WriteString(html.EscapeString(q))
		b.WriteString("</p>\n")
	}
	if len(posts) == 0 {
		b.WriteString("<p>No posts.</p>\n")
	}
	b.WriteString("<ul>\n")
	for _, p := range posts {
		fmt.Fprintf(&b, "<li><a href=\"/posts/%d\">%s</a> by %s</li>\n",
			p.ID, html.EscapeString(p.Title), html.EscapeString(p.Author))
	}
	b.WriteString("</ul>\n</body>\n</html>\n")
	writeHTML(w, http.StatusOK, b.String())
}

func (a *app) postPage(w http.ResponseWriter, id int64) {
	p, cs, err := a.loadPost(id)
	if errors.Is(err, sql.ErrNoRows) {
		notFoundPage(w)
		return
	}
	if err != nil {
		pageError(w, err)
		return
	}

	data, err := json.Marshal(postDetail(p, cs, false))
	if err != nil {
		pageError(w, err)
		return
	}

	var b strings.Builder
	b.WriteString("<!DOCTYPE html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n<title>")
	b.WriteString(html.EscapeString(p.Title))
	b.WriteString("</title>\n<meta name=\"description\" content=\"")
	b.WriteString(html.EscapeString(firstRunes(p.Text, 150)))
	b.WriteString("\">\n</head>\n<body>\n")
	b.WriteString("<p><a href=\"/\">Blog</a></p>\n")
	b.WriteString("<h1>")
	b.WriteString(html.EscapeString(p.Title))
	b.WriteString("</h1>\n<p>by ")
	b.WriteString(authorHTML(p.Author, p.Website))
	b.WriteString("</p>\n<div class=\"text\">")
	b.WriteString(textHTML(p.Text))
	b.WriteString("</div>\n<h2>Comments</h2>\n")
	if len(cs) == 0 {
		b.WriteString("<p>No comments yet.</p>\n")
	}
	for _, c := range cs {
		b.WriteString("<div class=\"comment\">\n<p>")
		b.WriteString(authorHTML(c.Author, c.Website))
		b.WriteString(":</p>\n<div>")
		b.WriteString(textHTML(c.Text))
		b.WriteString("</div>\n</div>\n")
	}
	b.WriteString("<script type=\"application/json\" id=\"post-data\">")
	b.Write(data) // json.Marshal escapes <, > and & so the script cannot be broken out of
	b.WriteString("</script>\n</body>\n</html>\n")
	writeHTML(w, http.StatusOK, b.String())
}

func authorHTML(name string, website sql.NullString) string {
	esc := html.EscapeString(name)
	if website.Valid {
		return "<a href=\"" + html.EscapeString(website.String) + "\">" + esc + "</a>"
	}
	return esc
}

func textHTML(s string) string {
	s = html.EscapeString(s)
	s = strings.ReplaceAll(s, "\r\n", "\n")
	s = strings.ReplaceAll(s, "\r", "\n")
	return strings.ReplaceAll(s, "\n", "<br>")
}

// firstRunes returns the first n characters (runes) of s.
func firstRunes(s string, n int) string {
	i := 0
	for idx := range s {
		if i == n {
			return s[:idx]
		}
		i++
	}
	return s
}
```