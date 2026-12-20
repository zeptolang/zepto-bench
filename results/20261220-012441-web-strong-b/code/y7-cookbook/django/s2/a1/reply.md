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
    ingredients = models.JSONField()          # list of {name, unit, amount}
    steps = models.JSONField()
    source = models.CharField(max_length=500, null=True)
    cooked = models.IntegerField(default=0)

class Pantry(models.Model):
    name = models.CharField(max_length=60)
    unit = models.CharField(max_length=10)
    amount = models.IntegerField()
    class Meta:
        constraints = [models.UniqueConstraint(fields=["name", "unit"], name="pantry_item")]

class Meal(models.Model):
    date = models.DateField()
    meal = models.CharField(max_length=6)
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

def route(method, url):
    """The view returns (status, data) or an HttpResponse. Writes run in one transaction."""
    def add(view):
        if url not in ROUTES: urlpatterns.append(path(url, lambda request, **kw: dispatch(ROUTES[url], request, kw)))
        ROUTES.setdefault(url, {})[method] = view, method != "GET"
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

def read(request, **fields):
    """The checked fields of the JSON body. A field is a check, or (check, default) if it may be missing."""
    try: data = json.loads(request.body)
    except (ValueError, RecursionError): raise Error(400, "invalid JSON")
    if not isinstance(data, dict): raise Error(400, "expected a JSON object")
    out = {}
    for name, field in fields.items():
        check, default = field if isinstance(field, tuple) else (field, REQUIRED)
        if name not in data:
            if default is REQUIRED: raise Error(400, f"missing or invalid: {name}")
            out[name] = default
        elif not check(data[name]): raise Error(400, f"missing or invalid: {name}")
        else: out[name] = data[name]
    return out

def text(lo, hi, pattern="(?s).*"):
    return lambda v: isinstance(v, str) and lo <= len(v) <= hi and re.fullmatch(pattern, v) is not None
def integer(lo, hi): return lambda v: type(v) is int and lo <= v <= hi       # a bool is no int
def items(check, lo, hi): return lambda v: isinstance(v, list) and lo <= len(v) <= hi and all(map(check, v))
def nullable(check): return lambda v: v is None or check(v)

NAME, AMOUNT = text(1, 60), integer(1, 100000)
def unit(v): return v in ("g", "ml", "piece")
def ingredient(v):
    return isinstance(v, dict) and NAME(v.get("name")) and unit(v.get("unit")) and AMOUNT(v.get("amount"))

RECIPE = {"title": text(1, 100), "servings": integer(1, 50), "minutes": integer(1, 1440),
          "ingredients": items(ingredient, 1, 50), "steps": items(text(1, 1000), 1, 50),
          "source": (nullable(text(1, 500, r"https?://\S+")), None)}
PANTRY = {"name": NAME, "unit": unit, "amount": AMOUNT}

def recipe_fields(d):
    ings = [{"name": i["name"].lower(), "unit": i["unit"], "amount": i["amount"]} for i in d["ingredients"]]
    if len({(i["name"], i["unit"]) for i in ings}) != len(ings): raise Error(400, "duplicate ingredient")
    return {**d, "ingredients": ings}

def scale(ingredients, servings, wanted):
    """Amounts for `wanted` servings, rounded up."""
    return [{"name": i["name"], "unit": i["unit"], "amount": -(-i["amount"] * wanted // servings)}
            for i in ingredients]

def show(r, wanted=None):
    if wanted is None: ings, servings = r.ingredients, r.servings
    else: ings, servings = scale(r.ingredients, r.servings, wanted), wanted
    return {"id": r.id, "title": r.title, "servings": servings, "minutes": r.minutes,
            "ingredients": ings, "steps": r.steps, "source": r.source, "cooked": r.cooked}

def qint(request, name, lo, hi):
    v = request.GET.get(name)
    if v is None: return None
    if not re.fullmatch(r"[0-9]{1,6}", v) or not lo <= int(v) <= hi: raise Error(400, f"invalid {name}")
    return int(v)

def parse_day(v):
    if not isinstance(v, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", v):
        raise Error(400, "invalid date")
    try: return datetime.date.fromisoformat(v)
    except ValueError: raise Error(400, "invalid date")

def day_range(request):
    first, last = request.GET.get("from"), request.GET.get("to")
    if first is None or last is None: raise Error(400, "from and to are required")
    first, last = parse_day(first), parse_day(last)
    if first > last or (last - first).days > 30: raise Error(400, "invalid date range")
    return first, last

SORTS = {"title": lambda r: (r.title.casefold(), r.id),
         "minutes": lambda r: (r.minutes, r.title.casefold(), r.id),
         "cooked": lambda r: (-r.cooked, r.title.casefold(), r.id)}

def find(q, ingredient):
    found = Recipe.objects.all()
    if q: found = found.filter(title__iregex=re.escape(q))
    found = list(found)
    if ingredient is not None:
        found = [r for r in found if any(i["name"] == ingredient for i in r.ingredients)]
    return found

CSP = {"Content-Security-Policy": "default-src 'none'"}

INDEX = Engine().from_string("""<!doctype html><meta charset="utf-8"><title>Recipes</title>
<h1>Recipes</h1>
<form action="/"><input name="q" value="{{ q }}"> <button>Search</button></form>
<ul>{% for r in recipes %}<li><a href="/recipes/{{ r.id }}/page">{{ r.title }}</a></li>{% endfor %}</ul>""")

RECIPE_PAGE = Engine().from_string("""<!doctype html><meta charset="utf-8"><title>{{ r.title }}</title>
<h1>{{ r.title }}</h1>
<p>Servings: {{ r.servings }}</p>
<h2>Ingredients</h2>
<ul>{% for i in r.ingredients %}<li>{{ i.name }}: {{ i.amount }} {{ i.unit }}</li>{% endfor %}</ul>
<h2>Steps</h2>
<ol>{% for s in r.steps %}<li>{{ s }}</li>{% endfor %}</ol>
{% if r.source %}<p><a href="{{ r.source }}">Source</a></p>{% endif %}""")

# --- endpoints

@route("GET", "health")
def health(request): return 200, {"ok": True}

@route("POST", "recipes")
def create_recipe(request):
    return 201, show(Recipe.objects.create(**recipe_fields(read(request, **RECIPE))))

@route("GET", "recipes")
def list_recipes(request):
    sort = request.GET.get("sort", "title")
    if sort not in SORTS: raise Error(400, "invalid sort")
    ingredient = request.GET.get("ingredient")
    if ingredient is not None:
        if not NAME(ingredient): raise Error(400, "invalid ingredient")
        ingredient = ingredient.lower()
    found = sorted(find(request.GET.get("q", ""), ingredient), key=SORTS[sort])
    return 200, [show(r) for r in found]

@route("GET", "recipes/<int:id>")
def get_recipe(request, id):
    r = Recipe.objects.get(id=id)
    return 200, show(r, qint(request, "servings", 1, 50))

@route("PUT", "recipes/<int:id>")
def put_recipe(request, id):
    r = Recipe.objects.get(id=id)
    for name, value in recipe_fields(read(request, **RECIPE)).items(): setattr(r, name, value)
    r.save()
    return 200, show(r)

@route("DELETE", "recipes/<int:id>")
def delete_recipe(request, id):
    Recipe.objects.get(id=id).delete()                 # planned meals go with it
    return 204, None

@route("POST", "recipes/<int:id>/cook")
def cook(request, id):
    r = Recipe.objects.get(id=id)
    wanted = read(request, servings=integer(1, 50))["servings"]
    needs = scale(r.ingredients, r.servings, wanted)
    stock = {(p.name, p.unit): p for p in Pantry.objects.filter(name__in=[i["name"] for i in needs])}
    missing = []
    for i in needs:
        key = (i["name"], i["unit"])
        have = stock[key].amount if key in stock else 0
        if have < i["amount"]:
            missing.append({"name": i["name"], "unit": i["unit"], "amount": i["amount"] - have})
    if missing:
        return JsonResponse({"error": "not enough in the pantry", "missing": missing}, status=409)
    for i in needs:
        p = stock[(i["name"], i["unit"])]
        if p.amount == i["amount"]: p.delete()
        else:
            p.amount -= i["amount"]
            p.save()
    r.cooked += 1
    r.save()
    return 200, show(r, wanted)

@route("POST", "pantry")
def add_pantry(request):
    d = read(request, **PANTRY)
    name = d["name"].lower()
    p = Pantry.objects.filter(name=name, unit=d["unit"]).first()
    if p is None: p = Pantry(name=name, unit=d["unit"], amount=0)
    if p.amount + d["amount"] > 1000000: raise Error(409, "more than 1000000 of one thing")
    p.amount += d["amount"]
    p.save()
    return 200, {"name": p.name, "unit": p.unit, "amount": p.amount}

@route("GET", "pantry")
def list_pantry(request):
    rows = Pantry.objects.filter(amount__gt=0).order_by("name", "unit")
    return 200, [{"name": p.name, "unit": p.unit, "amount": p.amount} for p in rows]

@route("PUT", "plan/<str:date>/<str:meal>")
def put_meal(request, date, meal):
    day = parse_day(date)
    if meal not in ("lunch", "dinner"): raise Error(400, "meal must be lunch or dinner")
    d = read(request, recipe_id=integer(1, 2**63 - 1), servings=integer(1, 50))
    recipe = Recipe.objects.get(id=d["recipe_id"])
    Meal.objects.update_or_create(date=day, meal=meal,
                                  defaults={"recipe": recipe, "servings": d["servings"]})
    return 200, {"date": day.isoformat(), "meal": meal, "recipe_id": recipe.id,
                 "title": recipe.title, "servings": d["servings"]}

@route("GET", "plan")
def list_plan(request):
    first, last = day_range(request)
    rows = Meal.objects.filter(date__range=(first, last)).select_related("recipe")
    rows = sorted(rows, key=lambda m: (m.date, m.meal != "lunch"))
    return 200, [{"date": m.date.isoformat(), "meal": m.meal, "recipe_id": m.recipe_id,
                  "title": m.recipe.title, "servings": m.servings} for m in rows]

@route("GET", "shopping")
def shopping(request):
    first, last = day_range(request)
    total = {}
    for m in Meal.objects.filter(date__range=(first, last)).select_related("recipe"):
        for i in scale(m.recipe.ingredients, m.recipe.servings, m.servings):
            key = (i["name"], i["unit"])
            total[key] = total.get(key, 0) + i["amount"]
    have = {(p.name, p.unit): p.amount for p in Pantry.objects.all()}
    out = []
    for (name, u), amount in sorted(total.items()):
        need = amount - have.get((name, u), 0)
        if need > 0: out.append({"name": name, "unit": u, "amount": need})
    return 200, out

@route("GET", "")
def index(request):
    q = request.GET.get("q", "")
    rows = sorted(find(q, None), key=SORTS["title"])
    return HttpResponse(INDEX.render(Context({"q": q, "recipes": rows})), headers=CSP)

@route("GET", "recipes/<int:id>/page")
def recipe_page(request, id):
    r = show(Recipe.objects.get(id=id))
    return HttpResponse(RECIPE_PAGE.render(Context({"r": r})), headers=CSP)

if __name__ == "__main__":
    with connection.schema_editor() as editor:          # create the missing tables
        present = connection.introspection.table_names()
        for model in apps.get_models():
            if model._meta.db_table not in present: editor.create_model(model)
    WSGIServer.request_queue_size = 1024
    run("127.0.0.1", PORT, get_wsgi_application(), threading=True)
```