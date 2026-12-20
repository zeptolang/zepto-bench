```python
import re
import sys
from datetime import date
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

Name = Annotated[str, StringConstraints(min_length=1, max_length=60)]
Unit = Literal["g", "ml", "piece"]
MEALS = ("lunch", "dinner")

class ItemInput(Input):
    name: Name
    unit: Unit
    amount: int = Field(ge=1, le=100000)

    @field_validator("name")
    @classmethod
    def lowercase(cls, v: str) -> str:
        return v.lower()

class RecipeInput(Input):
    title: str = Field(min_length=1, max_length=100)
    servings: int = Field(ge=1, le=50)
    minutes: int = Field(ge=1, le=1440)
    ingredients: list[ItemInput] = Field(min_length=1, max_length=50)
    steps: list[Annotated[str, StringConstraints(min_length=1, max_length=1000)]] = Field(min_length=1, max_length=50)
    source: Annotated[str, StringConstraints(pattern=r"^https?://\S+$", max_length=500)] | None = None

    @field_validator("ingredients")
    @classmethod
    def no_duplicates(cls, items: list[ItemInput]) -> list[ItemInput]:
        keys = [(i.name, i.unit) for i in items]
        if len(set(keys)) < len(keys):
            raise ValueError("an ingredient with this name and unit is listed twice")
        return items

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
    ingredients: list[dict] = Field(sa_type=JSON)
    steps: list[str] = Field(sa_type=JSON)
    source: str | None = None
    cooked: int = 0

class PantryItem(SQLModel, table=True):
    name: str = Field(primary_key=True)
    unit: str = Field(primary_key=True)
    amount: int

class Meal(SQLModel, table=True):
    day: str = Field(primary_key=True)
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
CSP = {"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'"}

def find(db: Session, model, id):
    if not (row := db.get(model, id)): raise HTTPException(404, f"unknown {model.__name__.lower()}")
    return row

def esc(value) -> str:
    return escape(str(value), quote=True)

def scale(recipe: Recipe, servings: int) -> list[dict]:
    """Amounts for another number of servings, rounded up to whole numbers."""
    return [{"name": i["name"], "unit": i["unit"],
             "amount": -(-i["amount"] * servings // recipe.servings)} for i in recipe.ingredients]

def recipe_out(recipe: Recipe, servings: int | None = None) -> dict:
    wanted = recipe.servings if servings is None else servings
    return {"id": recipe.id, "title": recipe.title, "servings": wanted, "minutes": recipe.minutes,
            "ingredients": scale(recipe, wanted), "steps": recipe.steps,
            "source": recipe.source, "cooked": recipe.cooked}

def find_recipes(db: Session, q: str, ingredient: str | None, sort: str) -> list[Recipe]:
    order = {"title": (Recipe.title, Recipe.id),
             "minutes": (Recipe.minutes, Recipe.title, Recipe.id),
             "cooked": (Recipe.cooked.desc(), Recipe.title, Recipe.id)}[sort]
    query = select(Recipe).where(Recipe.title.regexp_match("(?i)" + re.escape(q))).order_by(*order)
    recipes = db.exec(query).all()
    if ingredient:
        name = ingredient.lower()
        recipes = [r for r in recipes if any(i["name"] == name for i in r.ingredients)]
    return recipes

def check_day(text: str) -> date:
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", text):
        raise HTTPException(400, "date must look like 2031-05-20")
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise HTTPException(400, "no such date")

def span(start: str, end: str) -> tuple[str, str]:
    a, b = check_day(start), check_day(end)
    if a > b: raise HTTPException(400, "from is after to")
    if (b - a).days >= 31: raise HTTPException(400, "at most 31 days")
    return start, end

def planned(db: Session, start: str, end: str):
    return db.exec(select(Meal, Recipe).join(Recipe, Meal.recipe_id == Recipe.id)
                   .where(Meal.day >= start, Meal.day <= end)).all()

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

@app.exception_handler(StarletteHTTPException)
def http_error(request, e): return JSONResponse({"error": e.detail}, e.status_code)

@app.exception_handler(RequestValidationError)
def invalid(request, e):
    first = e.errors()[0]
    if first["loc"][0] == "path": return JSONResponse({"error": "not found"}, 404)
    return JSONResponse({"error": f"{first['loc'][-1]}: {first['msg']}"}, 400)

@app.exception_handler(Exception)
def crash(request, e): return JSONResponse({"error": "internal error"}, 500)

# --- recipes

@app.get("/health")
def health(): return {"ok": True}

@app.post("/recipes", status_code=201)
def create_recipe(d: RecipeInput, db: DB):
    recipe = Recipe(**d.model_dump(), cooked=0)
    db.add(recipe)
    db.flush()                                          # sets recipe.id
    return recipe_out(recipe)

@app.put("/recipes/{id}")
def replace_recipe(id: Id, d: RecipeInput, db: DB):
    recipe = find(db, Recipe, id)
    for key, value in d.model_dump().items(): setattr(recipe, key, value)   # cooked stays
    return recipe_out(recipe)

@app.get("/recipes")
def list_recipes(db: DB, q: str = "", ingredient: str | None = None,
                 sort: Literal["title", "minutes", "cooked"] = "title"):
    return [recipe_out(r) for r in find_recipes(db, q, ingredient, sort)]

@app.get("/recipes/{id}")
def get_recipe(id: Id, db: DB, servings: Annotated[int | None, Query(ge=1, le=50)] = None):
    return recipe_out(find(db, Recipe, id), servings)

@app.delete("/recipes/{id}", status_code=204)
def delete_recipe(id: Id, db: DB):
    recipe = find(db, Recipe, id)
    for meal in db.exec(select(Meal).where(Meal.recipe_id == id)).all(): db.delete(meal)
    db.delete(recipe)

@app.post("/recipes/{id}/cook")
def cook(id: Id, d: CookInput, db: DB):
    recipe = find(db, Recipe, id)
    needed = scale(recipe, d.servings)
    missing = []
    for ing in needed:
        item = db.get(PantryItem, (ing["name"], ing["unit"]))
        have = item.amount if item else 0
        if have < ing["amount"]:
            missing.append({"name": ing["name"], "unit": ing["unit"], "amount": ing["amount"] - have})
    if missing:
        return JSONResponse({"error": "not enough in the pantry", "missing": missing}, 409)
    for ing in needed:
        item = db.get(PantryItem, (ing["name"], ing["unit"]))
        item.amount -= ing["amount"]
        if item.amount == 0: db.delete(item)
    recipe.cooked += 1
    return recipe_out(recipe, d.servings)

# --- pantry

@app.post("/pantry")
def add_pantry(d: ItemInput, db: DB):
    item = db.get(PantryItem, (d.name, d.unit))
    total = (item.amount if item else 0) + d.amount
    if total > 1_000_000: raise HTTPException(409, "more than 1000000 of one thing is not possible")
    if item: item.amount = total
    else: db.add(PantryItem(name=d.name, unit=d.unit, amount=total))
    return {"name": d.name, "unit": d.unit, "amount": total}

@app.get("/pantry")
def list_pantry(db: DB):
    items = db.exec(select(PantryItem).where(PantryItem.amount > 0)
                    .order_by(PantryItem.name, PantryItem.unit)).all()
    return [{"name": p.name, "unit": p.unit, "amount": p.amount} for p in items]

# --- plan and shopping

@app.put("/plan/{day}/{meal}")
def plan_meal(day: str, meal: str, d: PlanInput, db: DB):
    check_day(day)
    if meal not in MEALS: raise HTTPException(400, "meal must be lunch or dinner")
    recipe = find(db, Recipe, d.recipe_id)
    row = db.get(Meal, (day, meal))
    if row:
        row.recipe_id = d.recipe_id
        row.servings = d.servings
    else:
        db.add(Meal(day=day, meal=meal, recipe_id=d.recipe_id, servings=d.servings))
    return {"date": day, "meal": meal, "recipe_id": d.recipe_id,
            "title": recipe.title, "servings": d.servings}

@app.get("/plan")
def get_plan(db: DB, from_: Annotated[str, Query(alias="from")], to: str):
    start, end = span(from_, to)
    rows = planned(db, start, end)
    rows.sort(key=lambda row: (row[0].day, MEALS.index(row[0].meal)))
    return [{"date": m.day, "meal": m.meal, "recipe_id": m.recipe_id,
             "title": r.title, "servings": m.servings} for m, r in rows]

@app.get("/shopping")
def shopping(db: DB, from_: Annotated[str, Query(alias="from")], to: str):
    start, end = span(from_, to)
    need: dict[tuple[str, str], int] = {}
    for m, r in planned(db, start, end):
        for ing in scale(r, m.servings):
            key = (ing["name"], ing["unit"])
            need[key] = need.get(key, 0) + ing["amount"]
    pantry = {(p.name, p.unit): p.amount for p in db.exec(select(PantryItem)).all()}
    out = []
    for (name, unit), amount in need.items():
        left = amount - pantry.get((name, unit), 0)
        if left > 0: out.append({"name": name, "unit": unit, "amount": left})
    out.sort(key=lambda x: (x["name"], x["unit"]))
    return out

# --- HTML pages

@app.get("/", response_class=HTMLResponse)
def index(db: DB, q: str = ""):
    items = "".join(f'<li><a href="/recipes/{r.id}/page">{esc(r.title)}</a></li>'
                    for r in find_recipes(db, q, None, "title"))
    html = ('<!doctype html><meta charset="utf-8"><title>Recipes</title><h1>Recipes</h1>'
            f'<form action="/" method="get"><input type="search" name="q" value="{esc(q)}">'
            '<button>Search</button></form>'
            f'<ul>{items}</ul>')
    return HTMLResponse(html, headers=CSP)

@app.get("/recipes/{id}/page", response_class=HTMLResponse)
def recipe_page(id: Id, db: DB):
    r = find(db, Recipe, id)
    title = esc(r.title)
    ings = "".join(f"<li>{int(i['amount'])} {esc(i['unit'])} {esc(i['name'])}</li>" for i in r.ingredients)
    steps = "".join(f"<li>{esc(s)}</li>" for s in r.steps)
    source = f'<p><a href="{esc(r.source)}">Source</a></p>' if r.source else ""
    html = ('<!doctype html><meta charset="utf-8">'
            f'<title>{title}</title><h1>{title}</h1>'
            f'<p>Servings: {r.servings}</p><p>Minutes: {r.minutes}</p>'
            f'<h2>Ingredients</h2><ul>{ings}</ul>'
            f'<h2>Steps</h2><ol>{steps}</ol>{source}')
    return HTMLResponse(html, headers=CSP)

if __name__ == "__main__":
    SQLModel.metadata.create_all(engine)
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
```