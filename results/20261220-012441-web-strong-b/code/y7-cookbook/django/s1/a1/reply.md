```python
import datetime, json, os, re, sys, traceback
from contextlib import nullcontext
import django
from django.apps import apps
from django.conf import settings

PORT, DATADIR = int(sys.argv[1]), sys.argv[2]
os.makedirs(DATADIR, exist_ok=True)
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
    ingredients = models.JSONField()
    steps = models.JSONField()
    source = models.CharField(max_length=500, null=True)
    cooked = models.IntegerField(default=0)

class Pantry(models.Model):
    name = models.CharField(max_length=60)
    unit = models.CharField(max_length=10)
    amount = models.IntegerField()
    class Meta:
        constraints = [models.UniqueConstraint(fields=["name", "unit"], name="one_pantry_item")]

class Plan(models.Model):
    date = models.DateField()
    meal = models.CharField(max_length=10)
    recipe = models.ForeignKey(Recipe, models.CASCADE)
    servings = models.IntegerField()
    class Meta:
        constraints = [models.UniqueConstraint(fields=["date", "meal"], name="one_meal")]

# --- helpers

class Error(Exception):
    def __init__(self, status, message): self.status, self.message = status, message

def error(status, message): return JsonResponse({"error": message}, status=status)
def handler404(request, exception): return error(404, "not found")

ROUTES, urlpatterns = {}, []

def route(method, url, atomic=True):
    """The view returns (status, data) or an HttpResponse. Writes run in one transaction."""
    def add(view):
        if url not in ROUTES: urlpatterns.append(path(url, lambda request, **kw: dispatch(ROUTES[url], request, kw)))
        ROUTES.setdefault(url, {})[method] = view, atomic and method != "GET"
        return view
    return add

def dispatch(methods, request, kw):
    try:
        if request.method not in methods: raise Error(405, "method not allowed")
        view, atomic = methods[request.method]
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

def query_int(request, name, lo, hi):
    v = request.GET.get(name)
    if v is None: return None
    if not re.fullmatch(r"[0-9]{1,6}", v) or not lo <= int(v) <= hi: raise Error(400, f"invalid {name}")
    return int(v)

DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")

def parse_date(v):
    if not isinstance(v, str) or not DATE.fullmatch(v): raise Error(400, "invalid date")
    try: return datetime.date.fromisoformat(v)
    except ValueError: raise Error(400, "invalid date")

def date_range(request):
    if "from" not in request.GET or "to" not in request.GET: raise Error(400, "from and to are required")
    start, end = parse_date(request.GET["from"]), parse_date(request.GET["to"])
    if start > end or (end - start).days > 30:
        raise Error(400, "from must not be after to, and the range is at most 31 days")
    return start, end

UNITS = ("g", "ml", "piece")
MEALS = ("lunch", "dinner")
CSP = {"Content-Security-Policy": "default-src 'none'"}

INGREDIENT = {"name": text(1, 60), "unit": lambda v: v in UNITS, "amount": integer(1, 100000)}
SOURCE = nullable(text(1, 500, r"https?://\S+"))

def ingredient_ok(v):
    return isinstance(v, dict) and all(k in v and check(v[k]) for k, check in INGREDIENT.items())

RECIPE = {"title": text(1, 100), "servings": integer(1, 50), "minutes": integer(1, 1440),
          "ingredients": items(ingredient_ok, 1, 50), "steps": items(text(1, 1000), 1, 50),
          "source": (SOURCE, None)}

RECIPE_SORTS = {"title": ("title", "id"), "minutes": ("minutes", "title", "id"),
                "cooked": ("-cooked", "title", "id")}

def clean_ingredients(raw):
    seen, out = set(), []
    for i in raw:
        key = (i["name"].lower(), i["unit"])
        if key in seen: raise Error(400, "duplicate ingredient")
        seen.add(key)
        out.append({"name": key[0], "unit": key[1], "amount": i["amount"]})
    return out

def scaled(recipe, wanted):
    """The amounts for `wanted` servings, each multiplied and rounded up."""
    return [{"name": i["name"], "unit": i["unit"],
             "amount": -(-i["amount"] * wanted // recipe.servings)} for i in recipe.ingredients]

def recipe_json(r, wanted=None):
    ingredients = r.ingredients if wanted is None else scaled(r, wanted)
    return {"id": r.id, "title": r.title, "servings": r.servings if wanted is None else wanted,
            "minutes": r.minutes, "ingredients": ingredients, "steps": r.steps,
            "source": r.source, "cooked": r.cooked}

def plan_json(p):
    return {"date": p.date.isoformat(), "meal": p.meal, "recipe_id": p.recipe_id,
            "title": p.recipe.title, "servings": p.servings}

def find_recipes(request):
    order = RECIPE_SORTS.get(request.GET.get("sort", "title"))
    if not order: raise Error(400, "invalid sort")
    recipes = list(Recipe.objects.filter(title__iregex=re.escape(request.GET.get("q", ""))).order_by(*order))
    if "ingredient" in request.GET:
        name = request.GET["ingredient"].lower()
        recipes = [r for r in recipes if any(i["name"] == name for i in r.ingredients)]
    return recipes

def stock_of(names):
    return {(p.name, p.unit): p for p in Pantry.objects.filter(name__in=list(names))}

# --- endpoints

@route("GET", "health")
def health(request): return 200, {"ok": True}

@route("GET", "recipes")
def list_recipes(request):
    return 200, [recipe_json(r) for r in find_recipes(request)]

@route("POST", "recipes")
def create_recipe(request):
    d = read(request, **RECIPE)
    d["ingredients"] = clean_ingredients(d["ingredients"])
    recipe = Recipe.objects.create(cooked=0, **d)
    return 201, recipe_json(recipe)

@route("GET", "recipes/<int:id>")
def get_recipe(request, id):
    recipe = Recipe.objects.get(id=id)
    return 200, recipe_json(recipe, query_int(request, "servings", 1, 50))

@route("PUT", "recipes/<int:id>")
def replace_recipe(request, id):
    recipe = Recipe.objects.get(id=id)
    d = read(request, **RECIPE)
    d["ingredients"] = clean_ingredients(d["ingredients"])
    for name, value in d.items(): setattr(recipe, name, value)
    recipe.save()
    return 200, recipe_json(recipe)

@route("DELETE", "recipes/<int:id>")
def delete_recipe(request, id):
    Recipe.objects.get(id=id).delete()
    return 204, None

@route("POST", "recipes/<int:id>/cook")
def cook(request, id):
    recipe = Recipe.objects.get(id=id)
    wanted = read(request, servings=integer(1, 50))["servings"]
    need = scaled(recipe, wanted)
    rows = stock_of({i["name"] for i in need})
    missing = []
    for i in need:
        row = rows.get((i["name"], i["unit"]))
        lacking = i["amount"] - (row.amount if row else 0)
        if lacking > 0: missing.append({"name": i["name"], "unit": i["unit"], "amount": lacking})
    if missing:
        return JsonResponse({"error": "not enough in the pantry", "missing": missing}, status=409)
    for i in need:
        row = rows[(i["name"], i["unit"])]
        row.amount -= i["amount"]
        if row.amount: row.save()
        else: row.delete()
    recipe.cooked += 1
    recipe.save()
    return 200, recipe_json(recipe, wanted)

@route("POST", "pantry")
def add_pantry(request):
    d = read(request, **INGREDIENT)
    row, _ = Pantry.objects.get_or_create(name=d["name"].lower(), unit=d["unit"], defaults={"amount": 0})
    row.amount += d["amount"]
    if row.amount > 1000000: raise Error(409, "more than 1000000 of this in the pantry")
    row.save()
    return 200, {"name": row.name, "unit": row.unit, "amount": row.amount}

@route("GET", "pantry")
def list_pantry(request):
    rows = Pantry.objects.filter(amount__gt=0).order_by("name", "unit")
    return 200, [{"name": p.name, "unit": p.unit, "amount": p.amount} for p in rows]

@route("PUT", "plan/<str:date>/<str:meal>")
def put_plan(request, date, meal):
    day = parse_date(date)
    if meal not in MEALS: raise Error(400, "invalid meal")
    d = read(request, recipe_id=integer(1, 2**63 - 1), servings=integer(1, 50))
    recipe = Recipe.objects.get(id=d["recipe_id"])
    plan, _ = Plan.objects.update_or_create(date=day, meal=meal,
                                            defaults={"recipe": recipe, "servings": d["servings"]})
    return 200, plan_json(plan)

@route("GET", "plan")
def list_plan(request):
    start, end = date_range(request)
    plans = Plan.objects.filter(date__range=(start, end)).select_related("recipe")
    return 200, [plan_json(p) for p in sorted(plans, key=lambda p: (p.date, MEALS.index(p.meal)))]

@route("GET", "shopping")
def shopping(request):
    start, end = date_range(request)
    need = {}
    for p in Plan.objects.filter(date__range=(start, end)).select_related("recipe"):
        for i in scaled(p.recipe, p.servings):
            key = (i["name"], i["unit"])
            need[key] = need.get(key, 0) + i["amount"]
    rows = stock_of({name for name, _ in need})
    out = []
    for key in sorted(need):
        left = need[key] - (rows[key].amount if key in rows else 0)
        if left > 0: out.append({"name": key[0], "unit": key[1], "amount": left})
    return 200, out

INDEX = Engine().from_string("""<!doctype html><meta charset="utf-8"><title>Recipes</title>
<h1>Recipes</h1>
<form method="get" action="/"><input type="search" name="q" value="{{ q }}"><button>Search</button></form>
<ul>{% for r in recipes %}<li><a href="/recipes/{{ r.id }}/page">{{ r.title }}</a></li>{% endfor %}</ul>""")

PAGE = Engine().from_string("""<!doctype html><meta charset="utf-8"><title>{{ r.title }}</title>
<h1>{{ r.title }}</h1>
<p>Servings: {{ r.servings }}</p>
<p>Minutes: {{ r.minutes }}</p>
<h2>Ingredients</h2>
<ul>{% for i in r.ingredients %}<li>{{ i.name }}: {{ i.amount }} {{ i.unit }}</li>{% endfor %}</ul>
<h2>Steps</h2>
<ol>{% for s in r.steps %}<li>{{ s }}</li>{% endfor %}</ol>
{% if r.source %}<p><a href="{{ r.source }}">Source</a></p>{% endif %}""")

@route("GET", "")
def index(request):
    html = INDEX.render(Context({"q": request.GET.get("q", ""), "recipes": find_recipes(request)}))
    return HttpResponse(html, headers=CSP)

@route("GET", "recipes/<int:id>/page")
def recipe_page(request, id):
    return HttpResponse(PAGE.render(Context({"r": Recipe.objects.get(id=id)})), headers=CSP)

if __name__ == "__main__":
    with connection.schema_editor() as editor:          # create the missing tables
        present = connection.introspection.table_names()
        for model in apps.get_models():
            if model._meta.db_table not in present: editor.create_model(model)
    WSGIServer.request_queue_size = 1024
    run("127.0.0.1", PORT, get_wsgi_application(), threading=True)
```