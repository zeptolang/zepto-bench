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
CREATE TABLE IF NOT EXISTS recipes (id INTEGER PRIMARY KEY, title TEXT NOT NULL, servings INTEGER NOT NULL,
	minutes INTEGER NOT NULL, ingredients TEXT NOT NULL, steps TEXT NOT NULL, source TEXT, cooked INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS pantry (name TEXT NOT NULL, unit TEXT NOT NULL, amount INTEGER NOT NULL, PRIMARY KEY (name, unit));
CREATE TABLE IF NOT EXISTS plan (date TEXT NOT NULL, meal TEXT NOT NULL,
	recipe_id INTEGER NOT NULL REFERENCES recipes ON DELETE CASCADE, servings INTEGER NOT NULL, PRIMARY KEY (date, meal));`

// --- helpers

type Error struct {
	Status  int    `json:"-"`
	Message string `json:"error"`
	Missing []Item `json:"missing,omitempty"`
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

type Req struct {
	*http.Request
	*sql.Tx
	Body []byte
}

type Page struct {
	*template.Template
	Data any
}

var db *sql.DB

// handle runs f in one transaction and answers its result as JSON, or renders a Page as HTML.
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
		body, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 1<<20))
		if err != nil {
			io.CopyN(io.Discard, r.Body, 32<<20) // else the client misses the answer
			panic(Error{Status: 413, Message: "body over 1 MB"})
		}
		c := &Req{Request: r, Body: body}
		c.Tx = must(db.BeginTx(r.Context(), &sql.TxOptions{ReadOnly: r.Method == http.MethodGet}))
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

func (l *List[T]) Scan(v any) error {
	var b []byte
	switch v := v.(type) {
	case string:
		b = []byte(v)
	case []byte:
		b = v
	default:
		return fmt.Errorf("list: cannot scan %T", v)
	}
	return json.Unmarshal(b, (*[]T)(l))
}

func (l List[T]) Value() (driver.Value, error) {
	b, err := json.Marshal([]T(l))
	return string(b), err
}

func length(s string, lo, hi int) bool {
	n := utf8.RuneCountInString(s)
	return lo <= n && n <= hi
}

// --- types

type Item struct {
	Name   string `json:"name"`
	Unit   string `json:"unit"`
	Amount int64  `json:"amount"`
}

type Recipe struct {
	ID          int64            `json:"id"`
	Title       string           `json:"title"`
	Servings    int64            `json:"servings"`
	Minutes     int64            `json:"minutes"`
	Ingredients List[Item]       `json:"ingredients"`
	Steps       List[string]     `json:"steps"`
	Source      *string          `json:"source"`
	Cooked      int64            `json:"cooked"`
}

type PlanMeal struct {
	Date     string `json:"date"`
	Meal     string `json:"meal"`
	RecipeID int64  `json:"recipe_id"`
	Title    string `json:"title"`
	Servings int64  `json:"servings"`
}

const selectRecipes = `SELECT id, title, servings, minutes, ingredients, steps, source, cooked FROM recipes `
const planQuery = `SELECT p.date, p.meal, p.recipe_id, r.title, p.servings FROM plan p JOIN recipes r ON r.id = p.recipe_id `

var (
	units  = map[string]bool{"g": true, "ml": true, "piece": true}
	webURL = regexp.MustCompile(`^https?://\S+$`)
	dateRe = regexp.MustCompile(`^\d{4}-\d{2}-\d{2}$`)
)

func (c *Req) recipe(id int64) Recipe {
	return one[Recipe](c, selectRecipes+"WHERE id = ?", id)
}

// scaled converts the amounts to the wanted number of servings, rounded up.
func (r Recipe) scaled(servings int64) Recipe {
	out := r
	out.Servings = servings
	out.Ingredients = make(List[Item], len(r.Ingredients))
	for i, it := range r.Ingredients {
		it.Amount = (it.Amount*servings + r.Servings - 1) / r.Servings
		out.Ingredients[i] = it
	}
	return out
}

func checkItem(it *Item) {
	it.Name = strings.ToLower(it.Name)
	require(length(it.Name, 1, 60), 400, "name: 1 to 60 characters")
	require(units[it.Unit], 400, "unit: g, ml or piece")
	require(it.Amount >= 1 && it.Amount <= 100000, 400, "amount: integer 1 to 100000")
}

// readRecipe fills in all fields except ID and Cooked.
func (c *Req) readRecipe(r *Recipe) {
	var in struct {
		Title       string
		Servings    int64
		Minutes     int64
		Ingredients List[Item]
		Steps       List[string]
		Source      *string
	}
	c.read(&in)
	require(length(in.Title, 1, 100), 400, "title: 1 to 100 characters")
	require(in.Servings >= 1 && in.Servings <= 50, 400, "servings: integer 1 to 50")
	require(in.Minutes >= 1 && in.Minutes <= 1440, 400, "minutes: integer 1 to 1440")
	require(len(in.Ingredients) >= 1 && len(in.Ingredients) <= 50, 400, "ingredients: 1 to 50")
	seen := map[string]bool{}
	for i := range in.Ingredients {
		it := &in.Ingredients[i]
		checkItem(it)
		key := it.Name + "\x00" + it.Unit
		require(!seen[key], 400, "the same ingredient twice")
		seen[key] = true
	}
	require(len(in.Steps) >= 1 && len(in.Steps) <= 50, 400, "steps: 1 to 50")
	for _, s := range in.Steps {
		require(length(s, 1, 1000), 400, "step: 1 to 1000 characters")
	}
	if in.Source != nil {
		require(length(*in.Source, 1, 500) && webURL.MatchString(*in.Source), 400, "source: http or https address up to 500 characters")
	}
	r.Title = in.Title
	r.Servings = in.Servings
	r.Minutes = in.Minutes
	r.Ingredients = in.Ingredients
	r.Steps = in.Steps
	r.Source = in.Source
}

func pantryAmount(c *Req, name, unit string) int64 {
	var n int64
	err := c.QueryRow("SELECT amount FROM pantry WHERE name = ? AND unit = ?", name, unit).Scan(&n)
	if err == sql.ErrNoRows {
		return 0
	}
	check(err)
	return n
}

func parseDate(s string) time.Time {
	require(dateRe.MatchString(s), 400, "date: YYYY-MM-DD")
	t, err := time.Parse("2006-01-02", s)
	require(err == nil, 400, "date: YYYY-MM-DD")
	return t
}

func rangeParam(c *Req) (string, string) {
	q := c.URL.Query()
	from, to := q.Get("from"), q.Get("to")
	a, b := parseDate(from), parseDate(to)
	require(!a.After(b), 400, "from is after to")
	require(b.Sub(a) <= 30*24*time.Hour, 400, "at most 31 days")
	return from, to
}

func servingsParam(c *Req) int64 {
	n, err := strconv.ParseInt(c.URL.Query().Get("servings"), 10, 64)
	require(err == nil && n >= 1 && n <= 50, 400, "servings: integer 1 to 50")
	return n
}

// --- endpoints: recipes

func createRecipe(c *Req) any {
	var r Recipe
	c.readRecipe(&r)
	var id int64
	check(c.QueryRow(`INSERT INTO recipes (title, servings, minutes, ingredients, steps, source)
		VALUES (?, ?, ?, ?, ?, ?) RETURNING id`,
		r.Title, r.Servings, r.Minutes, r.Ingredients, r.Steps, r.Source).Scan(&id))
	return c.recipe(id)
}

func updateRecipe(c *Req) any {
	r := c.recipe(c.id("id"))
	c.readRecipe(&r) // keeps ID and Cooked
	must(c.Exec(`UPDATE recipes SET title = ?, servings = ?, minutes = ?, ingredients = ?, steps = ?, source = ? WHERE id = ?`,
		r.Title, r.Servings, r.Minutes, r.Ingredients, r.Steps, r.Source, r.ID))
	return c.recipe(r.ID)
}

func searchRecipes(c *Req, text, ingredient, order string) []Recipe {
	name := strings.ToLower(ingredient)
	return list[Recipe](c, selectRecipes+`WHERE contains(title, ?)
		AND (? = '' OR EXISTS (SELECT 1 FROM json_each(recipes.ingredients) WHERE json_extract(value, '$.name') = ?))
		ORDER BY `+order, text, name, name)
}

func listRecipes(c *Req) any {
	q := c.URL.Query()
	order := map[string]string{
		"title":   "title, id",
		"minutes": "minutes, title, id",
		"cooked":  "cooked DESC, title, id",
	}[cmp.Or(q.Get("sort"), "title")]
	require(order != "", 400, "sort: title, minutes or cooked")
	return searchRecipes(c, q.Get("q"), q.Get("ingredient"), order)
}

func getRecipe(c *Req) any {
	r := c.recipe(c.id("id"))
	if c.URL.Query().Has("servings") {
		r = r.scaled(servingsParam(c))
	}
	return r
}

func deleteRecipe(c *Req) any {
	id := c.id("id")
	c.recipe(id) // 404 if unknown
	must(c.Exec("DELETE FROM plan WHERE recipe_id = ?", id))
	must(c.Exec("DELETE FROM recipes WHERE id = ?", id))
	return nil
}

func cook(c *Req) any {
	r := c.recipe(c.id("id"))
	var in struct{ Servings int64 }
	c.read(&in)
	require(in.Servings >= 1 && in.Servings <= 50, 400, "servings: integer 1 to 50")
	r = r.scaled(in.Servings)
	var missing []Item
	for _, it := range r.Ingredients {
		if have := pantryAmount(c, it.Name, it.Unit); have < it.Amount {
			missing = append(missing, Item{it.Name, it.Unit, it.Amount - have})
		}
	}
	if missing != nil {
		panic(Error{Status: 409, Message: "not enough in the pantry", Missing: missing})
	}
	for _, it := range r.Ingredients {
		left := pantryAmount(c, it.Name, it.Unit) - it.Amount
		if left == 0 {
			must(c.Exec("DELETE FROM pantry WHERE name = ? AND unit = ?", it.Name, it.Unit))
		} else {
			must(c.Exec("UPDATE pantry SET amount = ? WHERE name = ? AND unit = ?", left, it.Name, it.Unit))
		}
	}
	must(c.Exec("UPDATE recipes SET cooked = cooked + 1 WHERE id = ?", r.ID))
	r.Cooked++
	return r
}

// --- endpoints: pantry

func addPantry(c *Req) any {
	var in Item
	c.read(&in)
	checkItem(&in)
	have := pantryAmount(c, in.Name, in.Unit)
	total := have + in.Amount
	require(total <= 1000000, 409, "more than 1000000 of one thing")
	must(c.Exec(`INSERT INTO pantry (name, unit, amount) VALUES (?, ?, ?)
		ON CONFLICT (name, unit) DO UPDATE SET amount = excluded.amount`, in.Name, in.Unit, total))
	in.Amount = total
	return in
}

func listPantry(c *Req) any {
	return list[Item](c, "SELECT name, unit, amount FROM pantry ORDER BY name, unit")
}

// --- endpoints: plan and shopping

func setPlan(c *Req) any {
	parseDate(c.PathValue("date"))
	date, meal := c.PathValue("date"), c.PathValue("meal")
	require(meal == "lunch" || meal == "dinner", 400, "meal: lunch or dinner")
	var in struct {
		RecipeID *int64 `json:"recipe_id"`
		Servings int64  `json:"servings"`
	}
	c.read(&in)
	require(in.RecipeID != nil, 400, "recipe_id missing")
	require(in.Servings >= 1 && in.Servings <= 50, 400, "servings: integer 1 to 50")
	r := c.recipe(*in.RecipeID)
	must(c.Exec(`INSERT INTO plan (date, meal, recipe_id, servings) VALUES (?, ?, ?, ?)
		ON CONFLICT (date, meal) DO UPDATE SET recipe_id = excluded.recipe_id, servings = excluded.servings`,
		date, meal, r.ID, in.Servings))
	return PlanMeal{Date: date, Meal: meal, RecipeID: r.ID, Title: r.Title, Servings: in.Servings}
}

func listPlan(c *Req) any {
	from, to := rangeParam(c)
	return list[PlanMeal](c, planQuery+`WHERE p.date BETWEEN ? AND ?
		ORDER BY p.date, CASE p.meal WHEN 'lunch' THEN 0 ELSE 1 END`, from, to)
}

func shopping(c *Req) any {
	from, to := rangeParam(c)
	meals := list[PlanMeal](c, planQuery+"WHERE p.date BETWEEN ? AND ?", from, to)
	type key [2]string
	need := map[key]int64{}
	for _, m := range meals {
		r := c.recipe(m.RecipeID).scaled(m.Servings)
		for _, it := range r.Ingredients {
			need[key{it.Name, it.Unit}] += it.Amount
		}
	}
	out := []Item{}
	for k, amount := range need {
		if have := pantryAmount(c, k[0], k[1]); amount > have {
			out = append(out, Item{k[0], k[1], amount - have})
		}
	}
	slices.SortFunc(out, func(a, b Item) int {
		return cmp.Or(cmp.Compare(a.Name, b.Name), cmp.Compare(a.Unit, b.Unit))
	})
	return out
}

// --- HTML pages

type indexView struct {
	Q       string
	Recipes []Recipe
}

type recipeView struct {
	Title       string
	Servings    int64
	Minutes     int64
	Ingredients []Item
	Steps       []string
	Source      string
}

var indexTmpl = template.Must(template.New("index").Parse(`<!doctype html><meta charset="utf-8"><title>Recipes</title>
<h1>Recipes</h1>
<form><input name="q" value="{{.Q}}"><button>Search</button></form>
<ul>{{range .Recipes}}<li><a href="/recipes/{{.ID}}/page">{{.Title}}</a></li>{{end}}</ul>`))

var recipeTmpl = template.Must(template.New("recipe").Parse(`<!doctype html><meta charset="utf-8"><title>{{.Title}}</title>
<h1>{{.Title}}</h1>
<p>Servings: {{.Servings}}, minutes: {{.Minutes}}</p>
<h2>Ingredients</h2>
<ul>{{range .Ingredients}}<li>{{.Amount}} {{.Unit}} {{.Name}}</li>{{end}}</ul>
<h2>Steps</h2>
<ol>{{range .Steps}}<li>{{.}}</li>{{end}}</ol>
{{if .Source}}<p><a href="{{.Source}}">Source</a></p>{{end}}`))

// --- main

func main() {
	sqlite.MustRegisterDeterministicScalarFunction("contains", 2, func(_ *sqlite.FunctionContext, a []driver.Value) (driver.Value, error) {
		return strings.Contains(strings.ToLower(a[0].(string)), strings.ToLower(a[1].(string))), nil
	})
	check(os.MkdirAll(os.Args[2], 0o755))
	db = must(sql.Open("sqlite", "file:"+os.Args[2]+"/data.db?_txlock=immediate&_pragma=busy_timeout(20000)"+
		"&_pragma=journal_mode(WAL)&_pragma=synchronous(NORMAL)&_pragma=foreign_keys(1)"))
	db.SetMaxIdleConns(64)
	must(db.Exec(schema))

	handle("/", 404, func(c *Req) any { panic(Error{Status: 404, Message: "not found"}) })
	handle("GET /health", 200, func(c *Req) any { return "ok" })

	handle("GET /{$}", 200, func(c *Req) any {
		q := c.URL.Query().Get("q")
		return Page{indexTmpl, indexView{Q: q, Recipes: searchRecipes(c, q, "", "title, id")}}
	})
	handle("GET /recipes/{id}/page", 200, func(c *Req) any {
		r := c.recipe(c.id("id"))
		v := recipeView{
			Title:       r.Title,
			Servings:    r.Servings,
			Minutes:     r.Minutes,
			Ingredients: []Item(r.Ingredients),
			Steps:       []string(r.Steps),
		}
		if r.Source != nil {
			v.Source = *r.Source
		}
		return Page{recipeTmpl, v}
	})

	handle("POST /recipes", 201, createRecipe)
	handle("GET /recipes", 200, listRecipes)
	handle("GET /recipes/{id}", 200, getRecipe)
	handle("PUT /recipes/{id}", 200, updateRecipe)
	handle("DELETE /recipes/{id}", 204, deleteRecipe)
	handle("POST /recipes/{id}/cook", 200, cook)

	handle("POST /pantry", 200, addPantry)
	handle("GET /pantry", 200, listPantry)

	handle("PUT /plan/{date}/{meal}", 200, setPlan)
	handle("GET /plan", 200, listPlan)
	handle("GET /shopping", 200, shopping)

	log.Fatal((&http.Server{Addr: "127.0.0.1:" + os.Args[1], ReadTimeout: time.Minute}).ListenAndServe())
}
```