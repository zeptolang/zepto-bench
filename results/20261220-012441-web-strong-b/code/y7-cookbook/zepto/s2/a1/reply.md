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

struct Ingredient { name: str(1..60), unit: str("g" | "ml" | "piece"), amount: int(1..100000) }

struct Item { name: str, unit: str, amount: int }

struct RecipeIn {
    title: str(1..100)
    servings: int(1..50)
    minutes: int(1..1440)
    ingredients: [Ingredient](1..50)
    steps: [str(1..1000)](1..50)
    source: str?
}

struct RecipeOut {
    id: int
    title: str
    servings: int
    minutes: int
    ingredients: [Item]
    steps: [str]
    source: str?
    cooked: int
}

struct CookIn { servings: int(1..50) }

struct PlanIn { recipe_id: int, servings: int(1..50) }

struct PlanOut { date: str, meal: str, recipe_id: int, title: str, servings: int }

struct Shortage { error: str, missing: [Item] }

fn chars(s: str) -> int {
    return len(list(s))
}

# Lower-cases the names and refuses the same name and unit twice.
fn clean_ings(items: [Ingredient]) -> [Ingredient] {
    let seen: {(str, str)} = set()
    let out: [Ingredient] = []
    for i in items {
        let name = i.name.lower()
        if (name, i.unit) in seen {
            fail(400, "the same ingredient is listed twice")
        }
        seen.add((name, i.unit))
        out.append(Ingredient(name, i.unit, i.amount))
    }
    return out
}

fn clean_source(url: str?) -> str? {
    if url == none { return none }
    let u = url!
    if chars(u) > 500 or not (u.startswith("http://") or u.startswith("https://")) {
        fail(400, "source must be a web address starting with http:// or https://")
    }
    return u
}

# Amounts for a wanted number of servings, rounded up.
fn scaled(r: Recipe, want: int) -> [Item] {
    let out: [Item] = []
    for i in r.ingredients {
        let amount = (i.amount * want + r.servings - 1) // r.servings
        out.append(Item(i.name, i.unit, amount))
    }
    return out
}

fn view(r: Recipe, want: int) -> RecipeOut {
    return RecipeOut(r.id, r.title, want, r.minutes, scaled(r, want), r.steps, r.source, r.cooked)
}

fn wanted(s: str) -> int {
    let n = parse_int(s) ?? fail(400, "servings must be a number from 1 to 50")
    if n < 1 or n > 50 {
        fail(400, "servings must be a number from 1 to 50")
    }
    return n
}

fn have_amount(name: str, unit: str) -> int {
    let row = Pantry.find(name=name, unit=unit)
    if row == none { return 0 }
    return row.amount
}

fn has_ingredient(r: Recipe, name: str) -> bool {
    for i in r.ingredients {
        if i.name == name { return true }
    }
    return false
}

fn meal_rank(meal: str) -> int {
    if meal == "lunch" { return 0 }
    return 1
}

fn plan_out(p: Plan) -> PlanOut {
    let r = Recipe.get(p.recipe_id)!
    return PlanOut(p.date, p.meal, p.recipe_id, r.title, p.servings)
}

fn check_range(from: str, to: str) {
    if from > to {
        fail(400, "from is after to")
    }
    if (unix_time(to) - unix_time(from)) // 86400 > 30 {
        fail(400, "at most 31 days can be asked for")
    }
}

# Everything still to buy for the meals in the range, sorted by name and unit.
fn needs(from: str, to: str) -> [Item] {
    let totals: {(str, str): int} = {}
    for p in Plan {
        if p.date >= from and p.date <= to {
            let r = Recipe.get(p.recipe_id)!
            for it in scaled(r, p.servings) {
                let key = (it.name, it.unit)
                totals[key] = totals.get(key, 0) + it.amount
            }
        }
    }
    let out: [Item] = []
    for key, total in totals.items() {
        let name, unit = key
        let lack = total - have_amount(name, unit)
        if lack > 0 {
            out.append(Item(name, unit, lack))
        }
    }
    out.sort(key=i => (i.name, i.unit))
    return out
}

fn source_html(url: str?) -> Html {
    if url == none { return html"" }
    let u = url!
    return html"<p><a href='{u}'>source</a></p>"
}

route GET "/health" () -> {str: str} {
    return {"status": "ok"}
}

route POST "/recipes" (body: RecipeIn) -> 201 RecipeOut {
    let ings = clean_ings(body.ingredients)
    let src = clean_source(body.source)
    let r = Recipe.add(title=body.title, servings=body.servings, minutes=body.minutes, ingredients=ings, steps=body.steps, source=src)
    return view(r, r.servings)
}

route PUT "/recipes/{id}" (id: int, body: RecipeIn) -> RecipeOut {
    let r = Recipe.get(id) ?? fail(404, "no such recipe")
    let ings = clean_ings(body.ingredients)
    let src = clean_source(body.source)
    r.title = body.title
    r.servings = body.servings
    r.minutes = body.minutes
    r.ingredients = ings
    r.steps = body.steps
    r.source = src
    return view(r, r.servings)
}

route GET "/recipes" (q: str = "", ingredient: str? = none, sort: str("title" | "minutes" | "cooked") = "title") -> [RecipeOut] {
    let found = [r for r in Recipe if q.lower() in r.title.lower()]
    if ingredient != none {
        let want = ingredient!.lower()
        found = [r for r in found if has_ingredient(r, want)]
    }
    if sort == "minutes" {
        found.sort(key=r => (r.minutes, r.title))
    } elif sort == "cooked" {
        found.sort(key=r => (-r.cooked, r.title))
    } else {
        found.sort(key=r => r.title)
    }
    return [view(r, r.servings) for r in found]
}

route GET "/recipes/{id}" (id: int, servings: str? = none) -> RecipeOut {
    let r = Recipe.get(id) ?? fail(404, "no such recipe")
    if servings == none {
        return view(r, r.servings)
    }
    return view(r, wanted(servings!))
}

route DELETE "/recipes/{id}" (id: int) {
    let r = Recipe.get(id) ?? fail(404, "no such recipe")
    for p in Plan.all(recipe_id=id) {
        p.delete()
    }
    r.delete()
}

route GET "/pantry" () -> [Item] {
    let found = [p for p in Pantry if p.amount > 0]
    found.sort(key=p => (p.name, p.unit))
    return [Item(p.name, p.unit, p.amount) for p in found]
}

route POST "/pantry" (body: Ingredient) -> Item {
    let name = body.name.lower()
    let row = Pantry.find(name=name, unit=body.unit)
    if row == none {
        Pantry.add(name=name, unit=body.unit, amount=body.amount)
        return Item(name, body.unit, body.amount)
    }
    let total = row.amount + body.amount
    if total > 1000000 {
        fail(409, "there is too much of this in the pantry")
    }
    row.amount = total
    return Item(name, body.unit, total)
}

route POST "/recipes/{id}/cook" (id: int, body: CookIn) -> Response {
    let r = Recipe.get(id) ?? fail(404, "no such recipe")
    let need = scaled(r, body.servings)
    let missing: [Item] = []
    for n in need {
        let have = have_amount(n.name, n.unit)
        if have < n.amount {
            missing.append(Item(n.name, n.unit, n.amount - have))
        }
    }
    if len(missing) > 0 {
        return Response(to_json(Shortage("not enough in the pantry", missing)), status=409, type="application/json")
    }
    for n in need {
        let row = Pantry.find(name=n.name, unit=n.unit)!
        row.amount -= n.amount
        if row.amount == 0 {
            row.delete()
        }
    }
    r.cooked += 1
    return Response(to_json(view(r, body.servings)), type="application/json")
}

route PUT "/plan/{date}/{meal}" (date: str(date), meal: str("lunch" | "dinner"), body: PlanIn) -> PlanOut {
    let r = Recipe.get(body.recipe_id) ?? fail(404, "no such recipe")
    for old in Plan.all(date=date, meal=meal) {
        old.delete()
    }
    Plan.add(date=date, meal=meal, recipe_id=body.recipe_id, servings=body.servings)
    return PlanOut(date, meal, body.recipe_id, r.title, body.servings)
}

route GET "/plan" (from: str(date), to: str(date)) -> [PlanOut] {
    check_range(from, to)
    let found = [p for p in Plan if p.date >= from and p.date <= to]
    found.sort(key=p => (p.date, meal_rank(p.meal)))
    return [plan_out(p) for p in found]
}

route GET "/shopping" (from: str(date), to: str(date)) -> [Item] {
    check_range(from, to)
    return needs(from, to)
}

route GET "/" (q: str = "") -> Html {
    let found = [r for r in Recipe if q.lower() in r.title.lower()]
    found.sort(key=r => r.title)
    let rows = [html"<li><a href='/recipes/{r.id}/page'>{r.title}</a></li>" for r in found]
    return html"<!doctype html><title>Recipes</title><h1>Recipes</h1><form action='/' method='get'><input name='q' value='{q}'><button>Search</button></form><ul>{rows}</ul>"
}

route GET "/recipes/{id}/page" (id: int) -> Html {
    let r = Recipe.get(id) ?? fail(404, "no such recipe")
    let ings = [html"<li>{i.amount} {i.unit} {i.name}</li>" for i in r.ingredients]
    let steps = [html"<li>{s}</li>" for s in r.steps]
    let link = source_html(r.source)
    return html"<!doctype html><title>{r.title}</title><h1>{r.title}</h1><p>Servings: {r.servings}</p><p>Minutes: {r.minutes}</p><h2>Ingredients</h2><ul>{ings}</ul><h2>Steps</h2><ol>{steps}</ol>{link}"
}

fn main() {
    serve(port=int(args()[0]), data=args()[1])
}
```