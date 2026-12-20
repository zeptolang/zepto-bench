```python
import datetime
import os
import re
import sys
from html import escape
from typing import Annotated, Literal

import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Path, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import StringConstraints, field_validator
from sqlalchemy import JSON, delete, event
from sqlalchemy.exc import IntegrityError
from sqlmodel import Field, Session, SQLModel, create_engine, select
from starlette.exceptions import HTTPException as StarletteHTTPException

PORT, DATADIR = int(sys.argv[1]), sys.argv[2]
MEALS = ("lunch", "dinner")

# --- models: input classes validate, table classes store

class Input(SQLModel):
    model_config = {"strict": True}

class Item(Input):
    name: Annotated[str, StringConstraints(min_length=1, max_length=60)]
    unit: Literal["g", "ml", "piece"]
    amount: int = Field(ge=1, le=100000)

    @field_validator("name")
    @classmethod
    def lowercase(cls, v: str) -> str:
        return v.lower()

Link = Annotated[str, StringConstraints(pattern=r"^https?://", max_length=500)]

class RecipeInput(Input):
    title: str = Field(min_length=1, max_length=100)
    servings: int = Field(ge=1, le=50)
    minutes: int = Field(ge=1, le=1440)
    ingredients: list[Item] = Field(min_length=1, max_length=50)
    steps: list[Annotated[str, StringConstraints(min_length=1, max_length=1000)]] = Field(min_length=1, max_length=50)
    source: Link | None = None

    @field_validator("ingredients")
    @classmethod
    def no_twins(cls, items: list[Item]) -> list[Item]:
        pairs = [(i.name, i.unit) for i in items]
        if len(set(pairs)) < len(pairs):
            raise ValueError("the same ingredient is listed twice")
        return items

class PlanInput(Input):
    recipe_id: int
    servings: int = Field(ge=1, le=50)

class CookInput(Input):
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

os.makedirs(DATADIR, exist_ok=True)
engine = create_engine(f"sqlite:///{DATADIR}/data.db", connect_args={"timeout": 20})

@event.listens_for(engine, "connect")
def connect(conn, _):
    conn.isolation_level = None                         # we send BEGIN ourselves
    for pragma in ["journal_mode=WAL", "synchronous=NORMAL", "foreign_keys=ON"]:
        conn.execute("PRAGMA " + pragma)

@event.listens_for(engine, "begin")
def begin(conn):
    conn.exec_driver_sql("BEGIN IMMEDIATE" if conn.get_execution_options().get("write") else "BEGIN")

def session(request: Request):
    """One transaction per request, committed before the answer is sent."""
    with Session(engine.execution_options(write=request.method != "GET")) as db:
        yield db
        db.commit()

DB = Annotated[Session, Depends(session, scope="function")]
Id = Annotated[int, Path(ge=0, lt=2**63)]
CSP = {"Content-Security-Policy": "default-src 'none'; form-action 'self'"}

def find(db: Session, model, id):
    if not (row := db.get(model, id)): raise HTTPException(404, f"unknown {model.__name__.lower()}")
    return row

def scale(ingredients: list[dict], wanted: int, base: int) -> list[dict]:
    return [{"name": i["name"], "unit": i["unit"],
             "amount": (i["amount"] * wanted + base - 1) // base} for i in ingredients]

def recipe_out(r: Recipe, servings: int | None = None) -> dict:
    wanted = r.servings if servings is None else servings
    return {"id": r.id, "title": r.title, "servings": wanted, "minutes": r.minutes,
            "ingredients": scale(r.ingredients, wanted, r.servings), "steps": r.steps,
            "source": r.source, "cooked": r.cooked}

def filter_recipes(db: Session, q: str = "", ingredient: str | None = None, sort: str = "title") -> list[Recipe]:
    recipes = db.exec(select(Recipe)).all()
    if q:
        needle = q.casefold()
        recipes = [r for r in recipes if needle in r.title.casefold()]
    if ingredient is not None:
        name = ingredient.lower()
        recipes = [r for r in recipes if any(i["name"] == name for i in r.ingredients)]
    keys = {
        "title": lambda r: (r.title, r.id),
        "minutes": lambda r: (r.minutes, r.title, r.id),
        "cooked": lambda r: (-r.cooked, r.title, r.id),
    }
    return sorted(recipes, key=keys[sort])

def stock_for(db: Session, names: set[str]) -> dict[tuple[str, str], PantryItem]:
    if not names: return {}
    rows = db.exec(select(PantryItem).where(PantryItem.name.in_(sorted(names)))).all()
    return {(p.name, p.unit): p for p in rows}

def parse_day(text: str) -> str:
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", text):
        raise HTTPException(400, "date must look like 2031-05-20")
    try:
        datetime.date.fromisoformat(text)
    except ValueError:
        raise HTTPException(400, "no such date")
    return text

def day_range(start: str | None, end: str | None) -> tuple[str, str]:
    if start is None or end is None: raise HTTPException(400, "from and to are required")
    a, b = parse_day(start), parse_day(end)
    if a > b: raise HTTPException(400, "from is after to")
    days = (datetime.date.fromisoformat(b) - datetime.date.fromisoformat(a)).days
    if days > 30: raise HTTPException(400, "at most 31 days")
    return a, b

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

# --- endpoints

@app.get("/health")
def health(): return {"ok": True}

# recipes

@app.post("/recipes", status_code=201)
def create_recipe(d: RecipeInput, db: DB):
    r = Recipe(**d.model_dump(), cooked=0)
    db.add(r)
    db.flush()
    return recipe_out(r)

@app.put("/recipes/{id}")
def replace_recipe(id: Id, d: RecipeInput, db: DB):
    r = find(db, Recipe, id)
    for k, v in d.model_dump().items():
        setattr(r, k, v)
    return recipe_out(r)

@app.get("/recipes")
def list_recipes(db: DB, q: str = "", ingredient: str | None = None,
                 sort: Literal["title", "minutes", "cooked"] = "title"):
    return [recipe_out(r) for r in filter_recipes(db, q, ingredient, sort)]

@app.get("/recipes/{id}")
def get_recipe(id: Id, db: DB, servings: Annotated[int | None, Query(ge=1, le=50)] = None):
    return recipe_out(find(db, Recipe, id), servings)

@app.delete("/recipes/{id}", status_code=204)
def delete_recipe(id: Id, db: DB):
    r = find(db, Recipe, id)
    db.execute(delete(Meal).where(Meal.recipe_id == id))
    db.delete(r)

@app.post("/recipes/{id}/cook")
def cook(id: Id, d: CookInput, db: DB):
    r = find(db, Recipe, id)
    needed = scale(r.ingredients, d.servings, r.servings)
    stock = stock_for(db, {n["name"] for n in needed})
    lacking = []
    for n in needed:
        key = (n["name"], n["unit"])
        left = n["amount"] - (stock[key].amount if key in stock else 0)
        if left > 0:
            lacking.append({"name": n["name"], "unit": n["unit"], "amount": left})
    if lacking:
        return JSONResponse({"error": "not enough in the pantry", "missing": lacking}, 409)
    for n in needed:
        item = stock[(n["name"], n["unit"])]
        item.amount -= n["amount"]
        if item.amount == 0:
            db.delete(item)
    r.cooked += 1
    return recipe_out(r, d.servings)

# pantry

@app.post("/pantry")
def add_pantry(d: Item, db: DB):
    item = db.get(PantryItem, (d.name, d.unit))
    total = d.amount + (item.amount if item else 0)
    if total > 1_000_000: raise HTTPException(409, "more than 1000000 of this in the pantry")
    if item:
        item.amount = total
    else:
        db.add(PantryItem(name=d.name, unit=d.unit, amount=total))
    return {"name": d.name, "unit": d.unit, "amount": total}

@app.get("/pantry")
def list_pantry(db: DB):
    rows = db.exec(select(PantryItem).where(PantryItem.amount > 0)
                   .order_by(PantryItem.name, PantryItem.unit)).all()
    return [{"name": p.name, "unit": p.unit, "amount": p.amount} for p in rows]

# plan

@app.put("/plan/{day}/{meal}")
def plan_meal(day: str, meal: str, d: PlanInput, db: DB):
    day = parse_day(day)
    if meal not in MEALS: raise HTTPException(400, "meal must be lunch or dinner")
    if not (0 < d.recipe_id < 2**63) or not (recipe := db.get(Recipe, d.recipe_id)):
        raise HTTPException(404, "unknown recipe")
    row = db.get(Meal, (day, meal))
    if row:
        row.recipe_id = recipe.id
        row.servings = d.servings
    else:
        db.add(Meal(day=day, meal=meal, recipe_id=recipe.id, servings=d.servings))
    return {"date": day, "meal": meal, "recipe_id": recipe.id,
            "title": recipe.title, "servings": d.servings}

@app.get("/plan")
def list_plan(db: DB, start: Annotated[str | None, Query(alias="from")] = None, to: str | None = None):
    a, b = day_range(start, to)
    rows = db.exec(select(Meal, Recipe.title).join(Recipe, Recipe.id == Meal.recipe_id)
                   .where(Meal.day >= a, Meal.day <= b)).all()
    rows = sorted(rows, key=lambda row: (row[0].day, MEALS.index(row[0].meal)))
    return [{"date": m.day, "meal": m.meal, "recipe_id": m.recipe_id,
             "title": title, "servings": m.servings} for m, title in rows]

@app.get("/shopping")
def shopping(db: DB, start: Annotated[str | None, Query(alias="from")] = None, to: str | None = None):
    a, b = day_range(start, to)
    rows = db.exec(select(Meal.servings, Recipe).join(Recipe, Recipe.id == Meal.recipe_id)
                   .where(Meal.day >= a, Meal.day <= b)).all()
    need: dict[tuple[str, str], int] = {}
    for servings, r in rows:
        for n in scale(r.ingredients, servings, r.servings):
            key = (n["name"], n["unit"])
            need[key] = need.get(key, 0) + n["amount"]
    stock = stock_for(db, {name for name, _ in need})
    out = []
    for key in sorted(need):
        left = need[key] - (stock[key].amount if key in stock else 0)
        if left > 0:
            out.append({"name": key[0], "unit": key[1], "amount": left})
    return out

# html

@app.get("/", response_class=HTMLResponse)
def index(db: DB, q: str = ""):
    items = "".join(f'<li><a href="/recipes/{r.id}/page">{escape(r.title)}</a></li>'
                    for r in filter_recipes(db, q=q))
    return HTMLResponse(
        '<!doctype html><meta charset="utf-8"><title>Recipes</title>'
        f'<form action="/"><input name="q" value="{escape(q)}"><button>Search</button></form>'
        f"<ul>{items}</ul>",
        headers=CSP)

@app.get("/recipes/{id}/page", response_class=HTMLResponse)
def recipe_page(id: Id, db: DB):
    r = find(db, Recipe, id)
    title = escape(r.title)
    ings = "".join(f"<li>{i['amount']} {escape(i['unit'])} {escape(i['name'])}</li>"
                   for i in r.ingredients)
    steps = "".join(f"<li>{escape(s)}</li>" for s in r.steps)
    source = f'<p>Source: <a href="{escape(r.source)}">{escape(r.source)}</a></p>' if r.source else ""
    return HTMLResponse(
        '<!doctype html><meta charset="utf-8">'
        f"<title>{title}</title><h1>{title}</h1>"
        f"<p>Servings: {r.servings}, minutes: {r.minutes}</p>{source}"
        f"<h2>Ingredients</h2><ul>{ings}</ul><h2>Steps</h2><ol>{steps}</ol>",
        headers=CSP)

if __name__ == "__main__":
    SQLModel.metadata.create_all(engine)
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
```