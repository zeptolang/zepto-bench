```go
package main

import (
	"bytes"
	"crypto/rand"
	"crypto/sha256"
	"database/sql"
	"encoding/json"
	"fmt"
	"html/template"
	"io"
	"log"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"runtime/debug"
	"strconv"
	"strings"
	"time"
	"unicode/utf8"

	"golang.org/x/crypto/bcrypt"
	_ "modernc.org/sqlite"
)

const schema = `
CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, password TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tokens (hash TEXT PRIMARY KEY, user_id INTEGER REFERENCES users ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS quizzes (id INTEGER PRIMARY KEY, owner_id INTEGER REFERENCES users ON DELETE CASCADE,
	title TEXT NOT NULL, category TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'draft');
CREATE TABLE IF NOT EXISTS questions (id INTEGER PRIMARY KEY, quiz_id INTEGER REFERENCES quizzes ON DELETE CASCADE,
	text TEXT NOT NULL, options TEXT NOT NULL, correct INTEGER NOT NULL, points INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS games (id INTEGER PRIMARY KEY, quiz_id INTEGER REFERENCES quizzes ON DELETE CASCADE,
	user_id INTEGER REFERENCES users ON DELETE CASCADE, status TEXT NOT NULL, score INTEGER NOT NULL DEFAULT 0,
	answered INTEGER NOT NULL DEFAULT 0, streak INTEGER NOT NULL DEFAULT 0, finished INTEGER NOT NULL DEFAULT 0,
	UNIQUE (quiz_id, user_id));`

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

var db *sql.DB

// Querier is implemented by *sql.DB and *sql.Tx.
type Querier interface {
	Query(query string, args ...any) (*sql.Rows, error)
	QueryRow(query string, args ...any) *sql.Row
	Exec(query string, args ...any) (sql.Result, error)
}

type Req struct {
	*http.Request
	Querier
	User      int64
	TokenHash string
	Body      []byte
}

// Page is rendered as HTML instead of JSON.
type Page struct{ Data any }

var pageTmpl = template.Must(template.New("page").Parse(`<!doctype html><meta charset="utf-8"><title>{{.Quiz.Title}}</title>
<h1>{{.Quiz.Title}}</h1>
<p>Category: {{.Quiz.Category}}, author: {{.Quiz.Author}}</p>
<ol>{{range .Ranking}}<li>{{.Player}}: {{.Score}}</li>{{end}}</ol>`))

// serve registers a handler. auth: needs a bearer token. tx: runs in one transaction.
func serve(pattern string, status int, auth, tx bool, f func(c *Req) any) {
	http.HandleFunc(pattern, func(w http.ResponseWriter, r *http.Request) {
		send := func(status int, v any) {
			if status == http.StatusNoContent {
				w.WriteHeader(status)
				return
			}
			w.Header().Set("Content-Type", "application/json")
			w.WriteHeader(status)
			json.NewEncoder(w).Encode(v)
		}
		defer func() {
			e := recover()
			if err, ok := e.(Error); ok {
				send(err.Status, err)
			} else if e != nil {
				log.Println(pattern, e, string(debug.Stack()))
				send(http.StatusInternalServerError, Error{Status: 500, Message: "internal error"})
			}
		}()
		body, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 1<<20))
		require(err == nil, 413, "body over 1 MB")
		c := &Req{Request: r, Body: body}
		var t *sql.Tx
		if tx {
			t = must(db.BeginTx(r.Context(), nil))
			defer t.Rollback()
			c.Querier = t
		} else {
			c.Querier = db
		}
		if auth {
			token, ok := strings.CutPrefix(r.Header.Get("Authorization"), "Bearer ")
			require(ok, 401, "log in first")
			c.TokenHash = sha(token)
			err := c.QueryRow("SELECT user_id FROM tokens WHERE hash = ?", c.TokenHash).Scan(&c.User)
			require(err != sql.ErrNoRows, 401, "log in first")
			check(err)
		}
		out := f(c)
		if t != nil {
			check(t.Commit())
		}
		if p, ok := out.(Page); ok {
			var buf bytes.Buffer
			check(pageTmpl.Execute(&buf, p.Data))
			w.Header().Set("Content-Security-Policy", "default-src 'none'")
			w.Header().Set("Content-Type", "text/html; charset=utf-8")
			w.WriteHeader(status)
			w.Write(buf.Bytes())
			return
		}
		send(status, out)
	})
}

// object parses the body as a JSON object; keys keep their raw values.
type object map[string]json.RawMessage

func (c *Req) object() object {
	var m object
	require(json.Unmarshal(c.Body, &m) == nil && m != nil, 400, "body must be a JSON object")
	return m
}

func isNull(raw json.RawMessage) bool {
	return string(bytes.TrimSpace(raw)) == "null"
}

// required: missing, null or wrong type gives 400.
func required[T any](o object, key string) T {
	var v T
	raw, ok := o[key]
	require(ok && !isNull(raw) && json.Unmarshal(raw, &v) == nil, 400, key+" missing or wrong type")
	return v
}

// optional: absent gives def; null or wrong type gives 400.
func optional[T any](o object, key string, def T) T {
	raw, ok := o[key]
	if !ok {
		return def
	}
	var v T
	require(!isNull(raw) && json.Unmarshal(raw, &v) == nil, 400, key+" wrong type")
	return v
}

func (c *Req) id(name string) int64 {
	n, _ := strconv.ParseInt(c.PathValue(name), 10, 64)
	return n
}

func (c *Req) exec(query string, args ...any) {
	_, err := c.Exec(query, args...)
	check(err)
}

// insert returns the new id.
func (c *Req) insert(query string, args ...any) int64 {
	var id int64
	check(c.QueryRow(query+" RETURNING id", args...).Scan(&id))
	return id
}

// insertOnce returns the new id; a UNIQUE conflict gives 409.
func (c *Req) insertOnce(conflict, query string, args ...any) int64 {
	var id int64
	err := c.QueryRow(query+" ON CONFLICT DO NOTHING RETURNING id", args...).Scan(&id)
	require(err != sql.ErrNoRows, 409, conflict)
	check(err)
	return id
}

func length(s string, lo, hi int) bool {
	n := utf8.RuneCountInString(s)
	return lo <= n && n <= hi
}

func sha(s string) string {
	return fmt.Sprintf("%x", sha256.Sum256([]byte(s)))
}

// bcrypt refuses over 72 bytes, hence sha.
func hashPassword(password string) string {
	return string(must(bcrypt.GenerateFromPassword([]byte(sha(password)), bcrypt.DefaultCost)))
}

var dummyHash = hashPassword("nobody")

// --- accounts

var usernameRe = regexp.MustCompile(`^[A-Za-z0-9_-]{3,30}$`)

func register(c *Req) any {
	o := c.object()
	username := required[string](o, "username")
	password := required[string](o, "password")
	require(usernameRe.MatchString(username), 400, "username: 3-30 letters, digits, _ or -")
	require(length(password, 8, 100), 400, "password: 8-100 characters")
	h := hashPassword(password) // outside any transaction
	id := c.insertOnce("username is taken", "INSERT INTO users (name, password) VALUES (?, ?)", username, h)
	return map[string]any{"id": id, "username": username}
}

func login(c *Req) any {
	o := c.object()
	username := required[string](o, "username")
	password := required[string](o, "password")
	var id int64
	var stored string
	err := c.QueryRow("SELECT id, password FROM users WHERE name = ?", username).Scan(&id, &stored)
	if err != nil {
		stored = dummyHash
	}
	match := bcrypt.CompareHashAndPassword([]byte(stored), []byte(sha(password))) == nil
	require(err == nil && match, 401, "wrong username or password")
	token := rand.Text()
	c.exec("INSERT INTO tokens (hash, user_id) VALUES (?, ?)", sha(token), id)
	return map[string]string{"token": token}
}

func logout(c *Req) any {
	c.exec("DELETE FROM tokens WHERE hash = ?", c.TokenHash)
	return nil
}

// --- quizzes

var categories = map[string]bool{"history": true, "science": true, "sport": true, "music": true, "other": true}

type Quiz struct {
	ID        int64  `json:"id"`
	Title     string `json:"title"`
	Category  string `json:"category"`
	Status    string `json:"status"`
	Author    string `json:"author"`
	Questions int64  `json:"questions"`
	Plays     int64  `json:"plays"`
	OwnerID   int64  `json:"-"`
}

const quizSelect = `SELECT q.id, q.title, q.category, q.status, u.name, q.owner_id,
	(SELECT count(*) FROM questions WHERE quiz_id = q.id) AS questions,
	(SELECT count(*) FROM games WHERE quiz_id = q.id AND status = 'finished') AS plays
	FROM quizzes q JOIN users u ON u.id = q.owner_id `

func (c *Req) quizzes(query string, args ...any) []Quiz {
	rows := must(c.Query(query, args...))
	defer rows.Close()
	out := []Quiz{}
	for rows.Next() {
		var q Quiz
		check(rows.Scan(&q.ID, &q.Title, &q.Category, &q.Status, &q.Author, &q.OwnerID, &q.Questions, &q.Plays))
		out = append(out, q)
	}
	check(rows.Err())
	return out
}

func (c *Req) quiz(id int64) Quiz {
	qs := c.quizzes(quizSelect+"WHERE q.id = ?", id)
	require(len(qs) == 1, 404, "quiz not found")
	return qs[0]
}

// findQuiz: a draft exists only for its author.
func (c *Req) findQuiz(id int64) Quiz {
	q := c.quiz(id)
	require(q.Status != "draft" || q.OwnerID == c.User, 404, "quiz not found")
	return q
}

// ownQuiz: only the author may act on the quiz.
func (c *Req) ownQuiz(id int64) Quiz {
	q := c.findQuiz(id)
	require(q.OwnerID == c.User, 403, "not your quiz")
	return q
}

func createQuiz(c *Req) any {
	o := c.object()
	title := required[string](o, "title")
	category := required[string](o, "category")
	require(length(title, 1, 80), 400, "title: 1 to 80 characters")
	require(categories[category], 400, "category: history, science, sport, music or other")
	id := c.insert("INSERT INTO quizzes (owner_id, title, category) VALUES (?, ?, ?)", c.User, title, category)
	return c.quiz(id)
}

func listQuizzes(c *Req) any {
	q := c.URL.Query()
	category := q.Get("category")
	require(category == "" || categories[category], 400, "invalid category")
	orders := map[string]string{
		"":      "q.title, q.id",
		"title": "q.title, q.id",
		"plays": "plays DESC, q.title, q.id",
	}
	order, ok := orders[q.Get("sort")]
	require(ok, 400, "sort: title or plays")
	query := quizSelect + "WHERE q.status = 'published'"
	args := []any{}
	if category != "" {
		query += " AND q.category = ?"
		args = append(args, category)
	}
	all := c.quizzes(query+" ORDER BY "+order, args...)
	search := strings.ToLower(q.Get("q"))
	out := []Quiz{}
	for _, quiz := range all {
		if strings.Contains(strings.ToLower(quiz.Title), search) {
			out = append(out, quiz)
		}
	}
	return out
}

func myQuizzes(c *Req) any {
	return c.quizzes(quizSelect+"WHERE q.owner_id = ? ORDER BY q.id", c.User)
}

func deleteQuiz(c *Req) any {
	quiz := c.ownQuiz(c.id("id"))
	c.exec("DELETE FROM games WHERE quiz_id = ?", quiz.ID)
	c.exec("DELETE FROM questions WHERE quiz_id = ?", quiz.ID)
	c.exec("DELETE FROM quizzes WHERE id = ?", quiz.ID)
	return nil
}

func publish(c *Req) any {
	quiz := c.ownQuiz(c.id("id"))
	require(quiz.Status == "draft", 409, "already published")
	require(quiz.Questions > 0, 409, "quiz has no questions")
	c.exec("UPDATE quizzes SET status = 'published' WHERE id = ?", quiz.ID)
	return c.quiz(quiz.ID)
}

// --- questions

type Question struct {
	ID      int64    `json:"id"`
	Text    string   `json:"text"`
	Options []string `json:"options"`
	Correct int64    `json:"correct"`
	Points  int64    `json:"points"`
}

func (c *Req) questions(quizID int64) []Question {
	rows := must(c.Query("SELECT id, text, options, correct, points FROM questions WHERE quiz_id = ? ORDER BY id", quizID))
	defer rows.Close()
	out := []Question{}
	for rows.Next() {
		var q Question
		var options string
		check(rows.Scan(&q.ID, &q.Text, &options, &q.Correct, &q.Points))
		check(json.Unmarshal([]byte(options), &q.Options))
		out = append(out, q)
	}
	check(rows.Err())
	return out
}

func addQuestion(c *Req) any {
	quiz := c.ownQuiz(c.id("id"))
	o := c.object()
	text := required[string](o, "text")
	options := required[[]string](o, "options")
	correct := required[int64](o, "correct")
	points := optional(o, "points", int64(1))
	require(length(text, 1, 300), 400, "text: 1 to 300 characters")
	require(len(options) >= 2 && len(options) <= 6, 400, "options: 2 to 6")
	seen := map[string]bool{}
	for _, option := range options {
		require(length(option, 1, 100) && !seen[option], 400, "options: 1 to 100 characters, all different")
		seen[option] = true
	}
	require(correct >= 0 && correct < int64(len(options)), 400, "correct: no such option")
	require(points >= 1 && points <= 10, 400, "points: 1 to 10")
	require(quiz.Status == "draft", 409, "quiz is published")
	encoded := must(json.Marshal(options))
	id := c.insert("INSERT INTO questions (quiz_id, text, options, correct, points) VALUES (?, ?, ?, ?, ?)",
		quiz.ID, text, string(encoded), correct, points)
	return Question{ID: id, Text: text, Options: options, Correct: correct, Points: points}
}

func listQuestions(c *Req) any {
	quiz := c.ownQuiz(c.id("id"))
	return c.questions(quiz.ID)
}

func deleteQuestion(c *Req) any {
	quiz := c.ownQuiz(c.id("id"))
	questionID := c.id("question_id")
	var n int64
	check(c.QueryRow("SELECT count(*) FROM questions WHERE id = ? AND quiz_id = ?", questionID, quiz.ID).Scan(&n))
	require(n == 1, 404, "question not found")
	require(quiz.Status == "draft", 409, "quiz is published")
	c.exec("DELETE FROM questions WHERE id = ?", questionID)
	return nil
}

// --- games

type PlayQuestion struct {
	ID      int64    `json:"id"`
	Text    string   `json:"text"`
	Options []string `json:"options"`
	Points  int64    `json:"points"`
}

type Game struct {
	ID       int64          `json:"id"`
	QuizID   int64          `json:"quiz_id"`
	Status   string         `json:"status"`
	Score    int64          `json:"score"`
	Question *PlayQuestion `json:"question"`
}

type gameState struct {
	ID, QuizID, UserID                int64
	Status                            string
	Score, Answered, Streak, Finished int64
}

const gameSelect = "SELECT id, quiz_id, user_id, status, score, answered, streak, finished FROM games "

func (c *Req) gameStates(query string, args ...any) []gameState {
	rows := must(c.Query(query, args...))
	defer rows.Close()
	out := []gameState{}
	for rows.Next() {
		var g gameState
		check(rows.Scan(&g.ID, &g.QuizID, &g.UserID, &g.Status, &g.Score, &g.Answered, &g.Streak, &g.Finished))
		out = append(out, g)
	}
	check(rows.Err())
	return out
}

func (c *Req) loadGame(id int64) gameState {
	gs := c.gameStates(gameSelect+"WHERE id = ?", id)
	require(len(gs) == 1, 404, "game not found")
	return gs[0]
}

func (c *Req) ownGame(id int64) gameState {
	g := c.loadGame(id)
	require(g.UserID == c.User, 403, "not your game")
	return g
}

// current returns the question to answer now.
func (c *Req) current(g gameState) (Question, bool) {
	var q Question
	var options string
	err := c.QueryRow("SELECT id, text, options, correct, points FROM questions WHERE quiz_id = ? ORDER BY id LIMIT 1 OFFSET ?",
		g.QuizID, g.Answered).Scan(&q.ID, &q.Text, &options, &q.Correct, &q.Points)
	if err == sql.ErrNoRows {
		return q, false
	}
	check(err)
	check(json.Unmarshal([]byte(options), &q.Options))
	return q, true
}

func (c *Req) view(g gameState) Game {
	out := Game{ID: g.ID, QuizID: g.QuizID, Status: g.Status, Score: g.Score}
	if g.Status == "playing" {
		if q, ok := c.current(g); ok {
			out.Question = &PlayQuestion{ID: q.ID, Text: q.Text, Options: q.Options, Points: q.Points}
		}
	}
	return out
}

func startGame(c *Req) any {
	quiz := c.findQuiz(c.id("id"))
	require(quiz.OwnerID != c.User, 409, "you cannot play your own quiz")
	require(quiz.Status == "published", 409, "quiz is not published")
	id := c.insertOnce("you have played this quiz",
		"INSERT INTO games (quiz_id, user_id, status) VALUES (?, ?, 'playing')", quiz.ID, c.User)
	return c.view(c.loadGame(id))
}

func answer(c *Req) any {
	g := c.ownGame(c.id("id"))
	o := c.object()
	questionID := required[int64](o, "question_id")
	choice := required[int64](o, "answer")
	require(g.Status == "playing", 409, "game is finished")
	q, ok := c.current(g)
	require(ok && q.ID == questionID, 409, "not the question to answer now")
	require(choice >= 0 && choice < int64(len(q.Options)), 400, "answer: no such option")

	correct := choice == q.Correct
	streak, score := int64(0), g.Score
	if correct {
		streak = g.Streak + 1
		score += q.Points
		if streak >= 3 {
			score++
		}
	}
	g.Answered++
	g.Streak = streak
	g.Score = score

	var total int64
	check(c.QueryRow("SELECT count(*) FROM questions WHERE quiz_id = ?", g.QuizID).Scan(&total))
	if g.Answered == total {
		g.Status = "finished"
		check(c.QueryRow("SELECT COALESCE(MAX(finished), 0) + 1 FROM games").Scan(&g.Finished))
	}
	c.exec("UPDATE games SET status = ?, score = ?, answered = ?, streak = ?, finished = ? WHERE id = ?",
		g.Status, g.Score, g.Answered, g.Streak, g.Finished, g.ID)
	return map[string]any{"correct": correct, "game": c.view(g)}
}

func getGame(c *Req) any {
	return c.view(c.ownGame(c.id("id")))
}

func listGames(c *Req) any {
	out := []Game{}
	for _, g := range c.gameStates(gameSelect+"WHERE user_id = ? ORDER BY id DESC", c.User) {
		out = append(out, c.view(g))
	}
	return out
}

// --- ranking

type Rank struct {
	Rank   int64  `json:"rank"`
	Player string `json:"player"`
	Score  int64  `json:"score"`
}

func (c *Req) ranking(quizID int64) []Rank {
	rows := must(c.Query(`SELECT u.name, g.score FROM games g JOIN users u ON u.id = g.user_id
		WHERE g.quiz_id = ? AND g.status = 'finished' ORDER BY g.score DESC, g.finished ASC`, quizID))
	defer rows.Close()
	out := []Rank{}
	for rows.Next() {
		var r Rank
		check(rows.Scan(&r.Player, &r.Score))
		if len(out) == 0 || r.Score != out[len(out)-1].Score {
			r.Rank = int64(len(out) + 1)
		} else {
			r.Rank = out[len(out)-1].Rank
		}
		out = append(out, r)
	}
	check(rows.Err())
	return out
}

func getRanking(c *Req) any {
	quiz := c.findQuiz(c.id("id"))
	return c.ranking(quiz.ID)
}

type pageData struct {
	Quiz    Quiz
	Ranking []Rank
}

func quizPage(c *Req) any {
	quiz := c.findQuiz(c.id("id"))
	require(quiz.Status == "published", 404, "quiz not found")
	ranking := c.ranking(quiz.ID)
	if len(ranking) > 10 {
		ranking = ranking[:10]
	}
	return Page{Data: pageData{Quiz: quiz, Ranking: ranking}}
}

// --- main

func notFound(c *Req) any {
	panic(Error{404, "not found"})
}

func main() {
	dir := os.Args[2]
	check(os.MkdirAll(dir, 0o755))
	var err error
	db, err = sql.Open("sqlite", "file:"+filepath.Join(dir, "data.db")+
		"?_txlock=immediate&_pragma=busy_timeout(20000)&_pragma=journal_mode(WAL)"+
		"&_pragma=synchronous(NORMAL)&_pragma=foreign_keys(1)")
	check(err)
	_, err = db.Exec(schema)
	check(err)

	serve("/", 404, false, false, notFound)
	serve("GET /health", 200, false, false, func(c *Req) any { return "ok" })
	serve("POST /register", 201, false, false, register)
	serve("POST /login", 200, false, false, login)
	serve("POST /logout", 204, true, true, logout)
	serve("POST /quizzes", 201, true, true, createQuiz)
	serve("GET /quizzes", 200, true, true, listQuizzes)
	serve("GET /quizzes/mine", 200, true, true, func(c *Req) any { return myQuizzes(c) })
	serve("POST /quizzes/{id}/questions", 201, true, true, addQuestion)
	serve("GET /quizzes/{id}/questions", 200, true, true, listQuestions)
	serve("DELETE /quizzes/{id}/questions/{question_id}", 204, true, true, deleteQuestion)
	serve("POST /quizzes/{id}/publish", 200, true, true, publish)
	serve("DELETE /quizzes/{id}", 204, true, true, deleteQuiz)
	serve("POST /quizzes/{id}/games", 201, true, true, startGame)
	serve("POST /games/{id}/answers", 200, true, true, answer)
	serve("GET /games/{id}", 200, true, true, getGame)
	serve("GET /games", 200, true, true, listGames)
	serve("GET /quizzes/{id}/ranking", 200, true, true, getRanking)
	serve("GET /quizzes/{id}/page", 200, false, true, quizPage)

	log.Fatal((&http.Server{Addr: "127.0.0.1:" + os.Args[1], ReadTimeout: time.Minute}).ListenAndServe())
}
```