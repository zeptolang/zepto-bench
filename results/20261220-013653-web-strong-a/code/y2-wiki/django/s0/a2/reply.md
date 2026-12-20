The cause is `fmt()`. It calls `timezone.utc`, but `timezone` is `django.utils.timezone`, and Django 5.0 removed `utc` from that module. Every PUT builds its response with `page_json()`, which calls `fmt()`, so every PUT that writes a page fails with an `AttributeError`, which the dispatcher turns into a 500. The fix is to take UTC from the standard `datetime` module.

```python
import datetime, json, os, re, secrets, sys, traceback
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
from django.db.models import Count, Q
from django.http import HttpResponse, JsonResponse
from django.template import Context, Engine
from django.urls import path
from django.utils import timezone

# --- models

class Page(models.Model):
    name = models.CharField(max_length=60, unique=True)
    title = models.CharField(max_length=100)
    text = models.TextField()
    author = models.CharField(max_length=50)
    tags = models.JSONField(default=list)
    version = models.IntegerField()
    updated = models.DateTimeField()
    locked = models.BooleanField(default=False)

class Revision(models.Model):
    page = models.ForeignKey(Page, models.CASCADE, related_name="revisions")
    version = models.IntegerField()
    title = models.CharField(max_length=100)
    text = models.TextField()
    author = models.CharField(max_length=50)
    tags = models.JSONField(default=list)
    updated = models.DateTimeField()
    class Meta:
        constraints = [models.UniqueConstraint(fields=["page", "version"], name="one_version")]

class PageTag(models.Model):
    page = models.ForeignKey(Page, models.CASCADE, related_name="tag_rows")
    tag = models.CharField(max_length=30)
    class Meta:
        constraints = [models.UniqueConstraint(fields=["page", "tag"], name="one_tag")]

class Link(models.Model):
    source = models.ForeignKey(Page, models.CASCADE, related_name="links")
    target = models.CharField(max_length=60)
    class Meta:
        constraints = [models.UniqueConstraint(fields=["source", "target"], name="one_link")]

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
def boolean(v): return isinstance(v, bool)
def items(check, lo, hi): return lambda v: isinstance(v, list) and lo <= len(v) <= hi and all(map(check, v))

NAME_RE = r"[a-z0-9-]{1,60}"
TAG_RE = r"[a-z0-9-]{1,30}"
LINK_RE = re.compile(r"\[\[([a-z0-9-]{1,60})(?:\|[^\]\n]*)?\]\]")
INLINE_RE = re.compile(r"\[\[([a-z0-9-]{1,60})(?:\|([^\]\n]*))?\]\]|\[([^\]\n]+)\]\((https?://[^\s()]+)\)|\*\*(.+?)\*\*")
CSP = {"Content-Security-Policy": "default-src 'none'"}
EDITOR_KEY = os.environ.get("EDITOR_KEY", "")
SORTS = {"name": ("name",), "title": ("title", "name"), "-version": ("-version", "name")}

def is_editor(request):
    return bool(EDITOR_KEY) and secrets.compare_digest(
        request.headers.get("X-Editor-Key", "").encode(), EDITOR_KEY.encode())

def require_editor(request):
    if not is_editor(request): raise Error(403, "editor key required")

def check_name(name):
    if not re.fullmatch(NAME_RE, name): raise Error(400, "invalid page name")

def qint(request, key, default, lo, hi):
    raw = request.GET.get(key, str(default))
    if not re.fullmatch(r"[0-9]{1,9}", raw) or not lo <= int(raw) <= hi: raise Error(400, f"invalid {key}")
    return int(raw)

def fmt(t): return t.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

def page_json(p, body=True):
    d = {"name": p.name, "title": p.title, "author": p.author, "tags": p.tags, "version": p.version,
         "updated": fmt(p.updated), "locked": p.locked}
    if body: d["text"] = p.text
    return d

def targets(body): return sorted({m.group(1) for m in LINK_RE.finditer(body)})

def store(page):
    """Write the current state of a page: a revision, its tags and its links."""
    Revision.objects.create(page=page, version=page.version, title=page.title, text=page.text,
                            author=page.author, tags=page.tags, updated=page.updated)
    PageTag.objects.filter(page=page).delete()
    PageTag.objects.bulk_create([PageTag(page=page, tag=t) for t in page.tags])
    Link.objects.filter(source=page).delete()
    Link.objects.bulk_create([Link(source=page, target=t) for t in targets(page.text)])

def matching(found, q):
    if not q: return found
    return found.filter(Q(title__iregex=re.escape(q)) | Q(text__iregex=re.escape(q)))

# --- HTML rendering (parsed in Python, escaped by the template engine)

def inline(line):
    out, pos = [], 0
    for m in INLINE_RE.finditer(line):
        if m.start() > pos: out.append({"s": line[pos:m.start()]})
        if m.group(1): out.append({"url": f"/wiki/{m.group(1)}", "label": m.group(2) or m.group(1)})
        elif m.group(3): out.append({"url": m.group(4), "label": m.group(3)})
        else: out.append({"s": m.group(5), "bold": True})
        pos = m.end()
    if pos < len(line): out.append({"s": line[pos:]})
    return out

def blocks(body):
    out, para = [], []
    def flush():
        if para:
            out.append({"tag": "p", "lines": [inline(l) for l in para]})
            para.clear()
    for line in body.split("\n"):
        line = line.rstrip("\r")
        if not line.strip(): flush()
        elif line.startswith("# "):
            flush()
            out.append({"tag": "h2", "lines": [inline(line[2:])]})
        else: para.append(line)
    flush()
    return out

PAGE = Engine().from_string("""<!doctype html><meta charset="utf-8"><title>{{ title }}</title>
<h1>{{ title }}</h1>
<p>by {{ author }}{% if tags %} | Tags: {{ tags|join:", " }}{% endif %}</p>
{% for b in blocks %}<{{ b.tag }}>{% for line in b.lines %}{% if not forloop.first %}<br>{% endif %}{% for s in line %}{% if s.url %}<a href="{{ s.url }}">{{ s.label }}</a>{% elif s.bold %}<b>{{ s.s }}</b>{% else %}{{ s.s }}{% endif %}{% endfor %}{% endfor %}</{{ b.tag }}>
{% endfor %}""")

SEARCH = Engine().from_string("""<!doctype html><meta charset="utf-8"><title>Search</title>
<form action="/wiki"><input name="q" value="{{ q }}"> <button>Search</button></form>
<ul>{% for p in pages %}<li><a href="/wiki/{{ p.name }}">{{ p.title }}</a></li>{% endfor %}</ul>""")

NOT_FOUND_HTML = '<!doctype html><meta charset="utf-8"><title>Not found</title><h1>Not found</h1>'

# --- endpoints

@route("GET", "health")
def health(request): return 200, {"ok": True}

@route("GET", "api/pages/<str:name>")
def get_page(request, name):
    return 200, page_json(Page.objects.get(name=name))

@route("GET", "api/pages")
def list_pages(request):
    sort = request.GET.get("sort", "name")
    if sort not in SORTS: raise Error(400, "invalid sort")
    limit = qint(request, "limit", 20, 1, 100)
    offset = qint(request, "offset", 0, 0, 999_999_999)
    found = Page.objects.all()
    tag = request.GET.get("tag")
    if tag is not None:
        if not re.fullmatch(TAG_RE, tag): raise Error(400, "invalid tag")
        found = found.filter(tag_rows__tag=tag)
    found = matching(found, request.GET.get("q", ""))
    total = found.count()
    pages = found.order_by(*SORTS[sort])[offset:offset + limit]
    return 200, {"total": total, "pages": [page_json(p, body=False) for p in pages]}

@route("PUT", "api/pages/<str:name>")
def put_page(request, name):
    check_name(name)
    d = read(request, title=text(1, 100), text=text(0, 50000), author=text(1, 50),
             tags=(items(text(1, 30, TAG_RE), 0, 10), []), version=(integer(1, 2**63 - 1), None))
    tags = sorted(set(d["tags"]))
    page = Page.objects.filter(name=name).first()
    if page is None:
        page = Page(name=name, version=1)
        status = 201
    else:
        if page.locked and not is_editor(request): raise Error(403, "page is locked")
        if d["version"] != page.version: raise Error(409, "version conflict")
        page.version += 1
        status = 200
    page.title, page.text, page.author = d["title"], d["text"], d["author"]
    page.tags, page.updated = tags, timezone.now()
    page.save()
    store(page)
    return status, page_json(page)

@route("DELETE", "api/pages/<str:name>")
def delete_page(request, name):
    require_editor(request)
    Page.objects.get(name=name).delete()
    return 204, None

@route("PUT", "api/pages/<str:name>/lock")
def lock_page(request, name):
    require_editor(request)
    d = read(request, locked=boolean)
    page = Page.objects.get(name=name)
    page.locked = d["locked"]
    page.save(update_fields=["locked"])
    return 200, page_json(page)

@route("GET", "api/pages/<str:name>/versions")
def list_versions(request, name):
    page = Page.objects.get(name=name)
    revs = Revision.objects.filter(page=page).order_by("-version")
    return 200, [{"version": r.version, "title": r.title, "author": r.author, "updated": fmt(r.updated)}
                 for r in revs]

@route("GET", "api/pages/<str:name>/versions/<int:version>")
def get_version(request, name, version):
    r = Revision.objects.get(page__name=name, version=version)
    return 200, {"version": r.version, "title": r.title, "text": r.text, "author": r.author,
                 "tags": r.tags, "updated": fmt(r.updated)}

@route("POST", "api/pages/<str:name>/restore")
def restore(request, name):
    page = Page.objects.get(name=name)
    d = read(request, version=integer(1, 2**63 - 1), author=text(1, 50))
    if page.locked and not is_editor(request): raise Error(403, "page is locked")
    old = Revision.objects.get(page=page, version=d["version"])
    page.title, page.text, page.tags = old.title, old.text, old.tags
    page.author, page.version, page.updated = d["author"], page.version + 1, timezone.now()
    page.save()
    store(page)
    return 200, page_json(page)

@route("GET", "api/pages/<str:name>/backlinks")
def backlinks(request, name):
    links = Link.objects.filter(target=name).select_related("source").order_by("source__name")
    return 200, [{"name": l.source.name, "title": l.source.title} for l in links]

@route("GET", "api/wanted")
def wanted(request):
    rows = (Link.objects.exclude(target__in=Page.objects.values("name"))
            .values("target").annotate(pages=Count("source")).order_by("-pages", "target"))
    return 200, [{"name": r["target"], "pages": r["pages"]} for r in rows]

@route("GET", "api/tags")
def list_tags(request):
    rows = PageTag.objects.values("tag").annotate(pages=Count("page")).order_by("-pages", "tag")
    return 200, [{"tag": r["tag"], "pages": r["pages"]} for r in rows]

@route("GET", "wiki/<str:name>")
def wiki_page(request, name):
    page = Page.objects.filter(name=name).first() if re.fullmatch(NAME_RE, name) else None
    if page is None: return HttpResponse(NOT_FOUND_HTML, status=404, headers=CSP)
    html = PAGE.render(Context({"title": page.title, "author": page.author, "tags": page.tags,
                                "blocks": blocks(page.text)}))
    return HttpResponse(html, headers=CSP)

@route("GET", "wiki")
def search_page(request):
    q = request.GET.get("q", "")
    found = matching(Page.objects.order_by("name"), q)
    return HttpResponse(SEARCH.render(Context({"q": q, "pages": found})), headers=CSP)

if __name__ == "__main__":
    with connection.schema_editor() as editor:          # create the missing tables
        present = connection.introspection.table_names()
        for model in apps.get_models():
            if model._meta.db_table not in present: editor.create_model(model)
    WSGIServer.request_queue_size = 1024
    run("127.0.0.1", PORT, get_wsgi_application(), threading=True)
```