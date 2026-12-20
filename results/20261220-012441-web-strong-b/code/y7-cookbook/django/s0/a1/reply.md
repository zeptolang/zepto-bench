```python
import json, re, sys, traceback
from contextlib import nullcontext
from datetime import date
import django
from django.apps import apps
from django.conf import settings

PORT, DATADIR = int(sys.argv[1]), sys.argv[2]
settings.configure(
    ALLOWED_HOSTS=["*"], ROOT_URLCONF=__name__, INSTALLED_APPS=[__name__], USE_TZ=True,
    DATA_UPLOAD_MAX_MEMORY_SIZE=1 << 20,
    DATABASES={"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": f"{DATADIR}/data.db", "OPTIONS": {
        "transaction_mode": "IMMEDIATE", "timeout": 20,
        "init_command": "PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL"}}})
django.setup()

from django.core.exceptions import ObjectDoesNotExist, RequestDataTooBig
from django.core.servers.basehttp import WSGIServer, run
from django.core.wsgi import get_wsgi_application
from django.db import connection, models, transaction
from django.http import HttpResponse, JsonResponse
from django.template import Context, Engine
from django.urls import path

# --- models

class Recipe(models.Model):
    title = models.CharField(max_length=100)
    servings = models.IntegerField()
    minutes = models.IntegerField()
    steps = models.JSONField()
    source = models.CharField(max_length=500, null=True)
    cooked = models.IntegerField(default=0)

class Ingredient(models.Model):
    recipe = models.ForeignKey(Recipe, models.CASCADE, related_name="ingredients")
    name = models.CharField(max_length=60)
    unit = models.CharField(max_length=10)
    amount = models.IntegerField()
    position = models.IntegerField()
    class Meta:
        ordering = ["position"]
        constraints = [models.UniqueConstraint(fields=["recipe", "name", "unit"], name="one_ingredient")]

class Pantry(models.Model):
    name = models.CharField(max_length=60)
    unit = models.CharField(max_length=10)
    amount = models.IntegerField()
    class Meta:
        constraints = [models.UniqueConstraint(fields=["name", "unit"], name="one_pantry_item")]

class Meal(models.Model):
    date = models.DateField()
    meal = models.CharField(max_length=10)
    recipe = models.ForeignKey(Recipe, models.CASCADE)
    servings = models.IntegerField()
    class Meta:
        constraints = [models.UniqueConstraint(fields=["date", "meal"], name="one_meal_per_slot")]

# --- helpers

class Error(Exception):
    def __init__(self, status, message): self.status, self.message = status, message

def error(status, message): return JsonResponse({"error": message}, status=status)
def handler404(request, exception): return error(404, "not found")

ROUTES, urlpatterns = {}, []

def route(method, url, user=True, atomic=True):
    """The view returns (status, data) or an HttpResponse. It runs in one transaction, unless it only reads."""
    def add(view):
        if url not in ROUTES: urlpatterns.append(path(url, lambda request, **kw: dispatch(ROUTES[url], request, kw)))
        ROUTES.setdefault(url, {})[method] = view, user, atomic and method != "GET"
        return view
    return add

def dispatch(methods, request, kw):
    try:
        if request.method not in methods: raise Error(405, "method not allowed")
        view, user, atomic = methods[request.method]
        request.body                                   # read it before the transaction takes the write lock
        with transaction.atomic() if atomic else nullcontext(): result = view(request, **kw)
    except Error as e: return error(e.status, e.message)
    except ObjectDoesNotExist: return error(404, "not found")
    except RequestDataTooBig: return error(413, "body over 1 MB")
    except UnicodeEncodeError: return error(400, "invalid text")
    except Exception:
        traceback.print_exc()
        return error(500, "internal error")
    if isinstance(result, HttpResponse): return result
    status, data = result
    return HttpResponse(status=204) if status == 204 else JsonResponse(data, status=status, safe=False)

REQUIRED = object()

def read(request, partial=False, **fields):
    """The checked fields of the JSON body. A field is a check, or (check, default) if it may be missing."""
    try: data = json.loads(request.body)
    except (ValueError, RecursionError): raise Error(400, "invalid JSON")
    if not isinstance(data, dict): raise Error(400, "expected a JSON object")
    out = {}
    for name, field in fields.items():
        check, default = field if isinstance(field, tuple) else (field, REQUIRED)
        if name in data or (default is REQUIRED and not partial):
            if name not in data or not check(data[name]): raise Error(400, f"missing or invalid: {name}")
            out[name] = data[name]
        elif not partial: out[name] = default
    return out

def text(lo, hi, pattern="(?s).*"):
    return lambda v: isinstance(v, str) and lo <= len(v) <= hi and re.fullmatch(pattern, v) is not None
def integer(lo, hi): return lambda v: type(v) is int and lo <= v <= hi       # a bool is no int
def items(check, lo, hi): return lambda v: isinstance(v, list) and lo <= len(v) <= hi and all(map(check, v))
def nullable(check): return lambda v: v is None or check(v)

UNITS = ("g", "ml", "piece")
MEALS = ("lunch", "dinner")
CSP = {"Content-Security-Policy": "default-src 'none'"}

def unit_ok(v): return isinstance(v, str) and v in UNITS
def ingredient_ok(v):
    return isinstance(v, dict) and text(1, 60)(v.get("name")) and unit_ok(v.get("unit")) \
        and integer(1, 100000)(v.get("amount"))

RECIPE = {
    "title": text(1, 100),
    "servings": integer(1, 50),
    "minutes": integer(1, 1440),
    "ingredients": items(ingredient_ok, 1, 50),
    "steps": items(text(1, 1000), 1, 50),
    "source": (nullable(text(1, 500, r"https?://.+")), None),
}

def scaled(amount, wanted, base): return -(-amount * wanted // base)      # rounded up

def converted(recipe, wanted):
    return [{"name": i.name, "unit": i.unit, "amount": scaled(i.amount, wanted, recipe.servings)}
            for i in recipe.ingredients.all()]

def recipe_json(r, wanted=None):
    wanted = wanted or r.servings
    return {"id": r.id, "title": r.title, "servings": wanted, "minutes": r.minutes,
            "ingredients": converted(r, wanted), "steps": r.steps, "source": r.source, "cooked": r.cooked}

def save_recipe(recipe, d):
    recipe.title, recipe.servings, recipe.minutes = d["title"], d["servings"], d["minutes"]
    recipe.steps, recipe.source = d["steps"], d["source"]
    recipe.save()
    recipe.ingredients.all().delete()
    seen = set()
    for position, item in enumerate(d["ingredients"]):
        key = (item["name"].lower(), item["unit"])
        if key in seen: raise Error(400, f"duplicate ingredient: {key[0]} {key[1]}")
        seen.add(key)
        Ingredient.objects.create(recipe=recipe, name=key[0], unit=key[1],
                                  amount=item["amount"], position=position)

def query_int(request, name, default, lo, hi):
    value = request.GET.get(name)
    if value is None: return default
    if not re.fullmatch(r"[0-9]+", value) or not lo <= int(value) <= hi: raise Error(400, f"invalid {name}")
    return int(value)

def parse_day(value):
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value): raise Error(400, "invalid date")
    try: return date.fromisoformat(value)
    except ValueError: raise Error(400, "invalid date")

def span(request):
    start = parse_day(request.GET.get("from", ""))
    end = parse_day(request.GET.get("to", ""))
    if start > end or (end - start).days > 30: raise Error(400, "invalid range")
    return start, end

def recipes_matching(q):
    return Recipe.objects.filter(title__iregex=re.escape(q))

def meal_json(when, meal, recipe, servings):
    return {"date": when.isoformat(), "meal": meal, "recipe_id": recipe.id,
            "title": recipe.title, "servings": servings}

def needs(start, end):
    total = {}
    meals = Meal.objects.filter(date__range=(start, end)).select_related("recipe") \
        .prefetch_related("recipe__ingredients")
    for m in meals:
        for item in converted(m.recipe, m.servings):
            key = (item["name"], item["unit"])
            total[key] = total.get(key, 0) + item["amount"]
    return total

# --- endpoints

@route("GET", "health", user=False)
def health(request): return 200, {"ok": True}

@route("GET", "recipes", user=False)
def list_recipes(request):
    order = {"title": ("title", "id"), "minutes": ("minutes", "title", "id"),
             "cooked": ("-cooked", "title", "id")}.get(request.GET.get("sort", "title"))
    if not order: raise Error(400, "invalid sort")
    found = recipes_matching(request.GET.get("q", ""))
    if "ingredient" in request.GET:
        found = found.filter(id__in=Ingredient.objects.filter(
            name=request.GET["ingredient"].lower()).values("recipe_id"))
    rows = found.order_by(*order).prefetch_related("ingredients")
    return 200, [recipe_json(r) for r in rows]

@route("POST", "recipes", user=False)
def create_recipe(request):
    d = read(request, **RECIPE)
    recipe = Recipe()
    save_recipe(recipe, d)
    return 201, recipe_json(recipe)

@route("GET", "recipes/<int:id>", user=False)
def get_recipe(request, id):
    recipe = Recipe.objects.get(id=id)
    servings = query_int(request, "servings", recipe.servings, 1, 50)
    return 200, recipe_json(recipe, servings)

@route("PUT", "recipes/<int:id>", user=False)
def replace_recipe(request, id):
    recipe = Recipe.objects.get(id=id)
    save_recipe(recipe, read(request, **RECIPE))
    return 200, recipe_json(recipe)

@route("DELETE", "recipes/<int:id>", user=False)
def delete_recipe(request, id):
    Recipe.objects.get(id=id).delete()
    return 204, None

@route("POST", "recipes/<int:id>/cook", user=False)
def cook(request, id):
    servings = read(request, servings=integer(1, 50))["servings"]
    recipe = Recipe.objects.get(id=id)
    need = converted(recipe, servings)
    stock = {(p.name, p.unit): p for p in Pantry.objects.all()}
    missing = []
    for item in need:
        key = (item["name"], item["unit"])
        have = stock[key].amount if key in stock else 0
        if have < item["amount"]:
            missing.append({"name": item["name"], "unit": item["unit"], "amount": item["amount"] - have})
    if missing:
        return JsonResponse({"error": "not enough in the pantry", "missing": missing}, status=409)
    for item in need:
        p = stock[(item["name"], item["unit"])]
        p.amount -= item["amount"]
        if p.amount: p.save()
        else: p.delete()
    recipe.cooked += 1
    recipe.save(update_fields=["cooked"])
    return 200, recipe_json(recipe, servings)

@route("POST", "pantry", user=False)
def add_pantry(request):
    d = read(request, name=text(1, 60), unit=unit_ok, amount=integer(1, 100000))
    name = d["name"].lower()
    item, _ = Pantry.objects.get_or_create(name=name, unit=d["unit"], defaults={"amount": 0})
    if item.amount + d["amount"] > 1000000: raise Error(409, "more than 1000000 of this in the pantry")
    item.amount += d["amount"]
    item.save()
    return 200, {"name": name, "unit": item.unit, "amount": item.amount}

@route("GET", "pantry", user=False)
def list_pantry(request):
    rows = Pantry.objects.filter(amount__gt=0).order_by("name", "unit")
    return 200, [{"name": p.name, "unit": p.unit, "amount": p.amount} for p in rows]

@route("PUT", "plan/<str:day>/<str:meal>", user=False)
def put_plan(request, day, meal):
    when = parse_day(day)
    if meal not in MEALS: raise Error(400, "meal must be lunch or dinner")
    d = read(request, recipe_id=integer(-(2**63), 2**63 - 1), servings=integer(1, 50))
    recipe = Recipe.objects.get(id=d["recipe_id"])
    Meal.objects.update_or_create(date=when, meal=meal,
                                  defaults={"recipe": recipe, "servings": d["servings"]})
    return 200, meal_json(when, meal, recipe, d["servings"])

@route("GET", "plan", user=False)
def list_plan(request):
    start, end = span(request)
    meals = sorted(Meal.objects.filter(date__range=(start, end)).select_related("recipe"),
                   key=lambda m: (m.date, MEALS.index(m.meal)))
    return 200, [meal_json(m.date, m.meal, m.recipe, m.servings) for m in meals]

@route("GET", "shopping", user=False)
def shopping(request):
    start, end = span(request)
    total = needs(start, end)
    have = {(p.name, p.unit): p.amount for p in Pantry.objects.all()}
    rows = []
    for (name, unit_name), amount in sorted(total.items()):
        lack = amount - have.get((name, unit_name), 0)
        if lack > 0: rows.append({"name": name, "unit": unit_name, "amount": lack})
    return 200, rows

INDEX = Engine().from_string("""<!doctype html><meta charset="utf-8"><title>Recipes</title>
<h1>Recipes</h1>
<form method="get" action="/"><input name="q" value="{{ q }}"><button>Search</button></form>
<ul>{% for r in recipes %}<li><a href="/recipes/{{ r.id }}/page">{{ r.title }}</a></li>{% endfor %}</ul>""")

PAGE = Engine().from_string("""<!doctype html><meta charset="utf-8"><title>{{ r.title }}</title>
<h1>{{ r.title }}</h1>
<p>Servings: {{ r.servings }}</p>
<h2>Ingredients</h2>
<ul>{% for i in r.ingredients.all %}<li>{{ i.amount }} {{ i.unit }} {{ i.name }}</li>{% endfor %}</ul>
<h2>Steps</h2>
<ol>{% for s in r.steps %}<li>{{ s }}</li>{% endfor %}</ol>
{% if r.source %}<p><a href="{{ r.source }}">Source</a></p>{% endif %}""")

@route("GET", "", user=False)
def index(request):
    q = request.GET.get("q", "")
    rows = recipes_matching(q).order_by("title", "id")
    return HttpResponse(INDEX.render(Context({"q": q, "recipes": rows})), headers=CSP)

@route("GET", "recipes/<int:id>/page", user=False)
def recipe_page(request, id):
    recipe = Recipe.objects.get(id=id)
    return HttpResponse(PAGE.render(Context({"r": recipe})), headers=CSP)

if __name__ == "__main__":
    with connection.schema_editor() as editor:          # create the missing tables
        present = connection.introspection.table_names()
        for model in apps.get_models():
            if model._meta.db_table not in present: editor.create_model(model)
    WSGIServer.request_queue_size = 1024
    run("127.0.0.1", PORT, get_wsgi_application(), threading=True)
```