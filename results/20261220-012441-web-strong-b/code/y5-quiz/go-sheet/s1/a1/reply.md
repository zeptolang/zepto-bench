```go
package main

import (
	"cmp"
	"crypto/rand"
	"crypto/sha256"
	"database/sql"
	"database/sql/driver"
	"encoding/json/v2"
	"fmt"
	"html/template"
	"io"
	"log"
	"net/http"
	"os"
	"reflect"
	"regexp"
	"runtime/debug"
	"strconv"
	"strings"
	"time"
	"unicode/utf8"

	"golang.org/x/crypto/bcrypt"
	"modernc.org/sqlite"
)

const schema = `
CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, password TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tokens (hash TEXT PRIMARY KEY, user_id INTEGER REFERENCES users ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS quizzes (id INTEGER PRIMARY KEY, author_id INTEGER REFERENCES users ON DELETE CASCADE,
	title TEXT NOT NULL, category TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'draft');
CREATE TABLE IF NOT EXISTS questions (id INTEGER PRIMARY KEY, quiz_id INTEGER REFERENCES quizzes ON DELETE CASCADE,
	text TEXT NOT NULL, options TEXT NOT NULL, correct INTEGER NOT NULL, points INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS games (id INTEGER PRIMARY KEY, quiz_id INTEGER REFERENCES quizzes ON DELETE CASCADE,
	player_id INTEGER REFERENCES users ON DELETE CASCADE, status TEXT NOT NULL DEFAULT 'playing',
	score INTEGER NOT NULL DEFAULT 0, streak INTEGER NOT NULL DEFAULT 0, answered INTEGER NOT NULL DEFAULT 0,
	seq INTEGER NOT NULL DEFAULT 0, UNIQUE (quiz_id, player_id));
CREATE INDEX IF NOT EXISTS questions_quiz ON questions (quiz_id);
CREATE INDEX IF NOT EXISTS games_seq ON games (seq);`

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
	User int64
	Body []byte
}

type Page struct {
	*template.Template
	Data any
}

var db *sql.DB

// handle runs f in one transaction: BEGIN IMMEDIATE if login and not GET.
func handle(pattern string, status int, login bool, f func(c *Req) any) {
	http.HandleFunc(pattern, func(w http.ResponseWriter, r *http.Request) {
		send := func(status int, v any) {
			if status == 204 {
				w.WriteHeader(status)
				return
			}
			w.Header().Set("Content-Type", "application/json")
			w.WriteHeader(status)
			json.MarshalWrite(w, v)
		}
		defer func() {
			e := recover()
			if err, ok := e.(Error); ok {
				send(err.Status, err)
			} else if e != nil {
				log.Println(pattern, e, string(debug.Stack()))
				send(500, Error{Message: "internal error"})
			}
		}()
		body, err := io.ReadAll(http.MaxBytesReader(nil, r.Body, 1<<20))
		if err != nil {
			io.CopyN(io.Discard, r.Body, 32<<20)
			panic(Error{413, "body over 1 MB"})
		}
		c := &Req{Request: r, Body: body}
		if login {
			token := strings.TrimPrefix(r.Header.Get("Authorization"), "Bearer ")
			err := db.QueryRow("SELECT user_id FROM tokens WHERE hash = ?", sha(token)).Scan(&c.User)
			require(err == nil, 401, "log in first")
		}
		c.Tx = must(db.BeginTx(r.Context(), &sql.TxOptions{ReadOnly: !login || r.Method == "GET"}))
		defer c.Rollback()
		out := f(c)
		check(c.Commit())
		if page, ok := out.(Page); ok {
			w.Header().Set("Content-Security-Policy", "default-src 'none'")
			w.Header().Set("Content-Type", "text/html; charset=utf-8")
			check(page.Execute(w, page.Data))
			return
		}
		send(status, out)
	})
}

// Missing fields keep their value.
func (c *Req) read(v any) {
	err := json.Unmarshal(c.Body, v, json.MatchCaseInsensitiveNames(true))
	require(err == nil, 400, "invalid JSON or wrong type")
}

func (c *Req) id(name string) int64 {
	n, _ := strconv.ParseInt(c.PathValue(name), 10, 64)
	return n
}

// insert returns the new id; a UNIQUE conflict gives 409.
func (c *Req) insert(conflict, query string, args ...any) (id int64) {
	err := c.QueryRow(query+" ON CONFLICT DO NOTHING RETURNING rowid", args...).Scan(&id)
	require(err != sql.ErrNoRows, 409, conflict)
	check(err)
	return id
}

// list reads rows into structs, columns in field order.
func list[T any](c *Req, query string, args ...any) (out []T) {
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

func sha(s string) string {
	return fmt.Sprintf("%x", sha256.Sum256([]byte(s)))
}

// bcrypt refuses over 72 bytes, hence sha.
func hash(password string) string {
	return string(must(bcrypt.GenerateFromPassword([]byte(sha(password)), bcrypt.DefaultCost)))
}

// --- accounts

var username = regexp.MustCompile(`^[A-Za-z0-9_-]{3,30}$`)
var nobody = hash("nobody")

func (c *Req) credentials() (in struct{ Username, Password string }) {
	c.read(&in)
	require(username.MatchString(in.Username) && length(in.Password, 8, 100), 400, "invalid username or password")
	return in
}

func register(c *Req) any {
	in := c.credentials()
	id := c.insert("username is taken", "INSERT INTO users (name, password) VALUES (?, ?)", in.Username, hash(in.Password))
	return map[string]any{"id": id, "username": in.Username}
}

func login(c *Req) any {
	in := c.credentials()
	id, stored, token := int64(0), nobody, rand.Text()
	c.QueryRow("SELECT id, password FROM users WHERE name = ?", in.Username).Scan(&id, &stored)
	err := bcrypt.CompareHashAndPassword([]byte(stored), []byte(sha(in.Password)))
	require(err == nil, 401, "wrong username or password")
	c.insert("", "INSERT INTO tokens VALUES (?, ?)", sha(token), id)
	return map[string]any{"token": token}
}

func logout(c *Req) any {
	token := strings.TrimPrefix(c.Header.Get("Authorization"), "Bearer ")
	must(c.Exec("DELETE FROM tokens WHERE hash = ?", sha(token)))
	return nil
}

// --- quizzes

var categories = map[string]bool{"history": true, "science": true, "sport": true, "music": true, "other": true}

type Quiz struct {
	ID        int64  `json:"id"`
	AuthorID  int64  `json:"-"`
	Title     string `json:"title"`
	Category  string `json:"category"`
	Status    string `json:"status"`
	Author    string `json:"author"`
	Questions int64  `json:"questions"`
	Plays     int64  `json:"plays"`
}

const selectQuizzes = `SELECT q.id, q.author_id, q.title, q.category, q.status, u.name,
	(SELECT count(*) FROM questions WHERE quiz_id = q.id) AS questions,
	(SELECT count(*) FROM games WHERE quiz_id = q.id AND status = 'finished') AS plays
	FROM quizzes q JOIN users u ON u.id = q.author_id `

func (c *Req) quiz(id int64) Quiz { return one[Quiz](c, selectQuizzes+"WHERE q.id = ?", id) }

// authored: the author gets the quiz; others get 404 for drafts and 403 otherwise.
func (c *Req) authored(id int64) Quiz {
	quiz := c.quiz(id)
	if quiz.AuthorID != c.User {
		require(quiz.Status == "published", 404, "not found")
		require(false, 403, "not your quiz")
	}
	return quiz
}

func createQuiz(c *Req) any {
	var in struct{ Title, Category string }
	c.read(&in)
	require(length(in.Title, 1, 80), 400, "title: 1 to 80 characters")
	require(categories[in.Category], 400, "category: history, science, sport, music or other")
	return c.quiz(c.insert("", "INSERT INTO quizzes (author_id, title, category) VALUES (?, ?, ?)", c.User, in.Title, in.Category))
}

func listQuizzes(c *Req) any {
	params := c.URL.Query()
	cat := params.Get("category")
	require(cat == "" || categories[cat], 400, "invalid category")
	order, ok := map[string]string{
		"title": "q.title, q.id",
		"plays": "plays DESC, q.title, q.id",
	}[cmp.Or(params.Get("sort"), "title")]
	require(ok, 400, "invalid sort")
	return list[Quiz](c, selectQuizzes+
		"WHERE q.status = 'published' AND (? = '' OR q.category = ?) AND contains(q.title, ?) ORDER BY "+order,
		cat, cat, params.Get("q"))
}

func myQuizzes(c *Req) any {
	return list[Quiz](c, selectQuizzes+"WHERE q.author_id = ? ORDER BY q.id", c.User)
}

func publish(c *Req) any {
	quiz := c.authored(c.id("id"))
	require(quiz.Status == "draft", 409, "already published")
	require(quiz.Questions > 0, 409, "no questions")
	must(c.Exec("UPDATE quizzes SET status = 'published' WHERE id = ?", quiz.ID))
	return c.quiz(quiz.ID)
}

func deleteQuiz(c *Req) any {
	quiz := c.authored(c.id("id"))
	must(c.Exec("DELETE FROM quizzes WHERE id = ?", quiz.ID))
	return nil
}

// --- questions

type Question struct {
	ID      int64        `json:"id"`
	Text    string       `json:"text"`
	Options List[string] `json:"options"`
	Correct int64        `json:"correct"`
	Points  int64        `json:"points"`
}

const selectQuestions = `SELECT id, text, options, correct, points FROM questions `

func addQuestion(c *Req) any {
	quiz := c.authored(c.id("id"))
	var in struct {
		Text    string
		Options List[string]
		Correct *int64
		Points  int64
	}
	in.Points = 1
	c.read(&in)
	require(length(in.Text, 1, 300), 400, "text: 1 to 300 characters")
	require(len(in.Options) >= 2 && len(in.Options) <= 6, 400, "options: 2 to 6")
	seen := map[string]bool{}
	for _, option := range in.Options {
		require(length(option, 1, 100) && !seen[option], 400, "options: 1 to 100 characters, all different")
		seen[option] = true
	}
	require(in.Correct != nil && *in.Correct >= 0 && *in.Correct < int64(len(in.Options)), 400, "correct: no such option")
	require(in.Points >= 1 && in.Points <= 10, 400, "points: 1 to 10")
	require(quiz.Status == "draft", 409, "quiz is published")
	id := c.insert("", "INSERT INTO questions (quiz_id, text, options, correct, points) VALUES (?, ?, ?, ?, ?)",
		quiz.ID, in.Text, in.Options, *in.Correct, in.Points)
	return Question{ID: id, Text: in.Text, Options: in.Options, Correct: *in.Correct, Points: in.Points}
}

func listQuestions(c *Req) any {
	quiz := c.authored(c.id("id"))
	return list[Question](c, selectQuestions+"WHERE quiz_id = ? ORDER BY id", quiz.ID)
}

func deleteQuestion(c *Req) any {
	quiz := c.authored(c.id("id"))
	require(quiz.Status == "draft", 409, "quiz is published")
	n := must(c.Exec("DELETE FROM questions WHERE id = ? AND quiz_id = ?", c.id("question_id"), quiz.ID))
	affected := must(n.RowsAffected())
	require(affected > 0, 404, "not found")
	return nil
}

// --- games

type GameRow struct {
	ID       int64
	QuizID   int64
	Player   int64
	Status   string
	Score    int64
	Streak   int64
	Answered int64
}

const selectGames = `SELECT id, quiz_id, player_id, status, score, streak, answered FROM games `

type Asked struct {
	ID      int64        `json:"id"`
	Text    string       `json:"text"`
	Options List[string] `json:"options"`
	Points  int64        `json:"points"`
}

type GameOut struct {
	ID       int64  `json:"id"`
	QuizID   int64  `json:"quiz_id"`
	Status   string `json:"status"`
	Score    int64  `json:"score"`
	Question *Asked `json:"question"`
}

type AnswerResult struct {
	Correct bool    `json:"correct"`
	Game    GameOut `json:"game"`
}

func (c *Req) game(id int64) GameRow { return one[GameRow](c, selectGames+"WHERE id = ?", id) }

func (c *Req) gameOut(g GameRow) GameOut {
	out := GameOut{ID: g.ID, QuizID: g.QuizID, Status: g.Status, Score: g.Score}
	if g.Status == "playing" {
		q := one[Question](c, selectQuestions+"WHERE quiz_id = ? ORDER BY id LIMIT 1 OFFSET ?", g.QuizID, g.Answered)
		out.Question = &Asked{ID: q.ID, Text: q.Text, Options: q.Options, Points: q.Points}
	}
	return out
}

func createGame(c *Req) any {
	quiz := c.quiz(c.id("id"))
	require(quiz.AuthorID != c.User, 409, "you cannot play your own quiz")
	require(quiz.Status == "published", 404, "not found")
	id := c.insert("you have played this quiz before", "INSERT INTO games (quiz_id, player_id) VALUES (?, ?)", quiz.ID, c.User)
	return c.gameOut(c.game(id))
}

func answer(c *Req) any {
	g := c.game(c.id("id"))
	require(g.Player == c.User, 403, "not your game")
	var in struct {
		QuestionID *int64 `json:"question_id"`
		Answer     *int64 `json:"answer"`
	}
	c.read(&in)
	require(in.QuestionID != nil && in.Answer != nil, 400, "question_id and answer are required")
	require(g.Status == "playing", 409, "game is finished")
	q := one[Question](c, selectQuestions+"WHERE quiz_id = ? ORDER BY id LIMIT 1 OFFSET ?", g.QuizID, g.Answered)
	require(q.ID == *in.QuestionID, 409, "not the question to answer now")
	require(*in.Answer >= 0 && *in.Answer < int64(len(q.Options)), 400, "no such option")

	correct := *in.Answer == q.Correct
	if correct {
		g.Score += q.Points
		g.Streak++
		if g.Streak >= 3 {
			g.Score++
		}
	} else {
		g.Streak = 0
	}
	g.Answered++
	var total int64
	check(c.QueryRow("SELECT count(*) FROM questions WHERE quiz_id = ?", g.QuizID).Scan(&total))
	if g.Answered >= total {
		g.Status = "finished"
	}
	var seq int64
	if g.Status == "finished" {
		check(c.QueryRow("SELECT COALESCE(MAX(seq), 0) + 1 FROM games").Scan(&seq))
	}
	must(c.Exec("UPDATE games SET status = ?, score = ?, streak = ?, answered = ?, seq = ? WHERE id = ?",
		g.Status, g.Score, g.Streak, g.Answered, seq, g.ID))
	return AnswerResult{Correct: correct, Game: c.gameOut(c.game(g.ID))}
}

func getGame(c *Req) any {
	g := c.game(c.id("id"))
	require(g.Player == c.User, 403, "not your game")
	return c.gameOut(g)
}

func listGames(c *Req) any {
	out := []GameOut{}
	for _, g := range list[GameRow](c, selectGames+"WHERE player_id = ? ORDER BY id DESC", c.User) {
		out = append(out, c.gameOut(g))
	}
	return out
}

// --- ranking

type Standing struct {
	Rank   int64  `json:"rank"`
	Player string `json:"player"`
	Score  int64  `json:"score"`
}

const rankingQuery = `SELECT RANK() OVER (ORDER BY g.score DESC), u.name, g.score
	FROM games g JOIN users u ON u.id = g.player_id
	WHERE g.quiz_id = ? AND g.status = 'finished' ORDER BY g.score DESC, g.seq`

func ranking(c *Req) any {
	quiz := c.quiz(c.id("id"))
	require(quiz.Status == "published" || quiz.AuthorID == c.User, 404, "not found")
	return list[Standing](c, rankingQuery, quiz.ID)
}

type PageData struct {
	Title    string
	Category string
	Author   string
	Top      []Standing
}

var quizPageTmpl = template.Must(template.New("").Parse(`<!doctype html><meta charset="utf-8"><title>{{.Title}}</title>
<h1>{{.Title}}</h1>
<p>Category: {{.Category}}</p>
<p>Author: {{.Author}}</p>
<ol>{{range .Top}}<li>{{.Player}}: {{.Score}}</li>{{end}}</ol>`))

func quizPage(c *Req) any {
	quiz := c.quiz(c.id("id"))
	require(quiz.Status == "published", 404, "not found")
	top := list[Standing](c, rankingQuery+" LIMIT 10", quiz.ID)
	return Page{quizPageTmpl, PageData{Title: quiz.Title, Category: quiz.Category, Author: quiz.Author, Top: top}}
}

func main() {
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
	handle("POST /register", 201, false, register)
	handle("POST /login", 200, false, login)
	handle("POST /logout", 204, true, logout)
	handle("POST /quizzes", 201, true, createQuiz)
	handle("GET /quizzes", 200, true, listQuizzes)
	handle("GET /quizzes/mine", 200, true, myQuizzes)
	handle("POST /quizzes/{id}/questions", 201, true, addQuestion)
	handle("GET /quizzes/{id}/questions", 200, true, listQuestions)
	handle("DELETE /quizzes/{id}/questions/{question_id}", 204, true, deleteQuestion)
	handle("POST /quizzes/{id}/publish", 200, true, publish)
	handle("DELETE /quizzes/{id}", 204, true, deleteQuiz)
	handle("POST /quizzes/{id}/games", 201, true, createGame)
	handle("POST /games/{id}/answers", 200, true, answer)
	handle("GET /games/{id}", 200, true, getGame)
	handle("GET /games", 200, true, listGames)
	handle("GET /quizzes/{id}/ranking", 200, true, ranking)
	handle("GET /quizzes/{id}/page", 200, false, quizPage)

	log.Fatal((&http.Server{Addr: "127.0.0.1:" + os.Args[1], ReadTimeout: time.Minute}).ListenAndServe())
}
```