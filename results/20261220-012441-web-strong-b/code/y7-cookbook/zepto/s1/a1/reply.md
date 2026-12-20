```zepto
# Cookbook and pantry: recipes, a meal plan, the pantry and a shopping list.

table Recipe {
    title: str
    servings: int
    minutes: int
    ingredients: [Ingredient]
    steps: [str]
    source: str?
    cooked: int = 0
}

table PantryItem {
    name: str
    unit: str
    amount: int
}

table PlanMeal {
    day: str
    slot: str
    recipe_id: int
    servings: int
}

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
    source: str(..500)?
}

struct RecipeOut {
    id: int
    title: str
    servings: int
    minutes: int
    ingredients: [Ingredient]
    steps: [str]
    source: str?
    cooked: int
}

struct StockLine {
    name: str
    unit: str
    amount: int
}

struct PlanOut {
    date: str
    meal: str
    recipe_id: int
    title: str
    servings: int
}

struct PlanIn {
    recipe_id: int
    servings: int(1..50)
}

struct CookIn {
    servings: int(1..50)
}

struct Conflict {
    error: str
    missing: [StockLine]
}

fn ceil_div(a: int, b: int) -> int {
    return (a + b - 1) // b
}

# The recipe with every amount converted to `want` servings.
fn scaled(r: Recipe, want: int) -> RecipeOut {
    let ings: [Ingredient] = []
    for i in r.ingredients {
        ings.append(Ingredient(i.name, i.unit, ceil_div(i.amount * want, r.servings)))
    }
    return RecipeOut(r.id, r.title, want, r.minutes, ings, r.steps, r.source, r.cooked)
}

fn check_source(src: str?) {
    if src == none { return }
    let s = src!
    if not (s.startswith("http://") or s.startswith("https://")) {
        fail(400, "source must start with http:// or https://")
    }
}

# Lower-cases the names and refuses the same name and unit twice.
fn clean_ingredients(items: [Ingredient]) -> [Ingredient] {
    let out: [Ingredient] = []
    for i in items {
        let name = i.name.lower()
        for o in out {
            if o.name == name and o.unit == i.unit {
                fail(400, f"ingredient {name} ({i.unit}) is listed twice")
            }
        }
        out.append(Ingredient(name, i.unit, i.amount))
    }
    return out
}

fn recipe_matches(r: Recipe, needle: str, want: str) -> bool {
    if needle not in r.title.lower() { return false }
    if want == "" { return true }
    for i in r.ingredients {
        if i.name == want { return true }
    }
    return false
}

fn stock_amount(name: str, unit: str) -> int {
    let row = PantryItem.find(name=name, unit=unit)
    if row == none { return 0 }
    return row.amount
}

# Takes an amount out of the pantry. The caller has checked there is enough.
fn take(name: str, unit: str, amount: int) {
    let row = PantryItem.find(name=name, unit=unit)!
    let left = row.amount - amount
    if left == 0 {
        row.delete()
    } else {
        row.amount = left
    }
}

fn title_of(id: int) -> str {
    let r = Recipe.get(id)
    if r == none { return "" }
    return r.title
}

# Reads one query parameter from the request URL.
fn query_value(url: str, key: str) -> str? {
    let parts = url.split("?")
    if len(parts) < 2 { return none }
    for pair in parts[1].split("&") {
        let kv = pair.split("=")
        if len(kv) == 2 and kv[0] == key { return kv[1] }
    }
    return none
}

fn days_in_month(y: int, m: int) -> int {
    if m == 2 {
        if y % 4 == 0 and (y % 100 != 0 or y % 400 == 0) { return 29 }
        return 28
    }
    if m == 4 or m == 6 or m == 9 or m == 11 { return 30 }
    return 31
}

fn valid_date(s: str) -> bool {
    if len(s) != 10 { return false }
    if s[4] != "-" or s[7] != "-" { return false }
    if not s[:4].isdigit() or not s[5:7].isdigit() or not s[8:10].isdigit() { return false }
    let y = int(s[:4])
    let m = int(s[5:7])
    let d = int(s[8:10])
    if m < 1 or m > 12 { return false }
    return d >= 1 and d <= days_in_month(y, m)
}

# Day count of a valid date, for measuring the distance between two dates.
fn day_number(s: str) -> int {
    let y = int(s[:4])
    let m = int(s[5:7])
    let d = int(s[8:10])
    if m <= 2 { y = y - 1 }
    let era = y // 400
    let yoe = y - era * 400
    let mp = (m + 9) % 12
    let doy = (153 * mp + 2) // 5 + d - 1
    let doe = yoe * 365 + yoe // 4 - yoe // 100 + doy
    return era * 146097 + doe
}

fn check_range(req: Request) -> (str, str) {
    let first = query_value(req.url, "from") ?? fail(400, "from is required")
    let last = query_value(req.url, "to") ?? fail(400, "to is required")
    if not valid_date(first) or not valid_date(last) {
        fail(400, "from and to must be dates like 2031-05-20")
    }
    if first > last { fail(400, "from is after to") }
    if day_number(last) - day_number(first) >= 31 { fail(400, "at most 31 days") }
    return (first, last)
}

fn shopping_needs(first: str, last: str) -> [StockLine] {
    let totals: {(str, str): int} = {}
    for m in PlanMeal {
        if m.day < first or m.day > last { continue }
        let r = Recipe.get(m.recipe_id)
        if r == none { continue }
        for i in scaled(r, m.servings).ingredients {
            let key = (i.name, i.unit)
            totals[key] = totals.get(key, 0) + i.amount
        }
    }
    let lines: [StockLine] = []
    for key, total in totals.items() {
        let name, unit = key
        let have = stock_amount(name, unit)
        if total > have {
            lines.append(StockLine(name, unit, total - have))
        }
    }
    lines.sort(key=s => (s.name, s.unit))
    return lines
}

route GET "/health" () -> {str: str} {
    return {"status": "ok"}
}

route POST "/recipes" (body: RecipeIn) -> 201 RecipeOut {
    check_source(body.source)
    let ings = clean_ingredients(body.ingredients)
    let r = Recipe.add(title=body.title, servings=body.servings, minutes=body.minutes, ingredients=ings, steps=body.steps, source=body.source)
    return scaled(r, r.servings)
}

route GET "/recipes" (q: str = "", ingredient: str = "", sort: str("title" | "minutes" | "cooked") = "title") -> [RecipeOut] {
    let needle = q.lower()
    let want = ingredient.lower()
    let found = [r for r in Recipe if recipe_matches(r, needle, want)]
    if sort == "minutes" {
        found.sort(key=r => (r.minutes, r.title))
    } elif sort == "cooked" {
        found.sort(key=r => (-r.cooked, r.title))
    } else {
        found.sort(key=r => r.title)
    }
    return [scaled(r, r.servings) for r in found]
}

route GET "/recipes/{id}" (id: int, servings: int(1..50)? = none) -> RecipeOut {
    let r = Recipe.get(id) ?? fail(404, "no such recipe")
    return scaled(r, servings ?? r.servings)
}

route PUT "/recipes/{id}" (id: int, body: RecipeIn) -> RecipeOut {
    let r = Recipe.get(id) ?? fail(404, "no such recipe")
    check_source(body.source)
    let ings = clean_ingredients(body.ingredients)
    r.title = body.title
    r.servings = body.servings
    r.minutes = body.minutes
    r.ingredients = ings
    r.steps = body.steps
    r.source = body.source
    return scaled(r, r.servings)
}

route DELETE "/recipes/{id}" (id: int) {
    let r = Recipe.get(id) ?? fail(404, "no such recipe")
    for m in PlanMeal.all(recipe_id=id) {
        m.delete()
    }
    r.delete()
}

route POST "/recipes/{id}/cook" (id: int, body: CookIn) -> Response {
    let r = Recipe.get(id) ?? fail(404, "no such recipe")
    let plan = scaled(r, body.servings)
    let missing: [StockLine] = []
    for i in plan.ingredients {
        let have = stock_amount(i.name, i.unit)
        if have < i.amount {
            missing.append(StockLine(i.name, i.unit, i.amount - have))
        }
    }
    if len(missing) > 0 {
        let conflict = Conflict("not enough in the pantry", missing)
        return Response(to_json(conflict), status=409, type="application/json")
    }
    for i in plan.ingredients {
        take(i.name, i.unit, i.amount)
    }
    r.cooked = r.cooked + 1
    return Response(to_json(plan), type="application/json")
}

route POST "/pantry" (body: Ingredient) -> StockLine {
    let name = body.name.lower()
    let row = PantryItem.find(name=name, unit=body.unit)
    if row == none {
        PantryItem.add(name=name, unit=body.unit, amount=body.amount)
        return StockLine(name, body.unit, body.amount)
    }
    let total = row.amount + body.amount
    if total > 1000000 { fail(409, "the pantry cannot hold that much of this") }
    row.amount = total
    return StockLine(name, body.unit, total)
}

route GET "/pantry" () -> [StockLine] {
    let items = [StockLine(p.name, p.unit, p.amount) for p in PantryItem if p.amount > 0]
    items.sort(key=s => (s.name, s.unit))
    return items
}

route PUT "/plan/{date}/{meal}" (date: str(date), meal: str("lunch" | "dinner"), body: PlanIn) -> PlanOut {
    let r = Recipe.get(body.recipe_id) ?? fail(404, "no such recipe")
    for m in PlanMeal.all(day=date, slot=meal) {
        m.delete()
    }
    PlanMeal.add(day=date, slot=meal, recipe_id=body.recipe_id, servings=body.servings)
    return PlanOut(date, meal, body.recipe_id, r.title, body.servings)
}

route GET "/plan" (req: Request) -> [PlanOut] {
    let first, last = check_range(req)
    let found = [m for m in PlanMeal if m.day >= first and m.day <= last]
    found.sort(key=m => (m.day, m.slot == "dinner"))
    return [PlanOut(m.day, m.slot, m.recipe_id, title_of(m.recipe_id), m.servings) for m in found]
}

route GET "/shopping" (req: Request) -> [StockLine] {
    let first, last = check_range(req)
    return shopping_needs(first, last)
}

route GET "/" (q: str = "") -> Html {
    let needle = q.lower()
    let found = [r for r in Recipe if needle in r.title.lower()]
    found.sort(key=r => r.title)
    let rows = [html"<li><a href='/recipes/{r.id}/page'>{r.title}</a></li>" for r in found]
    return html"<!doctype html><title>Recipes</title><h1>Recipes</h1><form action='/'><input name='q' value='{q}'><button>Search</button></form><ul>{rows}</ul>"
}

route GET "/recipes/{id}/page" (id: int) -> Html {
    let r = Recipe.get(id) ?? fail(404, "no such recipe")
    let ing_rows = [html"<li>{i.amount} {i.unit} {i.name}</li>" for i in r.ingredients]
    let step_rows = [html"<li>{s}</li>" for s in r.steps]
    let srcs: [str] = []
    if r.source != none {
        srcs.append(r.source!)
    }
    let src_rows = [html"<p>Source: <a href='{s}'>{s}</a></p>" for s in srcs]
    return html"<!doctype html><title>{r.title}</title><h1>{r.title}</h1><p>Servings: {r.servings}</p><p>Minutes: {r.minutes}</p><h2>Ingredients</h2><ul>{ing_rows}</ul><h2>Steps</h2><ol>{step_rows}</ol>{src_rows}"
}

fn main() {
    serve(port=int(args()[0]), data=args()[1])
}
```