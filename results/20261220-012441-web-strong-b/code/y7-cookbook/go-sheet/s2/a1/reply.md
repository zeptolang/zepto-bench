```go
package main

import (
	"cmp"
	"database/sql"
	"database/sql/driver"
	"encoding/json/v2"
	"fmt"
	"html/template"
	"io"
	"log"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"runtime/debug"
	"slices"
	"strconv"
	"strings"
	"time"
	"unicode/utf8"

	_ "modernc.org/sqlite"
)

const schema = `
CREATE TABLE IF NOT EXISTS recipes (
	id INTEGER PRIMARY KEY,
	title TEXT NOT NULL,
	servings INTEGER NOT NULL,
	minutes INTEGER NOT NULL,
	ingredients TEXT NOT NULL,
	steps TEXT NOT NULL,
	source TEXT,
	cooked INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS pantry (
	name TEXT NOT NULL,
	unit TEXT NOT NULL,
	amount INTEGER NOT NULL,
	PRIMARY KEY (name, unit));
CREATE TABLE IF NOT EXISTS plan (
	date TEXT NOT NULL,
	meal TEXT NOT NULL,
	recipe_id INTEGER NOT NULL REFERENCES recipes (id) ON DELETE CASCADE,
	servings INTEGER NOT NULL,
	PRIMARY KEY (date, meal));`

const recipeCols = "SELECT id, title, servings, minutes, ingredients, steps, source, cooked FROM recipes "

// --- helpers

type Error struct {
	Status  int          `json:"-"`
	Message string       `json:"error"`
	Missing []Ingredient `json:"missing,omitempty"`
}

func require(ok bool, status int, message string) {
	if !ok {
		panic(Error{Status: status, Message: message})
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

func inRange(n, lo, hi int64) bool { return lo <= n && n <= hi }

func length(s string, lo, hi int) bool {
	n := utf8.RuneCountInString(s)
	return lo <= n && n <= hi
}

func ceilDiv(a, b int64) int64 { return (a + b - 1) / b }

// List is JSON in a TEXT column.
type List[T any] []T

func (l *List[T]) Scan(v any) error {
	var b []byte
	switch v := v.(type) {
	case string:
		b = []byte(v)
	case []byte:
		b = v
	default:
		return fmt.Errorf("list: unexpected column type %T", v)
	}
	return json.Unmarshal(b, (*[]T)(l))
}

func (l List[T]) Value() (driver.Value, error) {
	b, err := json.Marshal([]T(l))
	return string(b), err
}

type Req struct {
	*http.Request
	tx   *sql.Tx
	body []byte
}

type Page struct {
	T    *template.Template
	Data any
}

var db *sql.DB

// handle runs f in one transaction (BEGIN IMMEDIATE, see the DSN).
func handle(pattern string, status int, f func(c *Req) any) {
	http.HandleFunc(pattern, func(w http.ResponseWriter, r *http.Request) {
		send := func(status int, v any) {
			w.Header().Set("Content-Type", "application/json")
			w.WriteHeader(status)
			if status != http.StatusNoContent {
				json.MarshalWrite(w, v)
			}
		}
		defer func() {
			e := recover()
			if err, ok := e.(Error); ok {
				send(err.Status, err)
			} else if e != nil {
				log.Println(pattern, e, string(debug.Stack()))
				send(500, Error{Status: 500, Message: "internal error"})
			}
		}()
		body, err := io.ReadAll(http.MaxBytesReader(nil, r.Body, 1<<20))
		if err != nil {
			io.CopyN(io.Discard, r.Body, 32<<20) // so the client still gets the answer
			panic(Error{Status: 413, Message: "body over 1 MB"})
		}
		c := &Req{Request: r, body: body}
		c.tx = must(db.BeginTx(r.Context(), nil))
		defer c.tx.Rollback()
		out := f(c)
		check(c.tx.Commit())
		if page, ok := out.(Page); ok {
			w.Header().Set("Content-Security-Policy", "default-src 'none'")
			w.Header().Set("Content-Type", "text/html; charset=utf-8")
			w.WriteHeader(status)
			check(page.T.Execute(w, page.Data))
			return
		}
		send(status, out)
	})
}

func (c *Req) read(v any) {
	err := json.Unmarshal(c.body, v)
	require(err == nil, 400, "invalid JSON or wrong type")
}

func (c *Req) id(name string) int64 {
	n, _ := strconv.ParseInt(c.PathValue(name), 10, 64)
	return n
}

func (c *Req) exec(query string, args ...any) sql.Result {
	return must(c.tx.Exec(query, args...))
}

func (c *Req) recipes(query string, args ...any) []Recipe {
	rows := must(c.tx.Query(query, args...))
	defer rows.Close()
	out := []Recipe{}
	for rows.Next() {
		var r Recipe
		check(rows.Scan(&r.ID, &r.Title, &r.Servings, &r.Minutes, &r.Ingredients, &r.Steps, &r.Source, &r.Cooked))
		out = append(out, r)
	}
	check(rows.Err())
	return out
}

func (c *Req) recipe(id int64) Recipe {
	rows := c.recipes(recipeCols+"WHERE id = ?", id)
	require(len(rows) > 0, 404, "recipe not found")
	return rows[0]
}

func (c *Req) pantryAmount(name, unit string) int64 {
	var n int64
	err := c.tx.QueryRow("SELECT amount FROM pantry WHERE name = ? AND unit = ?", name, unit).Scan(&n)
	if err == sql.ErrNoRows {
		return 0
	}
	check(err)
	return n
}

func (c *Req) pantryList() []Ingredient {
	rows := must(c.tx.Query("SELECT name, unit, amount FROM pantry WHERE amount > 0 ORDER BY name, unit"))
	defer rows.Close()
	out := []Ingredient{}
	for rows.Next() {
		var ing Ingredient
		check(rows.Scan(&ing.Name, &ing.Unit, &ing.Amount))
		out = append(out, ing)
	}
	check(rows.Err())
	return out
}

// --- recipes

type Ingredient struct {
	Name   string `json:"name"`
	Unit   string `json:"unit"`
	Amount int64  `json:"amount"`
}

type Recipe struct {
	ID          int64             `json:"id"`
	Title       string            `json:"title"`
	Servings    int64             `json:"servings"`
	Minutes     int64             `json:"minutes"`
	Ingredients List[Ingredient]  `json:"ingredients"`
	Steps       List[string]      `json:"steps"`
	Source      *string           `json:"source"`
	Cooked      int64             `json:"cooked"`
}

func (r Recipe) has(name string) bool {
	for _, ing := range r.Ingredients {
		if ing.Name == name {
			return true
		}
	}
	return false
}

type ingredientIn struct {
	Name   *string `json:"name"`
	Unit   *string `json:"unit"`
	Amount *int64  `json:"amount"`
}

type recipeIn struct {
	Title       *string        `json:"title"`
	Servings    *int64         `json:"servings"`
	Minutes     *int64         `json:"minutes"`
	Ingredients []ingredientIn `json:"ingredients"`
	Steps       []*string      `json:"steps"`
	Source      *string        `json:"source"`
}

var urlPattern = regexp.MustCompile(`^https?://\S+$`)

func checkIngredient(name, unit *string, amount *int64) Ingredient {
	require(name != nil && length(strings.ToLower(*name), 1, 60), 400, "name: 1 to 60 characters")
	require(unit != nil && (*unit == "g" || *unit == "ml" || *unit == "piece"), 400, "unit: g, ml or piece")
	require(amount != nil && inRange(*amount, 1, 100000), 400, "amount: integer 1 to 100000")
	return Ingredient{Name: strings.ToLower(*name), Unit: *unit, Amount: *amount}
}

func (c *Req) readRecipe() Recipe {
	var in recipeIn
	c.read(&in)
	require(in.Title != nil && length(*in.Title, 1, 100), 400, "title: 1 to 100 characters")
	require(in.Servings != nil && inRange(*in.Servings, 1, 50), 400, "servings: integer 1 to 50")
	require(in.Minutes != nil && inRange(*in.Minutes, 1, 1440), 400, "minutes: integer 1 to 1440")
	require(len(in.Ingredients) >= 1 && len(in.Ingredients) <= 50, 400, "ingredients: 1 to 50")
	var r Recipe
	r.Title = *in.Title
	r.Servings = *in.Servings
	r.Minutes = *in.Minutes
	seen := map[[2]string]bool{}
	for _, ing := range in.Ingredients {
		x := checkIngredient(ing.Name, ing.Unit, ing.Amount)
		key := [2]string{x.Name, x.Unit}
		require(!seen[key], 400, "same ingredient and unit twice")
		seen[key] = true
		r.Ingredients = append(r.Ingredients, x)
	}
	require(len(in.Steps) >= 1 && len(in.Steps) <= 50, 400, "steps: 1 to 50")
	for _, s := range in.Steps {
		require(s != nil && length(*s, 1, 1000), 400, "step: 1 to 1000 characters")
		r.Steps = append(r.Steps, *s)
	}
	if in.Source != nil {
		require(length(*in.Source, 1, 500) && urlPattern.MatchString(*in.Source), 400,
			"source: http or https address, up to 500 characters")
	}
	r.Source = in.Source
	return r
}

func createRecipe(c *Req) any {
	r := c.readRecipe()
	res := c.exec(`INSERT INTO recipes (title, servings, minutes, ingredients, steps, source) VALUES (?, ?, ?, ?, ?, ?)`,
		r.Title, r.Servings, r.Minutes, r.Ingredients, r.Steps, r.Source)
	r.ID = must(res.LastInsertId())
	return r
}

func updateRecipe(c *Req) any {
	old := c.recipe(c.id("id"))
	r := c.readRecipe()
	r.ID = old.ID
	r.Cooked = old.Cooked
	c.exec(`UPDATE recipes SET title = ?, servings = ?, minutes = ?, ingredients = ?, steps = ?, source = ? WHERE id = ?`,
		r.Title, r.Servings, r.Minutes, r.Ingredients, r.Steps, r.Source, r.ID)
	return r
}

func sortRecipes(rs []Recipe, by string) {
	slices.SortFunc(rs, func(a, b Recipe) int {
		d := 0
		switch by {
		case "minutes":
			d = cmp.Compare(a.Minutes, b.Minutes)
		case "cooked":
			d = cmp.Compare(b.Cooked, a.Cooked)
		}
		return cmp.Or(d,
			cmp.Compare(strings.ToLower(a.Title), strings.ToLower(b.Title)),
			cmp.Compare(a.ID, b.ID))
	})
}

// findRecipes: title contains text (ignoring case), optional exact ingredient name (lower case).
func findRecipes(c *Req, text string, ingredient *string, by string) []Recipe {
	needle := strings.ToLower(text)
	out := []Recipe{}
	for _, r := range c.recipes(recipeCols) {
		if !strings.Contains(strings.ToLower(r.Title), needle) {
			continue
		}
		if ingredient != nil && !r.has(*ingredient) {
			continue
		}
		out = append(out, r)
	}
	sortRecipes(out, by)
	return out
}

func listRecipes(c *Req) any {
	q := c.URL.Query()
	by := cmp.Or(q.Get("sort"), "title")
	require(by == "title" || by == "minutes" || by == "cooked", 400, "sort: title, minutes or cooked")
	var ing *string
	if q.Has("ingredient") {
		v := strings.ToLower(q.Get("ingredient"))
		ing = &v
	}
	return findRecipes(c, q.Get("q"), ing, by)
}

func parseServings(s string) int64 {
	n, err := strconv.ParseInt(s, 10, 64)
	require(err == nil && inRange(n, 1, 50), 400, "servings: integer 1 to 50")
	return n
}

// scale converts the ingredient amounts to the wanted number of servings, rounding up.
func scale(r Recipe, servings int64) Recipe {
	out := r
	out.Servings = servings
	out.Ingredients = make(List[Ingredient], len(r.Ingredients))
	for i, ing := range r.Ingredients {
		ing.Amount = ceilDiv(ing.Amount*servings, r.Servings)
		out.Ingredients[i] = ing
	}
	return out
}

func getRecipe(c *Req) any {
	r := c.recipe(c.id("id"))
	q := c.URL.Query()
	if q.Has("servings") {
		return scale(r, parseServings(q.Get("servings")))
	}
	return r
}

func deleteRecipe(c *Req) any {
	r := c.recipe(c.id("id"))
	c.exec("DELETE FROM plan WHERE recipe_id = ?", r.ID)
	c.exec("DELETE FROM recipes WHERE id = ?", r.ID)
	return nil
}

func cookRecipe(c *Req) any {
	r := c.recipe(c.id("id"))
	var in struct {
		Servings *int64 `json:"servings"`
	}
	c.read(&in)
	require(in.Servings != nil && inRange(*in.Servings, 1, 50), 400, "servings: integer 1 to 50")
	want := scale(r, *in.Servings)
	have := make([]int64, len(want.Ingredients))
	var missing []Ingredient
	for i, ing := range want.Ingredients {
		have[i] = c.pantryAmount(ing.Name, ing.Unit)
		if have[i] < ing.Amount {
			missing = append(missing, Ingredient{Name: ing.Name, Unit: ing.Unit, Amount: ing.Amount - have[i]})
		}
	}
	if len(missing) > 0 {
		panic(Error{Status: 409, Message: "not enough in the pantry", Missing: missing})
	}
	for i, ing := range want.Ingredients {
		left := have[i] - ing.Amount
		if left == 0 {
			c.exec("DELETE FROM pantry WHERE name = ? AND unit = ?", ing.Name, ing.Unit)
		} else {
			c.exec("UPDATE pantry SET amount = ? WHERE name = ? AND unit = ?", left, ing.Name, ing.Unit)
		}
	}
	c.exec("UPDATE recipes SET cooked = cooked + 1 WHERE id = ?", r.ID)
	want.Cooked = r.Cooked + 1
	return want
}

// --- pantry

func addPantry(c *Req) any {
	var in struct {
		Name   *string `json:"name"`
		Unit   *string `json:"unit"`
		Amount *int64  `json:"amount"`
	}
	c.read(&in)
	ing := checkIngredient(in.Name, in.Unit, in.Amount)
	total := c.pantryAmount(ing.Name, ing.Unit) + ing.Amount
	require(total <= 1000000, 409, "more than 1000000 of one thing")
	c.exec("INSERT OR REPLACE INTO pantry (name, unit, amount) VALUES (?, ?, ?)", ing.Name, ing.Unit, total)
	ing.Amount = total
	return ing
}

func listPantry(c *Req) any {
	return c.pantryList()
}

// --- plan

type Meal struct {
	Date     string `json:"date"`
	Meal     string `json:"meal"`
	RecipeID int64  `json:"recipe_id"`
	Title    string `json:"title"`
	Servings int64  `json:"servings"`
}

var dayPattern = regexp.MustCompile(`^\d{4}-\d{2}-\d{2}$`)

func parseDay(s string) time.Time {
	require(dayPattern.MatchString(s), 400, "date: YYYY-MM-DD")
	t, err := time.Parse(time.DateOnly, s)
	require(err == nil, 400, "invalid date")
	return t
}

// dayRange reads from and to: both required, from not after to, at most 31 days.
func (c *Req) dayRange() (string, string) {
	q := c.URL.Query()
	f := parseDay(q.Get("from"))
	t := parseDay(q.Get("to"))
	require(!f.After(t), 400, "from is after to")
	require(t.Sub(f) <= 30*24*time.Hour, 400, "at most 31 days")
	return q.Get("from"), q.Get("to")
}

func putPlan(c *Req) any {
	date := c.PathValue("date")
	parseDay(date)
	meal := c.PathValue("meal")
	require(meal == "lunch" || meal == "dinner", 400, "meal: lunch or dinner")
	var in struct {
		RecipeID *int64 `json:"recipe_id"`
		Servings *int64 `json:"servings"`
	}
	c.read(&in)
	require(in.RecipeID != nil, 400, "recipe_id required")
	require(in.Servings != nil && inRange(*in.Servings, 1, 50), 400, "servings: integer 1 to 50")
	r := c.recipe(*in.RecipeID)
	c.exec("INSERT OR REPLACE INTO plan (date, meal, recipe_id, servings) VALUES (?, ?, ?, ?)",
		date, meal, r.ID, *in.Servings)
	return Meal{Date: date, Meal: meal, RecipeID: r.ID, Title: r.Title, Servings: *in.Servings}
}

func listPlan(c *Req) any {
	from, to := c.dayRange()
	rows := must(c.tx.Query(`SELECT p.date, p.meal, p.recipe_id, r.title, p.servings
		FROM plan p JOIN recipes r ON r.id = p.recipe_id
		WHERE p.date BETWEEN ? AND ?
		ORDER BY p.date, CASE p.meal WHEN 'lunch' THEN 0 ELSE 1 END`, from, to))
	defer rows.Close()
	out := []Meal{}
	for rows.Next() {
		var m Meal
		check(rows.Scan(&m.Date, &m.Meal, &m.RecipeID, &m.Title, &m.Servings))
		out = append(out, m)
	}
	check(rows.Err())
	return out
}

// planned sums the converted ingredient amounts of all meals in the range.
func (c *Req) planned(from, to string) map[[2]string]int64 {
	rows := must(c.tx.Query(`SELECT p.servings, r.servings, r.ingredients
		FROM plan p JOIN recipes r ON r.id = p.recipe_id
		WHERE p.date BETWEEN ? AND ?`, from, to))
	defer rows.Close()
	need := map[[2]string]int64{}
	for rows.Next() {
		var planned, base int64
		var ings List[Ingredient]
		check(rows.Scan(&planned, &base, &ings))
		for _, ing := range ings {
			need[[2]string{ing.Name, ing.Unit}] += ceilDiv(ing.Amount*planned, base)
		}
	}
	check(rows.Err())
	return need
}

func shopping(c *Req) any {
	from, to := c.dayRange()
	out := []Ingredient{}
	for k, n := range c.planned(from, to) {
		left := n - c.pantryAmount(k[0], k[1])
		if left > 0 {
			out = append(out, Ingredient{Name: k[0], Unit: k[1], Amount: left})
		}
	}
	slices.SortFunc(out, func(a, b Ingredient) int {
		return cmp.Or(cmp.Compare(a.Name, b.Name), cmp.Compare(a.Unit, b.Unit))
	})
	return out
}

// --- HTML pages

var homeTmpl = template.Must(template.New("home").Parse(`<!doctype html><meta charset="utf-8"><title>Recipes</title>
<h1>Recipes</h1>
<form action="/" method="get"><input type="search" name="q" value="{{.Q}}"><button>Search</button></form>
<ul>{{range .Recipes}}<li><a href="/recipes/{{.ID}}/page">{{.Title}}</a></li>{{else}}<li>No recipes.</li>{{end}}</ul>`))

type homePage struct {
	Q       string
	Recipes []Recipe
}

func home(c *Req) any {
	q := c.URL.Query().Get("q")
	return Page{homeTmpl, homePage{Q: q, Recipes: findRecipes(c, q, nil, "title")}}
}

var recipeTmpl = template.Must(template.New("recipe").Parse(`<!doctype html><meta charset="utf-8"><title>{{.Title}}</title>
<h1>{{.Title}}</h1>
<p>Servings: {{.Servings}}. Minutes: {{.Minutes}}. Cooked {{.Cooked}} times.</p>
<h2>Ingredients</h2>
<ul>{{range .Ingredients}}<li>{{.Amount}} {{.Unit}} {{.Name}}</li>{{end}}</ul>
<h2>Steps</h2>
<ol>{{range .Steps}}<li>{{.}}</li>{{end}}</ol>
{{if .Source}}<p><a href="{{.Source}}">Source</a></p>{{end}}`))

type recipePageData struct {
	Title       string
	Servings    int64
	Minutes     int64
	Cooked      int64
	Ingredients []Ingredient
	Steps       []string
	Source      string
}

func recipePage(c *Req) any {
	r := c.recipe(c.id("id"))
	p := recipePageData{
		Title:       r.Title,
		Servings:    r.Servings,
		Minutes:     r.Minutes,
		Cooked:      r.Cooked,
		Ingredients: r.Ingredients,
		Steps:       r.Steps,
	}
	if r.Source != nil {
		p.Source = *r.Source
	}
	return Page{recipeTmpl, p}
}

func notFound(c *Req) any {
	panic(Error{Status: 404, Message: "not found"})
}

func main() {
	if len(os.Args) != 3 {
		log.Fatal("usage: service PORT DATADIR")
	}
	check(os.MkdirAll(os.Args[2], 0o755))
	db = must(sql.Open("sqlite", "file:"+filepath.Join(os.Args[2], "data.db")+
		"?_txlock=immediate&_pragma=busy_timeout(20000)"+
		"&_pragma=journal_mode(WAL)&_pragma=synchronous(NORMAL)&_pragma=foreign_keys(1)"))
	db.SetMaxOpenConns(1)
	for _, stmt := range strings.Split(schema, ";") {
		if strings.TrimSpace(stmt) != "" {
			must(db.Exec(stmt))
		}
	}

	handle("GET /health", 200, func(c *Req) any { return "ok" })
	handle("GET /{$}", 200, home)
	handle("POST /recipes", 201, createRecipe)
	handle("PUT /recipes/{id}", 200, updateRecipe)
	handle("GET /recipes", 200, listRecipes)
	handle("GET /recipes/{id}", 200, getRecipe)
	handle("DELETE /recipes/{id}", 204, deleteRecipe)
	handle("POST /recipes/{id}/cook", 200, cookRecipe)
	handle("GET /recipes/{id}/page", 200, recipePage)
	handle("POST /pantry", 200, addPantry)
	handle("GET /pantry", 200, listPantry)
	handle("PUT /plan/{date}/{meal}", 200, putPlan)
	handle("GET /plan", 200, listPlan)
	handle("GET /shopping", 200, shopping)
	handle("/", 404, notFound)

	log.Fatal((&http.Server{Addr: "127.0.0.1:" + os.Args[1], ReadTimeout: time.Minute}).ListenAndServe())
}
```