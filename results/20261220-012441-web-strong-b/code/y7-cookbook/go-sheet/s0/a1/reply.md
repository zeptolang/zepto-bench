```go
package main

import (
	"cmp"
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
CREATE TABLE IF NOT EXISTS recipes (id INTEGER PRIMARY KEY, title TEXT NOT NULL, servings INTEGER NOT NULL,
	minutes INTEGER NOT NULL, ingredients TEXT NOT NULL, steps TEXT NOT NULL, source TEXT, cooked INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS pantry (name TEXT NOT NULL, unit TEXT NOT NULL, amount INTEGER NOT NULL,
	PRIMARY KEY (name, unit));
CREATE TABLE IF NOT EXISTS plan (date TEXT NOT NULL, meal TEXT NOT NULL,
	recipe_id INTEGER NOT NULL REFERENCES recipes ON DELETE CASCADE, servings INTEGER NOT NULL,
	PRIMARY KEY (date, meal));`

// --- helpers

type Error struct {
	Status  int    `json:"-"`
	Message string `json:"error"`
}

// shortage is the 409 answer of cook: what the pantry lacks.
type shortage struct {
	Message string       `json:"error"`
	Missing []Ingredient `json:"missing"`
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
	body []byte
}

type Page struct {
	T    *template.Template
	Data any
}

var db *sql.DB

// handle runs f in one transaction. GET is read-only, other methods use BEGIN IMMEDIATE.
func handle(pattern string, status int, f func(c *Req) any) {
	http.HandleFunc(pattern, func(w http.ResponseWriter, r *http.Request) {
		send := func(status int, v any) {
			if status == http.StatusNoContent {
				w.WriteHeader(status)
				return
			}
			w.Header().Set("Content-Type", "application/json")
			w.WriteHeader(status)
			json.MarshalWrite(w, v)
		}
		defer func() {
			switch e := recover().(type) {
			case nil:
			case Error:
				send(e.Status, e)
			case shortage:
				send(http.StatusConflict, e)
			default:
				log.Println(pattern, e, string(debug.Stack()))
				send(http.StatusInternalServerError, Error{Message: "internal error"})
			}
		}()
		body, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 1<<20))
		if err != nil {
			io.CopyN(io.Discard, r.Body, 32<<20) // else the client misses the answer
			panic(Error{413, "body over 1 MB"})
		}
		c := &Req{Request: r, body: body}
		c.Tx = must(db.BeginTx(r.Context(), &sql.TxOptions{ReadOnly: r.Method == http.MethodGet}))
		defer c.Rollback()
		out := f(c)
		check(c.Commit())
		if page, ok := out.(Page); ok {
			w.Header().Set("Content-Security-Policy", "default-src 'none'")
			w.Header().Set("Content-Type", "text/html; charset=utf-8")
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
	return must(c.Exec(query, args...))
}

// list reads rows into structs, columns in field order.
func list[T any](c *Req, query string, args ...any) []T {
	rows := must(c.Query(query, args...))
	defer rows.Close()
	out := []T{}
	for rows.Next() {
		var item T
		v := reflect.ValueOf(&item).Elem()
		var targets []any
		for i := range v.NumField() {
			targets = append(targets, v.Field(i).Addr().Interface())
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

// scale converts an amount from one number of servings to another, rounding up.
func scale(amount, from, to int64) int64 {
	return (amount*to + from - 1) / from
}

// stock returns what the pantry holds of name and unit.
func (c *Req) stock(name, unit string) (amount int64) {
	err := c.QueryRow("SELECT amount FROM pantry WHERE name = ? AND unit = ?", name, unit).Scan(&amount)
	if err != sql.ErrNoRows {
		check(err)
	}
	return amount
}

func (c *Req) setStock(name, unit string, amount int64) {
	if amount == 0 {
		c.exec("DELETE FROM pantry WHERE name = ? AND unit = ?", name, unit)
		return
	}
	c.exec("INSERT INTO pantry (name, unit, amount) VALUES (?, ?, ?) ON CONFLICT (name, unit) DO UPDATE SET amount = excluded.amount",
		name, unit, amount)
}

func parseDate(s string) time.Time {
	t, err := time.Parse(time.DateOnly, s)
	require(err == nil && t.Format(time.DateOnly) == s, 400, "date: like 2031-05-20")
	return t
}

// dateRange reads and checks from and to of the query.
func (c *Req) dateRange() (from, to string) {
	q := c.URL.Query()
	from, to = q.Get("from"), q.Get("to")
	f, t := parseDate(from), parseDate(to)
	require(!f.After(t) && t.Sub(f) <= 30*24*time.Hour, 400, "from and to: at most 31 days, from not after to")
	return from, to
}

func servingsParam(s string) int64 {
	n, err := strconv.ParseInt(s, 10, 64)
	require(err == nil && n >= 1 && n <= 50, 400, "servings: 1 to 50")
	return n
}

// --- types

var units = map[string]bool{"g": true, "ml": true, "piece": true}

var sourceURL = regexp.MustCompile(`^https?://\S+$`)

type Ingredient struct {
	Name   string `json:"name"`
	Unit   string `json:"unit"`
	Amount int64  `json:"amount"`
}

// validate lowercases the name and checks the limits. Also used for pantry items.
func (in *Ingredient) validate() {
	in.Name = strings.ToLower(in.Name)
	require(length(in.Name, 1, 60), 400, "name: 1 to 60 characters")
	require(units[in.Unit], 400, "unit: g, ml or piece")
	require(in.Amount >= 1 && in.Amount <= 100000, 400, "amount: integer 1 to 100000")
}

type Recipe struct {
	ID          int64            `json:"id"`
	Title       string           `json:"title"`
	Servings    int64            `json:"servings"`
	Minutes     int64            `json:"minutes"`
	Ingredients List[Ingredient] `json:"ingredients"`
	Steps       List[string]     `json:"steps"`
	Source      *string          `json:"source"`
	Cooked      int64            `json:"cooked"`
}

type recipeIn struct {
	Title       string            `json:"title"`
	Servings    int64             `json:"servings"`
	Minutes     int64             `json:"minutes"`
	Ingredients List[Ingredient]  `json:"ingredients"`
	Steps       List[string]      `json:"steps"`
	Source      *string           `json:"source"`
}

// scaled returns the recipe converted to the given number of servings.
func (r Recipe) scaled(servings int64) Recipe {
	out := r
	out.Servings = servings
	out.Ingredients = make(List[Ingredient], len(r.Ingredients))
	for i, ing := range r.Ingredients {
		ing.Amount = scale(ing.Amount, r.Servings, servings)
		out.Ingredients[i] = ing
	}
	return out
}

const selectRecipes = "SELECT id, title, servings, minutes, ingredients, steps, source, cooked FROM recipes "

func (c *Req) recipe(id int64) Recipe {
	return one[Recipe](c, selectRecipes+"WHERE id = ?", id)
}

// readRecipe reads a full recipe and checks every field.
func (c *Req) readRecipe() (in recipeIn) {
	c.read(&in)
	require(length(in.Title, 1, 100), 400, "title: 1 to 100 characters")
	require(in.Servings >= 1 && in.Servings <= 50, 400, "servings: 1 to 50")
	require(in.Minutes >= 1 && in.Minutes <= 1440, 400, "minutes: 1 to 1440")
	require(len(in.Ingredients) >= 1 && len(in.Ingredients) <= 50, 400, "ingredients: 1 to 50")
	seen := map[[2]string]bool{}
	for i := range in.Ingredients {
		ing := &in.Ingredients[i]
		ing.validate()
		key := [2]string{ing.Name, ing.Unit}
		require(!seen[key], 400, "the same ingredient and unit twice")
		seen[key] = true
	}
	require(len(in.Steps) >= 1 && len(in.Steps) <= 50, 400, "steps: 1 to 50")
	for _, step := range in.Steps {
		require(length(step, 1, 1000), 400, "step: 1 to 1000 characters")
	}
	require(in.Source == nil || (length(*in.Source, 1, 500) && sourceURL.MatchString(*in.Source)), 400,
		"source: http or https address up to 500 characters")
	return in
}

type Meal struct {
	Date     string `json:"date"`
	Meal     string `json:"meal"`
	RecipeID int64  `json:"recipe_id"`
	Title    string `json:"title"`
	Servings int64  `json:"servings"`
}

const selectMeals = "SELECT plan.date, plan.meal, plan.recipe_id, recipes.title, plan.servings FROM plan JOIN recipes ON recipes.id = plan.recipe_id "

// planned is one planned meal with the ingredients of its recipe.
type planned struct {
	Servings       int64
	RecipeServings int64
	Ingredients    List[Ingredient]
}

type item struct{ name, unit string }

// --- endpoints: recipes

func createRecipe(c *Req) any {
	in := c.readRecipe()
	var id int64
	check(c.QueryRow("INSERT INTO recipes (title, servings, minutes, ingredients, steps, source) VALUES (?, ?, ?, ?, ?, ?) RETURNING id",
		in.Title, in.Servings, in.Minutes, in.Ingredients, in.Steps, in.Source).Scan(&id))
	return c.recipe(id)
}

func updateRecipe(c *Req) any {
	id := c.id("id")
	in := c.readRecipe()
	c.recipe(id)
	c.exec("UPDATE recipes SET title = ?, servings = ?, minutes = ?, ingredients = ?, steps = ?, source = ? WHERE id = ?",
		in.Title, in.Servings, in.Minutes, in.Ingredients, in.Steps, in.Source, id)
	return c.recipe(id)
}

var recipeOrder = map[string]string{
	"title":   "title, id",
	"minutes": "minutes, title, id",
	"cooked":  "cooked DESC, title, id",
}

func listRecipes(c *Req) any {
	q := c.URL.Query()
	order := recipeOrder[cmp.Or(q.Get("sort"), "title")]
	require(order != "", 400, "sort: title, minutes or cooked")
	ingredient := strings.ToLower(q.Get("ingredient"))
	return list[Recipe](c, selectRecipes+
		"WHERE contains(title, ?) AND (? = '' OR EXISTS (SELECT 1 FROM json_each(recipes.ingredients) WHERE json_extract(value, '$.name') = ?)) ORDER BY "+order,
		q.Get("q"), ingredient, ingredient)
}

func getRecipe(c *Req) any {
	q := c.URL.Query()
	var servings int64
	if q.Has("servings") {
		servings = servingsParam(q.Get("servings"))
	}
	r := c.recipe(c.id("id"))
	if servings == 0 {
		return r
	}
	return r.scaled(servings)
}

func deleteRecipe(c *Req) any {
	id := c.id("id")
	c.recipe(id)
	c.exec("DELETE FROM plan WHERE recipe_id = ?", id)
	c.exec("DELETE FROM recipes WHERE id = ?", id)
	return nil
}

func cook(c *Req) any {
	var in struct {
		Servings int64 `json:"servings"`
	}
	c.read(&in)
	require(in.Servings >= 1 && in.Servings <= 50, 400, "servings: 1 to 50")
	r := c.recipe(c.id("id")).scaled(in.Servings)
	var missing []Ingredient
	for _, ing := range r.Ingredients {
		if have := c.stock(ing.Name, ing.Unit); have < ing.Amount {
			missing = append(missing, Ingredient{ing.Name, ing.Unit, ing.Amount - have})
		}
	}
	if len(missing) > 0 {
		panic(shortage{"not enough in the pantry", missing})
	}
	for _, ing := range r.Ingredients {
		c.setStock(ing.Name, ing.Unit, c.stock(ing.Name, ing.Unit)-ing.Amount)
	}
	c.exec("UPDATE recipes SET cooked = cooked + 1 WHERE id = ?", r.ID)
	r.Cooked++
	return r
}

// --- endpoints: pantry

func addPantry(c *Req) any {
	var in Ingredient
	c.read(&in)
	in.validate()
	have := c.stock(in.Name, in.Unit)
	require(have+in.Amount <= 1000000, 409, "the pantry holds at most 1000000 of one thing")
	c.setStock(in.Name, in.Unit, have+in.Amount)
	return Ingredient{in.Name, in.Unit, have + in.Amount}
}

func listPantry(c *Req) any {
	return list[Ingredient](c, "SELECT name, unit, amount FROM pantry WHERE amount > 0 ORDER BY name, unit")
}

// --- endpoints: plan

func putPlan(c *Req) any {
	date, meal := c.PathValue("date"), c.PathValue("meal")
	parseDate(date)
	require(meal == "lunch" || meal == "dinner", 400, "meal: lunch or dinner")
	var in struct {
		RecipeID *int64 `json:"recipe_id"`
		Servings int64  `json:"servings"`
	}
	c.read(&in)
	require(in.RecipeID != nil, 400, "recipe_id missing")
	require(in.Servings >= 1 && in.Servings <= 50, 400, "servings: 1 to 50")
	c.recipe(*in.RecipeID)
	c.exec("INSERT INTO plan (date, meal, recipe_id, servings) VALUES (?, ?, ?, ?) ON CONFLICT (date, meal) DO UPDATE SET recipe_id = excluded.recipe_id, servings = excluded.servings",
		date, meal, *in.RecipeID, in.Servings)
	return one[Meal](c, selectMeals+"WHERE plan.date = ? AND plan.meal = ?", date, meal)
}

func listPlan(c *Req) any {
	from, to := c.dateRange()
	return list[Meal](c, selectMeals+
		"WHERE plan.date BETWEEN ? AND ? ORDER BY plan.date, CASE plan.meal WHEN 'lunch' THEN 0 ELSE 1 END", from, to)
}

func shopping(c *Req) any {
	from, to := c.dateRange()
	need := map[item]int64{}
	meals := list[planned](c, "SELECT plan.servings, recipes.servings, recipes.ingredients FROM plan JOIN recipes ON recipes.id = plan.recipe_id WHERE plan.date BETWEEN ? AND ?", from, to)
	for _, p := range meals {
		for _, ing := range p.Ingredients {
			need[item{ing.Name, ing.Unit}] += scale(ing.Amount, p.RecipeServings, p.Servings)
		}
	}
	out := []Ingredient{}
	for k, n := range need {
		have := c.stock(k.name, k.unit)
		if n > have {
			out = append(out, Ingredient{k.name, k.unit, n - have})
		}
	}
	slices.SortFunc(out, func(a, b Ingredient) int {
		return cmp.Or(cmp.Compare(a.Name, b.Name), cmp.Compare(a.Unit, b.Unit))
	})
	return out
}

// --- HTML pages

var indexTmpl = template.Must(template.New("index").Parse(`<!doctype html><meta charset="utf-8"><title>Recipes</title>
<h1>Recipes</h1>
<form method="get" action="/"><input type="search" name="q" value="{{.Q}}"> <button>Search</button></form>
<ul>{{range .Recipes}}<li><a href="/recipes/{{.ID}}/page">{{.Title}}</a></li>{{end}}</ul>`))

var recipeTmpl = template.Must(template.New("recipe").Parse(`<!doctype html><meta charset="utf-8"><title>{{.Title}}</title>
<h1>{{.Title}}</h1>
<p>Servings: {{.Servings}}</p>
<h2>Ingredients</h2>
<ul>{{range .Ingredients}}<li>{{.Amount}} {{.Unit}} {{.Name}}</li>{{end}}</ul>
<h2>Steps</h2>
<ol>{{range .Steps}}<li>{{.}}</li>{{end}}</ol>
{{with .Source}}<p><a href="{{.}}">Source</a></p>{{end}}`))

type indexView struct {
	Q       string
	Recipes []Recipe
}

type recipeView struct {
	Title       string
	Servings    int64
	Ingredients []Ingredient
	Steps       []string
	Source      string
}

func indexPage(c *Req) any {
	q := c.URL.Query().Get("q")
	recipes := list[Recipe](c, selectRecipes+"WHERE contains(title, ?) ORDER BY title, id", q)
	return Page{indexTmpl, indexView{q, recipes}}
}

func recipePage(c *Req) any {
	r := c.recipe(c.id("id"))
	v := recipeView{Title: r.Title, Servings: r.Servings, Ingredients: r.Ingredients, Steps: r.Steps}
	if r.Source != nil {
		v.Source = *r.Source
	}
	return Page{recipeTmpl, v}
}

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

	handle("/", 404, func(c *Req) any { panic(Error{404, "not found"}) })
	handle("GET /{$}", 200, indexPage)
	handle("GET /health", 200, func(c *Req) any { return "ok" })
	handle("POST /recipes", 201, createRecipe)
	handle("GET /recipes", 200, listRecipes)
	handle("GET /recipes/{id}", 200, getRecipe)
	handle("PUT /recipes/{id}", 200, updateRecipe)
	handle("DELETE /recipes/{id}", 204, deleteRecipe)
	handle("POST /recipes/{id}/cook", 200, cook)
	handle("GET /recipes/{id}/page", 200, recipePage)
	handle("POST /pantry", 200, addPantry)
	handle("GET /pantry", 200, listPantry)
	handle("PUT /plan/{date}/{meal}", 200, putPlan)
	handle("GET /plan", 200, listPlan)
	handle("GET /shopping", 200, shopping)

	log.Fatal((&http.Server{Addr: "127.0.0.1:" + os.Args[1], ReadTimeout: time.Minute}).ListenAndServe())
}
```