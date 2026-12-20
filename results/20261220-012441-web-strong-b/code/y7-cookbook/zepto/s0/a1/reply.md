```zepto
# Cookbook and pantry: recipes, a meal plan, the pantry and a shopping list.

struct Ingredient {
    name: str(1..60)
    unit: str("g" | "ml" | "piece")
    amount: int(1..100000)
}

struct RecipeIn {
    title: str(1..100)
    servings: int(1..50)
    minutes: int(1..1440)
    ingredients: [Ingredient](1..50)
    steps: [str(1..1000)](1..50)
    source: str?
}

struct RecipeView {
    id: int
    title: str
    servings: int
    minutes: int
    ingredients: [Ingredient]
    steps: [str]
    source: str?
    cooked: int
}

struct CookIn {
    servings: int(1..50)
}

struct CookMissing {
    error: str
    missing: [Ingredient]
}

struct PlanIn {
    recipe_id: int
    servings: int(1..50)
}

struct PlanOut {
    date: str
    meal: str
    recipe_id: int
    title: str
    servings: int
}

table Recipe {
    title: str
    servings: int
    minutes: int
    ingredients: [Ingredient]
    steps: [str]
    source: str?
    cooked: int = 0
}

table Pantry {
    name: str
    unit: str
    amount: int
}

table Plan {
    date: str
    meal: str
    recipe_id: int
    servings: int
}

fn ceil_div(a: int, b: int) -> int {
    return (a + b - 1) // b
}

# Lower-cases names and rejects an ingredient given twice.
fn clean(items: [Ingredient]) -> [Ingredient] {
    let out: [Ingredient] = []
    let seen: {(str, str)} = set()
    for i in items {
        let name = i.name.lower()
        if (name, i.unit) in seen {
            fail(400, f"ingredient {name} ({i.unit}) is listed twice")
        }
        seen.add((name, i.unit))
        out.append(Ingredient(name, i.unit, i.amount))
    }
    return out
}

fn check_source(url: str?) {
    if url == none { return }
    let text = url!
    if len(list(text)) > 500 { fail(400, "source is longer than 500 characters") }
    if not (text.startswith("http://") or text.startswith("https://")) {
        fail(400, "source must start with http:// or https://")
    }
}

# The amounts of a recipe converted to another number of servings.
fn scaled(r: Recipe, wanted: int) -> [Ingredient] {
    return [Ingredient(i.name, i.unit, ceil_div(i.amount * wanted, r.servings)) for i in r.ingredients]
}

fn make_view(r: Recipe, servings: int, ings: [Ingredient]) -> RecipeView {
    return RecipeView(id=r.id, title=r.title, servings=servings, minutes=r.minutes, ingredients=ings, steps=r.steps, source=r.source, cooked=r.cooked)
}

fn have(name: str, unit: str) -> int {
    let row = Pantry.find(name=name, unit=unit)
    if row == none { return 0 }
    return row.amount
}

fn wanted_servings(text: str) -> int {
    let n = parse_int(text)
    if n == none { fail(400, "servings must be a whole number from 1 to 50") }
    let w = n!
    if w < 1 or w > 50 { fail(400, "servings must be a whole number from 1 to 50") }
    return w
}

# Checks a date range: from not after to, at most 31 days including both ends.
fn check_range(from: str, to: str) {
    if from > to { fail(400, "from must not be after to") }
    let days = (unix_time(to) - unix_time(from)) // 86400 + 1
    if days > 31 { fail(400, "a range can cover at most 31 days") }
}

fn plan_out(p: Plan) -> PlanOut {
    let r = Recipe.get(p.recipe_id)!
    return PlanOut(date=p.date, meal=p.meal, recipe_id=p.recipe_id, title=r.title, servings=p.servings)
}

route GET "/health" () -> {str: str} {
    return {"status": "ok"}
}

# ---- Recipes ----

route POST "/recipes" (body: RecipeIn) -> 201 Recipe {
    check_source(body.source)
    let ings = clean(body.ingredients)
    return Recipe.add(
        title=body.title,
        servings=body.servings,
        minutes=body.minutes,
        ingredients=ings,
        steps=body.steps,
        source=body.source
    )
}

route GET "/recipes" (q: str = "", ingredient: str = "", sort: str("title" | "minutes" | "cooked") = "title") -> [Recipe] {
    let needle = q.lower()
    let want = ingredient.lower()
    let found = [r for r in Recipe if needle in r.title.lower()]
    if want != "" {
        found = [r for r in found if want in [i.name for i in r.ingredients]]
    }
    if sort == "minutes" {
        found.sort(key=r => (r.minutes, r.title))
    } elif sort == "cooked" {
        found.sort(key=r => (-r.cooked, r.title))
    } else {
        found.sort(key=r => r.title)
    }
    return found
}

route GET "/recipes/{id}" (id: int, servings: str = "") -> RecipeView {
    let r = Recipe.get(id) ?? fail(404, "no such recipe")
    if servings == "" {
        return make_view(r, r.servings, r.ingredients)
    }
    let wanted = wanted_servings(servings)
    return make_view(r, wanted, scaled(r, wanted))
}

route PUT "/recipes/{id}" (id: int, body: RecipeIn) -> Recipe {
    let r = Recipe.get(id) ?? fail(404, "no such recipe")
    check_source(body.source)
    let ings = clean(body.ingredients)
    r.title = body.title
    r.servings = body.servings
    r.minutes = body.minutes
    r.ingredients = ings
    r.steps = body.steps
    r.source = body.source
    return r
}

route DELETE "/recipes/{id}" (id: int) {
    let r = Recipe.get(id) ?? fail(404, "no such recipe")
    for p in Plan.all(recipe_id=id) {
        p.delete()
    }
    r.delete()
}

route POST "/recipes/{id}/cook" (id: int, body: CookIn) -> Response {
    let r = Recipe.get(id) ?? fail(404, "no such recipe")
    let need = scaled(r, body.servings)
    let missing: [Ingredient] = []
    for i in need {
        let lacking = i.amount - have(i.name, i.unit)
        if lacking > 0 {
            missing.append(Ingredient(i.name, i.unit, lacking))
        }
    }
    if len(missing) > 0 {
        let err = CookMissing(error="not enough in the pantry", missing=missing)
        return Response(to_json(err), status=409, type="application/json")
    }
    for i in need {
        let row = Pantry.find(name=i.name, unit=i.unit)!
        row.amount -= i.amount
        if row.amount == 0 {
            row.delete()
        }
    }
    r.cooked += 1
    return Response(to_json(make_view(r, body.servings, need)), status=200, type="application/json")
}

# ---- Pantry ----

route GET "/pantry" () -> [Ingredient] {
    let items = [Ingredient(p.name, p.unit, p.amount) for p in Pantry if p.amount > 0]
    items.sort(key=i => (i.name, i.unit))
    return items
}

route POST "/pantry" (body: Ingredient) -> Ingredient {
    let name = body.name.lower()
    let row = Pantry.find(name=name, unit=body.unit)
    if row == none {
        Pantry.add(name=name, unit=body.unit, amount=body.amount)
        return Ingredient(name, body.unit, body.amount)
    }
    if row.amount + body.amount > 1000000 {
        fail(409, "there is already more than 1000000 of this")
    }
    row.amount += body.amount
    return Ingredient(name, body.unit, row.amount)
}

# ---- Plan and shopping ----

route PUT "/plan/{date}/{meal}" (date: str(date), meal: str("lunch" | "dinner"), body: PlanIn) -> PlanOut {
    let r = Recipe.get(body.recipe_id) ?? fail(404, "no such recipe")
    for old in Plan.all(date=date, meal=meal) {
        old.delete()
    }
    let p = Plan.add(date=date, meal=meal, recipe_id=body.recipe_id, servings=body.servings)
    return PlanOut(date=date, meal=meal, recipe_id=p.recipe_id, title=r.title, servings=p.servings)
}

route GET "/plan" (from: str(date), to: str(date)) -> [PlanOut] {
    check_range(from, to)
    let found = [m for m in Plan if m.date >= from and m.date <= to]
    found.sort(key=m => (m.date, m.meal == "dinner"))
    return [plan_out(m) for m in found]
}

route GET "/shopping" (from: str(date), to: str(date)) -> [Ingredient] {
    check_range(from, to)
    let need: {(str, str): int} = {}
    for m in [p for p in Plan if p.date >= from and p.date <= to] {
        let r = Recipe.get(m.recipe_id)!
        for i in scaled(r, m.servings) {
            let k = (i.name, i.unit)
            need[k] = need.get(k, 0) + i.amount
        }
    }
    let out: [Ingredient] = []
    for pair, total in need.items() {
        let nm, un = pair
        let buy = total - have(nm, un)
        if buy > 0 {
            out.append(Ingredient(nm, un, buy))
        }
    }
    out.sort(key=i => (i.name, i.unit))
    return out
}

# ---- HTML pages ----

route GET "/" (q: str = "") -> Html {
    let needle = q.lower()
    let found = [r for r in Recipe if needle in r.title.lower()]
    found.sort(key=r => r.title)
    let items = [html"<li><a href='/recipes/{r.id}/page'>{r.title}</a></li>" for r in found]
    return html"<!doctype html><meta charset='utf-8'><title>Recipes</title><h1>Recipes</h1><form method='get' action='/'><input name='q' value='{q}'> <button>Search</button></form><ul>{items}</ul>"
}

route GET "/recipes/{id}/page" (id: int) -> Html {
    let r = Recipe.get(id) ?? fail(404, "no such recipe")
    let ings = [html"<li>{i.amount} {i.unit} {i.name}</li>" for i in r.ingredients]
    let steps = [html"<li>{s}</li>" for s in r.steps]
    let link: Html = html""
    if r.source != none {
        let url = r.source!
        link = html"<p><a href='{url}'>Source</a></p>"
    }
    return html"<!doctype html><meta charset='utf-8'><title>{r.title}</title><h1>{r.title}</h1><p>Serves {r.servings}, {r.minutes} minutes</p><h2>Ingredients</h2><ul>{ings}</ul><h2>Steps</h2><ol>{steps}</ol>{link}"
}

fn main() {
    serve(port=int(args()[0]), data=args()[1])
}
```