```python
import re
import sys
from datetime import date as Date
from html import escape
from typing import Annotated, Literal

import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Path, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import StringConstraints, field_validator
from sqlalchemy import JSON, event
from sqlmodel import Field, Session, SQLModel, create_engine, select
from starlette.exceptions import HTTPException as StarletteHTTPException

PORT, DATADIR = int(sys.argv[1]), sys.argv[2]

# --- models: input classes hold the limits, table classes hold the columns

class Input(SQLModel):
    model_config = {"strict": True}                     # no "1" for 1, no true for 1

class Item(Input):                                      # ingredient or pantry entry
    name: Annotated[str, StringConstraints(min_length=1, max_length=60)]
    unit: Literal["g", "ml", "piece"]
    amount: int = Field(ge=1, le=100000)

    @field_validator("name")
    @classmethod
    def lowercase(cls, v: str) -> str:
        return v.lower()

Step = Annotated[str, StringConstraints(min_length=1, max_length=1000)]
Link = Annotated[str, StringConstraints(pattern=r"^https?://\S+$", max_length=500)]

class RecipeInput(Input):
    title: str = Field(min_length=1, max_length=100)
    servings: int = Field(ge=1, le=50)
    minutes: int = Field(ge=1, le=1440)
    ingredients: list[Item] = Field(min_length=1, max_length=50)
    steps: list[Step] = Field(min_length=1, max_length=50)
    source: Link | None = None

class CookInput(Input):
    servings: int = Field(ge=1, le=50)

class PlanInput(Input):
    recipe_id: int = Field(ge=1, lt=2**63)
    servings: int = Field(ge=1, le=50)

class Recipe(SQLModel, table=True):
    id: int | None = Field(None, primary_key=True)
    title: str
    servings: int
    minutes: int
    ingredients: list = Field(sa_type=JSON)             # list of {name, unit, amount}
    steps: list = Field(sa_type=JSON)
    source: str | None = None
    cooked: int = 0

class Pantry(SQLModel, table=True):
    name: str = Field(primary_key=True)
    unit: str = Field(primary_key=True)
    amount: int

class Plan(SQLModel, table=True):
    date: str = Field(primary_key=True)
    meal: str = Field(primary_key=True)
    recipe_id: int = Field(foreign_key="recipe.id", ondelete="CASCADE")
    servings: int

# --- helpers

engine = create_engine(f"sqlite:///{DATADIR}/data.db", connect_args={"timeout": 20})

@event.listens_for(engine, "connect")
def connect(conn, _):
    conn.isolation_level = None                         # we send BEGIN ourselves
    for pragma in ["journal_mode=WAL", "synchronous=NORMAL", "foreign_keys=ON"]: conn.execute("PRAGMA " + pragma)

@event.listens_for(engine, "begin")
def begin(conn): conn.exec_driver_sql("BEGIN IMMEDIATE" if conn.get_execution_options().get("write") else "BEGIN")

def session(request: Request):
    """One transaction per request, committed before the answer is sent. Writers queue at their first query."""
    with Session(engine.execution_options(write=request.method != "GET")) as db:
        yield db
        db.commit()

DB = Annotated[Session, Depends(session, scope="function")]
Id = Annotated[int, Path(lt=2**63)]

def find(db: Session, model, id):
    if not (row := db.get(model, id)): raise HTTPException(404, f"unknown {model.__name__.lower()}")
    return row

def body_limit(app, limit=1 << 20):
    async def wrapped(scope, receive, send):
        size = 0
        async def counted():
            nonlocal size
            message = await receive()
            size += len(message.get("body", b""))
            if size > limit: raise HTTPException(413, "body over 1 MB")
            return message
        await app(scope, counted, send)
    return wrapped

app = FastAPI(openapi_url=None, redirect_slashes=False)
app.add_middleware(body_limit)

HTML_HEADERS = {"Content-Security-Policy": "default-src 'none'"}

@app.exception_handler(StarletteHTTPException)
def http_error(request, e): return JSONResponse({"error": e.detail}, e.status_code)

@app.exception_handler(RequestValidationError)
def invalid(request, e):
    first = e.errors()[0]
    loc = first["loc"]
    if loc and loc[0] == "path": return JSONResponse({"error": "not found"}, 404)
    return JSONResponse({"error": f"{loc[-1] if loc else 'body'}: {first['msg']}"}, 400)

@app.exception_handler(Exception)
def crash(request, e): return JSONResponse({"error": "internal error"}, 500)

# --- recipe helpers

def scale(ingredients: list[dict], base: int, wanted: int) -> list[dict]:
    """Amounts for `wanted` servings, rounded up."""
    return [{"name": i["name"], "unit": i["unit"], "amount": -(-i["amount"] * wanted // base)}
            for i in ingredients]

def recipe_out(r: Recipe, wanted: int | None = None) -> dict:
    wanted = r.servings if wanted is None else wanted
    return {"id": r.id, "title": r.title, "servings": wanted, "minutes": r.minutes,
            "ingredients": scale(r.ingredients, r.servings, wanted), "steps": r.steps,
            "source": r.source, "cooked": r.cooked}

def check_unique(items: list[Item]):
    seen = set()
    for i in items:
        if (i.name, i.unit) in seen: raise HTTPException(400, f"ingredient given twice: {i.name} ({i.unit})")
        seen.add((i.name, i.unit))

def matching(db: Session, q: str = "", ingredient: str | None = None, sort: str = "title") -> list[Recipe]:
    rows = db.exec(select(Recipe)).all()
    if q: rows = [r for r in rows if q.lower() in r.title.lower()]
    if ingredient is not None:
        name = ingredient.lower()
        rows = [r for r in rows if any(i["name"] == name for i in r.ingredients)]
    keys = {
        "title": lambda r: (r.title, r.id),
        "minutes": lambda r: (r.minutes, r.title, r.id),
        "cooked": lambda r: (-r.cooked, r.title, r.id),
    }
    return sorted(rows, key=keys[sort])

# --- plan helpers

MEALS = ("lunch", "dinner")

def parse_day(text: str) -> str:
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", text):
        raise HTTPException(400, "date must look like 2031-05-20")
    try: return Date.fromisoformat(text).isoformat()
    except ValueError: raise HTTPException(400, "no such date")

def span(start: str, end: str) -> tuple[str, str]:
    a, b = parse_day(start), parse_day(end)
    if a > b: raise HTTPException(400, "from is after to")
    if (Date.fromisoformat(b) - Date.fromisoformat(a)).days >= 31:
        raise HTTPException(400, "at most 31 days")
    return a, b

def planned(db: Session, a: str, b: str):
    rows = db.exec(select(Plan, Recipe).where(Plan.recipe_id == Recipe.id,
                                              Plan.date >= a, Plan.date <= b)).all()
    return sorted(rows, key=lambda pr: (pr[0].date, pr[0].meal != "lunch"))

# --- endpoints

@app.get("/health")
def health(): return {"ok": True}

@app.post("/recipes", status_code=201)
def create_recipe(d: RecipeInput, db: DB):
    check_unique(d.ingredients)
    recipe = Recipe(**d.model_dump())
    db.add(recipe)
    db.flush()                                          # sets recipe.id
    return recipe_out(recipe)

@app.put("/recipes/{id}")
def replace_recipe(id: Id, d: RecipeInput, db: DB):
    check_unique(d.ingredients)
    recipe = find(db, Recipe, id)
    for key, value in d.model_dump().items(): setattr(recipe, key, value)
    return recipe_out(recipe)

@app.get("/recipes")
def list_recipes(db: DB, q: str = "", ingredient: str | None = None,
                 sort: Literal["title", "minutes", "cooked"] = "title"):
    return [recipe_out(r) for r in matching(db, q, ingredient, sort)]

@app.get("/recipes/{id}")
def get_recipe(id: Id, db: DB, servings: Annotated[int | None, Query(ge=1, le=50)] = None):
    return recipe_out(find(db, Recipe, id), servings)

@app.delete("/recipes/{id}", status_code=204)
def delete_recipe(id: Id, db: DB):
    recipe = find(db, Recipe, id)
    for meal in db.exec(select(Plan).where(Plan.recipe_id == id)).all(): db.delete(meal)
    db.delete(recipe)

@app.post("/pantry")
def add_pantry(d: Item, db: DB):
    row = db.get(Pantry, (d.name, d.unit))
    total = d.amount + (row.amount if row else 0)
    if total > 1000000: raise HTTPException(409, "more than 1000000 of that in the pantry")
    if row: row.amount = total
    else: db.add(Pantry(name=d.name, unit=d.unit, amount=total))
    return {"name": d.name, "unit": d.unit, "amount": total}

@app.get("/pantry")
def list_pantry(db: DB):
    rows = db.exec(select(Pantry).where(Pantry.amount > 0).order_by(Pantry.name, Pantry.unit)).all()
    return [{"name": p.name, "unit": p.unit, "amount": p.amount} for p in rows]

@app.post("/recipes/{id}/cook")
def cook(id: Id, d: CookInput, db: DB):
    recipe = find(db, Recipe, id)
    need = scale(recipe.ingredients, recipe.servings, d.servings)
    stock, missing = [], []
    for item in need:
        row = db.get(Pantry, (item["name"], item["unit"]))
        have = row.amount if row else 0
        if have < item["amount"]:
            missing.append({**item, "amount": item["amount"] - have})
        stock.append((row, item["amount"]))
    if missing:
        return JSONResponse({"error": "not enough in the pantry", "missing": missing}, 409)
    for row, amount in stock:
        row.amount -= amount
        if row.amount == 0: db.delete(row)
    recipe.cooked += 1
    return recipe_out(recipe, d.servings)

@app.put("/plan/{date}/{meal}")
def plan_meal(date: str, meal: str, d: PlanInput, db: DB):
    day = parse_day(date)
    if meal not in MEALS: raise HTTPException(400, "meal must be lunch or dinner")
    recipe = find(db, Recipe, d.recipe_id)
    row = db.get(Plan, (day, meal))
    if row:
        row.recipe_id = recipe.id
        row.servings = d.servings
    else:
        db.add(Plan(date=day, meal=meal, recipe_id=recipe.id, servings=d.servings))
    return {"date": day, "meal": meal, "recipe_id": recipe.id, "title": recipe.title, "servings": d.servings}

@app.get("/plan")
def list_plan(start: Annotated[str, Query(alias="from")], end: Annotated[str, Query(alias="to")], db: DB):
    a, b = span(start, end)
    return [{"date": p.date, "meal": p.meal, "recipe_id": p.recipe_id, "title": r.title, "servings": p.servings}
            for p, r in planned(db, a, b)]

@app.get("/shopping")
def shopping(start: Annotated[str, Query(alias="from")], end: Annotated[str, Query(alias="to")], db: DB):
    a, b = span(start, end)
    need: dict[tuple[str, str], int] = {}
    for p, r in planned(db, a, b):
        for item in scale(r.ingredients, r.servings, p.servings):
            key = (item["name"], item["unit"])
            need[key] = need.get(key, 0) + item["amount"]
    stock = {(p.name, p.unit): p.amount for p in db.exec(select(Pantry)).all()}
    out = []
    for name, unit in sorted(need):
        left = need[(name, unit)] - stock.get((name, unit), 0)
        if left > 0: out.append({"name": name, "unit": unit, "amount": left})
    return out

@app.get("/", response_class=HTMLResponse)
def index(db: DB, q: str = ""):
    rows = "".join(f'<li><a href="/recipes/{r.id}/page">{escape(r.title)}</a></li>'
                   for r in matching(db, q))
    return HTMLResponse(
        '<!doctype html><meta charset="utf-8"><title>Recipes</title><h1>Recipes</h1>'
        f'<form action="/" method="get"><input name="q" value="{escape(q)}"> <button>Search</button></form>'
        f"<ul>{rows}</ul>",
        headers=HTML_HEADERS)

@app.get("/recipes/{id}/page", response_class=HTMLResponse)
def recipe_page(id: Id, db: DB):
    r = find(db, Recipe, id)
    title = escape(r.title)
    ings = "".join(f"<li>{i['amount']} {escape(i['unit'])} {escape(i['name'])}</li>" for i in r.ingredients)
    steps = "".join(f"<li>{escape(s)}</li>" for s in r.steps)
    source = f'<p><a href="{escape(r.source)}">Source</a></p>' if r.source else ""
    return HTMLResponse(
        f'<!doctype html><meta charset="utf-8"><title>{title}</title><h1>{title}</h1>'
        f"<p>Servings: {r.servings}</p><p>Minutes: {r.minutes}</p>{source}"
        f"<h2>Ingredients</h2><ul>{ings}</ul><h2>Steps</h2><ol>{steps}</ol>",
        headers=HTML_HEADERS)

if __name__ == "__main__":
    SQLModel.metadata.create_all(engine)
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
```