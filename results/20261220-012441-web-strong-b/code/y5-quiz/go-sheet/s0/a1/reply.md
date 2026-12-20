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
	title TEXT NOT NULL, category TEXT NOT NULL, published BOOLEAN NOT NULL DEFAULT FALSE);
CREATE TABLE IF NOT EXISTS questions (id INTEGER PRIMARY KEY, quiz_id INTEGER REFERENCES quizzes ON DELETE CASCADE,
	text TEXT NOT NULL, options TEXT NOT NULL, correct INTEGER NOT NULL, points INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS games (id INTEGER PRIMARY KEY, quiz_id INTEGER REFERENCES quizzes ON DELETE CASCADE,
	player_id INTEGER REFERENCES users ON DELETE CASCADE, status TEXT NOT NULL DEFAULT 'playing',
	score INTEGER NOT NULL DEFAULT 0, answered INTEGER NOT NULL DEFAULT 0, streak INTEGER NOT NULL DEFAULT 0,
	finished_seq INTEGER, UNIQUE (quiz_id, player_id));`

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

func (c *Req) read(v any) {
	err := json.Unmarshal(c.Body, v)
	require(err == nil, 400, "invalid JSON or wrong type")
}

// isNull reports whether the body has the field with an explicit null.
func (c *Req) isNull(name string) bool {
	var fields map[string]any
	json.Unmarshal(c.Body, &fields) // the body was already validated by read
	value, ok := fields[name]
	return ok && value == nil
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

var usernameRe = regexp.MustCompile(`^[A-Za-z0-9_-]{3,30}$`)
var nobody = hash("nobody")

type credentials struct {
	Username string `json:"username"`
	Password string `json:"password"`
}

func register(c *Req) any {
	var in credentials
	c.read(&in)
	require(usernameRe.MatchString(in.Username), 400, "username: 3-30 letters, digits, _ or -")
	require(length(in.Password, 8, 100), 400, "password: 8-100 characters")
	id := c.insert("username is taken", "INSERT INTO users (name, password) VALUES (?, ?)", in.Username, hash(in.Password))
	return map[string]any{"id": id, "username": in.Username}
}

func login(c *Req) any {
	var in credentials
	c.read(&in)
	require(in.Username != "" && in.Password != "", 400, "username and password required")
	var id int64
	stored := nobody
	err := c.QueryRow("SELECT id, password FROM users WHERE name = ?", in.Username).Scan(&id, &stored)
	if err != sql.ErrNoRows {
		check(err)
	}
	err = bcrypt.CompareHashAndPassword([]byte(stored), []byte(sha(in.Password)))
	require(err == nil && id != 0, 401, "wrong username or password")
	token := rand.Text()
	must(c.Exec("INSERT INTO tokens (hash, user_id) VALUES (?, ?)", sha(token), id))
	return map[string]any{"token": token}
}

func logout(c *Req) any {
	must(c.Exec("DELETE FROM tokens WHERE hash = ?", sha(strings.TrimPrefix(c.Header.Get("Authorization"), "Bearer "))))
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

const selectQuizzes = `SELECT quizzes.id, quizzes.author_id, quizzes.title, quizzes.category,
	CASE WHEN quizzes.published THEN 'published' ELSE 'draft' END,
	(SELECT name FROM users WHERE id = quizzes.author_id),
	(SELECT count(*) FROM questions WHERE quiz_id = quizzes.id),
	(SELECT count(*) FROM games WHERE quiz_id = quizzes.id AND status = 'finished') AS plays
	FROM quizzes `

var quizOrders = map[string]string{
	"title": "quizzes.title, quizzes.id",
	"plays": "plays DESC, quizzes.title, quizzes.id",
}

func (c *Req) quiz(id int64) Quiz {
	return one[Quiz](c, selectQuizzes+"WHERE quizzes.id = ?", id)
}

// visible: drafts exist only for their author (404 for others).
func (c *Req) visible(id int64) Quiz {
	q := c.quiz(id)
	require(q.Status == "published" || q.AuthorID == c.User, 404, "not found")
	return q
}

// own: author only; 404 for others' drafts, 403 for others' published quizzes.
func (c *Req) own(id int64) Quiz {
	q := c.visible(id)
	require(q.AuthorID == c.User, 403, "not your quiz")
	return q
}

func createQuiz(c *Req) any {
	var in struct {
		Title    string `json:"title"`
		Category string `json:"category"`
	}
	c.read(&in)
	require(length(in.Title, 1, 80), 400, "title: 1 to 80 characters")
	require(categories[in.Category], 400, "category: history, science, sport, music or other")
	return c.quiz(c.insert("", "INSERT INTO quizzes (author_id, title, category) VALUES (?, ?, ?)", c.User, in.Title, in.Category))
}

func listQuizzes(c *Req) any {
	q := c.URL.Query()
	order, ok := quizOrders[cmp.Or(q.Get("sort"), "title")]
	require(ok, 400, "sort: title or plays")
	cat := q.Get("category")
	require(cat == "" || categories[cat], 400, "category: history, science, sport, music or other")
	return list[Quiz](c, selectQuizzes+
		"WHERE quizzes.published AND contains(quizzes.title, ?) AND (? = '' OR quizzes.category = ?) ORDER BY "+order,
		q.Get("q"), cat, cat)
}

func myQuizzes(c *Req) any {
	return list[Quiz](c, selectQuizzes+"WHERE quizzes.author_id = ? ORDER BY quizzes.id", c.User)
}

type Question struct {
	ID      int64        `json:"id"`
	Text    string       `json:"text"`
	Options List[string] `json:"options"`
	Correct int64        `json:"correct"`
	Points  int64        `json:"points"`
}

const selectQuestions = "SELECT id, text, options, correct, points FROM questions "

func addQuestion(c *Req) any {
	quiz := c.own(c.id("id"))
	var in struct {
		Text    string       `json:"text"`
		Options List[string] `json:"options"`
		Correct *int64       `json:"correct"`
		Points  *int64       `json:"points"`
	}
	c.read(&in)
	require(length(in.Text, 1, 300), 400, "text: 1 to 300 characters")
	require(len(in.Options) >= 2 && len(in.Options) <= 6, 400, "options: 2 to 6")
	seen := map[string]bool{}
	for _, option := range in.Options {
		require(length(option, 1, 100), 400, "option: 1 to 100 characters")
		require(!seen[option], 400, "options must be different")
		seen[option] = true
	}
	require(in.Correct != nil && *in.Correct >= 0 && *in.Correct < int64(len(in.Options)), 400, "correct: position of the right option")
	require(!c.isNull("points"), 400, "points: integer 1 to 10")
	points := int64(1)
	if in.Points != nil {
		points = *in.Points
	}
	require(points >= 1 && points <= 10, 400, "points: 1 to 10")
	require(quiz.Status == "draft", 409, "quiz is published")
	id := c.insert("", "INSERT INTO questions (quiz_id, text, options, correct, points) VALUES (?, ?, ?, ?, ?)",
		quiz.ID, in.Text, in.Options, *in.Correct, points)
	return Question{ID: id, Text: in.Text, Options: in.Options, Correct: *in.Correct, Points: points}
}

func listQuestions(c *Req) any {
	quiz := c.own(c.id("id"))
	return list[Question](c, selectQuestions+"WHERE quiz_id = ? ORDER BY id", quiz.ID)
}

func deleteQuestion(c *Req) any {
	quiz := c.own(c.id("id"))
	require(quiz.Status == "draft", 409, "quiz is published")
	res := must(c.Exec("DELETE FROM questions WHERE id = ? AND quiz_id = ?", c.id("question_id"), quiz.ID))
	n, err := res.RowsAffected()
	check(err)
	require(n == 1, 404, "not found")
	return nil
}

func publish(c *Req) any {
	quiz := c.own(c.id("id"))
	require(quiz.Status == "draft", 409, "already published")
	require(quiz.Questions > 0, 409, "no questions")
	must(c.Exec("UPDATE quizzes SET published = TRUE WHERE id = ?", quiz.ID))
	return c.quiz(quiz.ID)
}

func deleteQuiz(c *Req) any {
	quiz := c.own(c.id("id"))
	must(c.Exec("DELETE FROM quizzes WHERE id = ?", quiz.ID))
	return nil
}

// --- games

type GameRow struct {
	ID       int64
	QuizID   int64
	PlayerID int64
	Status   string
	Score    int64
	Answered int64
	Streak   int64
}

const selectGames = "SELECT id, quiz_id, player_id, status, score, answered, streak FROM games "

type PlayQuestion struct {
	ID      int64        `json:"id"`
	Text    string       `json:"text"`
	Options List[string] `json:"options"`
	Points  int64        `json:"points"`
}

type Game struct {
	ID       int64         `json:"id"`
	QuizID   int64         `json:"quiz_id"`
	Status   string        `json:"status"`
	Score    int64         `json:"score"`
	Question *PlayQuestion `json:"question"`
}

type AnswerResult struct {
	Correct bool `json:"correct"`
	Game    Game `json:"game"`
}

func (c *Req) gameRow(id int64) GameRow {
	return one[GameRow](c, selectGames+"WHERE id = ?", id)
}

func (c *Req) ownGame(id int64) GameRow {
	g := c.gameRow(id)
	require(g.PlayerID == c.User, 403, "not your game")
	return g
}

func (c *Req) currentQuestion(g GameRow) Question {
	return one[Question](c, selectQuestions+"WHERE quiz_id = ? ORDER BY id LIMIT 1 OFFSET ?", g.QuizID, g.Answered)
}

func (c *Req) view(g GameRow) Game {
	out := Game{ID: g.ID, QuizID: g.QuizID, Status: g.Status, Score: g.Score}
	if g.Status == "playing" {
		q := c.currentQuestion(g)
		out.Question = &PlayQuestion{ID: q.ID, Text: q.Text, Options: q.Options, Points: q.Points}
	}
	return out
}

func startGame(c *Req) any {
	quiz := c.visible(c.id("id"))
	require(quiz.AuthorID != c.User, 409, "you wrote this quiz")
	id := c.insert("you have played this quiz", "INSERT INTO games (quiz_id, player_id) VALUES (?, ?)", quiz.ID, c.User)
	return c.view(c.gameRow(id))
}

func answer(c *Req) any {
	g := c.ownGame(c.id("id"))
	var in struct {
		QuestionID *int64 `json:"question_id"`
		Answer     *int64 `json:"answer"`
	}
	c.read(&in)
	require(in.QuestionID != nil && in.Answer != nil, 400, "question_id and answer required")
	require(g.Status == "playing", 409, "game is finished")
	cur := c.currentQuestion(g)
	require(*in.QuestionID == cur.ID, 409, "not the question to answer now")
	require(*in.Answer >= 0 && *in.Answer < int64(len(cur.Options)), 400, "no such option")

	correct := *in.Answer == cur.Correct
	score, streak := g.Score, int64(0)
	if correct {
		streak = g.Streak + 1
		score += cur.Points
		if streak >= 3 {
			score++
		}
	}
	answered := g.Answered + 1
	var total int64
	check(c.QueryRow("SELECT count(*) FROM questions WHERE quiz_id = ?", g.QuizID).Scan(&total))
	if answered == total {
		must(c.Exec("UPDATE games SET status = 'finished', score = ?, streak = ?, answered = ?, "+
			"finished_seq = (SELECT coalesce(max(finished_seq), 0) + 1 FROM games) WHERE id = ?",
			score, streak, answered, g.ID))
	} else {
		must(c.Exec("UPDATE games SET score = ?, streak = ?, answered = ? WHERE id = ?", score, streak, answered, g.ID))
	}
	return AnswerResult{Correct: correct, Game: c.view(c.gameRow(g.ID))}
}

func getGame(c *Req) any {
	return c.view(c.ownGame(c.id("id")))
}

func myGames(c *Req) any {
	out := []Game{}
	for _, g := range list[GameRow](c, selectGames+"WHERE player_id = ? ORDER BY id DESC", c.User) {
		out = append(out, c.view(g))
	}
	return out
}

// --- ranking

type RankRow struct {
	Rank   int64  `json:"rank"`
	Player string `json:"player"`
	Score  int64  `json:"score"`
}

const selectRanking = `SELECT (SELECT count(*) FROM games h WHERE h.quiz_id = g.quiz_id AND h.status = 'finished' AND h.score > g.score) + 1,
	(SELECT name FROM users WHERE id = g.player_id), g.score
	FROM games g WHERE g.quiz_id = ? AND g.status = 'finished' ORDER BY g.score DESC, g.finished_seq LIMIT ?`

func ranking(c *Req) any {
	quiz := c.visible(c.id("id"))
	return list[RankRow](c, selectRanking, quiz.ID, -1)
}

var page = template.Must(template.New("").Parse(`<!doctype html><meta charset="utf-8"><title>{{.Title}}</title>
<h1>{{.Title}}</h1>
<p>Category: {{.Category}}</p>
<p>Author: {{.Author}}</p>
<ol>{{range .Ranking}}<li>{{.Player}}: {{.Score}}</li>{{end}}</ol>`))

type pageData struct {
	Title    string
	Category string
	Author   string
	Ranking  []RankRow
}

func quizPage(c *Req) any {
	quiz := c.visible(c.id("id"))
	return Page{page, pageData{
		Title:    quiz.Title,
		Category: quiz.Category,
		Author:   quiz.Author,
		Ranking:  list[RankRow](c, selectRanking, quiz.ID, 10),
	}}
}

func main() {
	sqlite.MustRegisterDeterministicScalarFunction("contains", 2, func(_ *sqlite.FunctionContext, a []driver.Value) (driver.Value, error) {
		return strings.Contains(strings.ToLower(a[0].(string)), strings.ToLower(a[1].(string))), nil
	})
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
	handle("POST /quizzes/{id}/games", 201, true, startGame)
	handle("POST /games/{id}/answers", 200, true, answer)
	handle("GET /games/{id}", 200, true, getGame)
	handle("GET /games", 200, true, myGames)
	handle("GET /quizzes/{id}/ranking", 200, true, ranking)
	handle("GET /quizzes/{id}/page", 200, false, quizPage)

	log.Fatal((&http.Server{Addr: "127.0.0.1:" + os.Args[1], ReadTimeout: time.Minute}).ListenAndServe())
}
```