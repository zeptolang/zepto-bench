The 500 comes from `iso()`. It calls `timezone.utc`, but `django.utils.timezone` no longer has a `utc` attribute (removed in Django 5.0). Every response that includes `updated` fails, which is why almost every test fails. The fix uses `datetime.timezone.utc` from the standard library. Nothing else in the file changes.

```python
import json, os, re, secrets, sys, traceback
import datetime
from contextlib import nullcontext

PORT, DATADIR = int(sys.argv[1]), sys.argv[2]
os.makedirs(DATADIR, exist_ok=True)

import django
from django.conf import settings

settings.configure(
    ALLOWED_HOSTS=["*"], ROOT_URLCONF=__name__, INSTALLED_APPS=[__name__], USE_TZ=True,
    DATA_UPLOAD_MAX_MEMORY_SIZE=1 << 20,
    DATABASES={"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": f"{DATADIR}/data.db", "OPTIONS": {
        "transaction_mode": "IMMEDIATE", "timeout": 20,
        "init_command": "PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL"}}})
django.setup()

from django.apps import apps
from django.core.exceptions import ObjectDoesNotExist, RequestDataTooBig
from django.core.servers.basehttp import WSGIServer, run
from django.core.wsgi import get_wsgi_application
from django.db import connection, models, transaction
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
    page = models.ForeignKey(Page, models.CASCADE)
    version = models.IntegerField()
    title = models.CharField(max_length=100)
    text = models.TextField()
    author = models.CharField(max_length=50)
    tags = models.JSONField()
    updated = models.DateTimeField()
    class Meta:
        constraints = [models.UniqueConstraint(fields=["page", "version"], name="one_version")]

class PageTag(models.Model):
    page = models.ForeignKey(Page, models.CASCADE)
    tag = models.CharField(max_length=30, db_index=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=["page", "tag"], name="one_tag")]

class Link(models.Model):
    source = models.ForeignKey(Page, models.CASCADE)
    target = models.CharField(max_length=60, db_index=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=["source", "target"], name="one_link")]

# --- helpers

class Error(Exception):
    def __init__(self, status, message): self.status, self.message = status, message

ERROR = Engine().from_string(
    '<!doctype html><meta charset="utf-8"><title>{{ message }}</title><h1>{{ message }}</h1>')
CSP = {"Content-Security-Policy": "default-src 'none'"}

def fail(status, message, html=False):
    if html: return HttpResponse(ERROR.render(Context({"message": message})), status=status)
    return JsonResponse({"error": message}, status=status)

def handler404(request, exception): return fail(404, "not found")

ROUTES, urlpatterns = {}, []

def route(method, url, atomic=False, html=False):
    """The view returns (status, data) or an HttpResponse. Writes run in one transaction."""
    def add(view):
        if url not in ROUTES:
            urlpatterns.append(path(url, lambda request, **kw: dispatch(ROUTES[url], request, kw)))
        ROUTES.setdefault(url, {})[method] = view, atomic, html
        return view
    return add

def dispatch(methods, request, kw):
    atomic = html = False
    try:
        if request.method not in methods: raise Error(405, "method not allowed")
        view, atomic, html = methods[request.method]
        request.body                                   # read it before the transaction takes the write lock
        with transaction.atomic() if atomic else nullcontext(): result = view(request, **kw)
    except Error as e: return fail(e.status, e.message, html)
    except ObjectDoesNotExist: return fail(404, "not found", html)
    except RequestDataTooBig: return fail(413, "body over 1 MB", html)
    except UnicodeEncodeError: return fail(400, "invalid text", html)
    except Exception:
        traceback.print_exc()
        return fail(500, "internal error", html)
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
def boolean(v): return isinstance(v, bool)
def is_int(v): return type(v) is int

def number(value, lo, hi):
    if not re.fullmatch(r"[0-9]{1,10}", value) or not lo <= int(value) <= hi:
        raise Error(400, "invalid number in query")
    return int(value)

MAX = 2 ** 31 - 1
SLUG = "[a-z0-9-]+"
TAG = "[a-z0-9-]{1,30}"
NAME = re.compile(r"[a-z0-9-]{1,60}")
LINK = re.compile(r"\[\[([a-z0-9-]{1,60})(?:\|([^\[\]\n]+))?\]\]")
INLINE = re.compile(
    r'\[\[([a-z0-9-]{1,60})(?:\|([^\[\]\n]+))?\]\]|\[([^\[\]\n]+)\]\((https?://[^\s()<>"]+)\)|\*\*(.+?)\*\*')

def editor_ok(request):
    key = os.environ.get("EDITOR_KEY", "")
    given = request.headers.get("X-Editor-Key", "")
    return bool(key) and secrets.compare_digest(given.encode(), key.encode())

def require_editor(request):
    if not editor_ok(request): raise Error(403, "editor key required")

def iso(t):
    return t.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

def page_json(p, body=True):
    d = {"name": p.name, "title": p.title}
    if body: d["text"] = p.text
    d.update(author=p.author, tags=p.tags, version=p.version, updated=iso(p.updated), locked=p.locked)
    return d

def link_targets(source):
    return sorted({m.group(1) for m in LINK.finditer(source)})

def store(page, name, f, now):
    """Writes a new version of the page (creates the page if None) and refreshes tags and links."""
    if page is None: page = Page(name=name, version=0)
    page.title, page.text, page.author = f["title"], f["text"], f["author"]
    page.tags = sorted(set(f["tags"]))
    page.version += 1
    page.updated = now
    page.save()
    Revision.objects.create(page=page, version=page.version, title=page.title, text=page.text,
                            author=page.author, tags=page.tags, updated=now)
    PageTag.objects.filter(page=page).delete()
    PageTag.objects.bulk_create([PageTag(page=page, tag=t) for t in page.tags])
    Link.objects.filter(source=page).delete()
    Link.objects.bulk_create([Link(source=page, target=t) for t in link_targets(page.text)])
    return page

def search(found, q):
    if not q: return found
    pattern = re.escape(q)
    return found.filter(models.Q(title__iregex=pattern) | models.Q(text__iregex=pattern))

# --- endpoints

@route("GET", "health")
def health(request): return 200, {"ok": True}

@route("GET", "api/pages/<str:name>")
def get_page(request, name):
    return 200, page_json(Page.objects.get(name=name))

@route("PUT", "api/pages/<str:name>", atomic=True)
def put_page(request, name):
    if not NAME.fullmatch(name): raise Error(400, "invalid page name")
    d = read(request, title=text(1, 100), text=text(0, 50000), author=text(1, 50),
             tags=(items(text(1, 30, SLUG), 0, 10), []), version=(is_int, None))
    page = Page.objects.filter(name=name).first()
    if page is not None:
        if page.locked: require_editor(request)
        if d["version"] != page.version: raise Error(409, "version is not the current one")
    created = page is None
    page = store(page, name, d, timezone.now())
    return (201 if created else 200), page_json(page)

@route("DELETE", "api/pages/<str:name>", atomic=True)
def delete_page(request, name):
    require_editor(request)
    Page.objects.get(name=name).delete()
    return 204, None

@route("GET", "api/pages")
def list_pages(request):
    q = request.GET
    order = {"name": ["name"], "title": ["title", "name"], "-version": ["-version", "name"]}.get(
        q.get("sort", "name"))
    if order is None: raise Error(400, "invalid sort")
    limit = number(q.get("limit", "20"), 1, 100)
    offset = number(q.get("offset", "0"), 0, 10 ** 9)
    found = search(Page.objects.all(), q.get("q", ""))
    if "tag" in q:
        if not re.fullmatch(TAG, q["tag"]): raise Error(400, "invalid tag")
        found = found.filter(pagetag__tag=q["tag"])
    total = found.count()
    pages = list(found.order_by(*order)[offset:offset + limit])
    return 200, {"total": total, "pages": [page_json(p, body=False) for p in pages]}

@route("GET", "api/tags")
def list_tags(request):
    rows = PageTag.objects.values("tag").annotate(pages=models.Count("page")).order_by("-pages", "tag")
    return 200, [{"tag": r["tag"], "pages": r["pages"]} for r in rows]

@route("PUT", "api/pages/<str:name>/lock", atomic=True)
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
    return 200, [{"version": r.version, "title": r.title, "author": r.author, "updated": iso(r.updated)}
                 for r in revs]

@route("GET", "api/pages/<str:name>/versions/<int:version>")
def get_version(request, name, version):
    if version > MAX: raise Error(404, "not found")
    r = Revision.objects.get(page__name=name, version=version)
    return 200, {"version": r.version, "title": r.title, "text": r.text, "author": r.author,
                 "tags": r.tags, "updated": iso(r.updated)}

@route("POST", "api/pages/<str:name>/restore", atomic=True)
def restore(request, name):
    d = read(request, version=integer(1, MAX), author=text(1, 50))
    page = Page.objects.get(name=name)
    if page.locked: require_editor(request)
    rev = Revision.objects.get(page=page, version=d["version"])
    page = store(page, name, {"title": rev.title, "text": rev.text, "author": d["author"],
                              "tags": rev.tags}, timezone.now())
    return 200, page_json(page)

@route("GET", "api/pages/<str:name>/backlinks")
def backlinks(request, name):
    links = Link.objects.filter(target=name).select_related("source").order_by("source__name")
    return 200, [{"name": l.source.name, "title": l.source.title} for l in links]

@route("GET", "api/wanted")
def wanted(request):
    rows = (Link.objects.exclude(target__in=Page.objects.values("name"))
            .values("target").annotate(pages=models.Count("source")).order_by("-pages", "target"))
    return 200, [{"name": r["target"], "pages": r["pages"]} for r in rows]

# --- HTML

def inline(line):
    """Splits one line into segments; the template escapes every piece."""
    out, pos = [], 0
    for m in INLINE.finditer(line):
        if m.start() > pos: out.append({"kind": "text", "text": line[pos:m.start()]})
        if m.group(1): out.append({"kind": "link", "name": m.group(1), "label": m.group(2) or m.group(1)})
        elif m.group(3): out.append({"kind": "ext", "url": m.group(4), "label": m.group(3)})
        else: out.append({"kind": "bold", "text": m.group(5)})
        pos = m.end()
    if pos < len(line): out.append({"kind": "text", "text": line[pos:]})
    return out

def render_blocks(source):
    out, para = [], None
    for line in source.replace("\r\n", "\n").split("\n"):
        if not line.strip():
            para = None
        elif line.startswith("# "):
            out.append({"tag": "h2", "lines": [inline(line[2:])]})
            para = None
        else:
            if para is None:
                para = {"tag": "p", "lines": []}
                out.append(para)
            para["lines"].append(inline(line))
    return out

PAGE = Engine().from_string("""<!doctype html><meta charset="utf-8"><title>{{ page.title }}</title>
<h1>{{ page.title }}</h1>
<p>By {{ page.author }}. Tags: {% for t in page.tags %}{{ t }}{% if not forloop.last %}, {% endif %}{% empty %}none{% endfor %}</p>
{% for b in blocks %}<{{ b.tag }}>{% for line in b.lines %}{% if not forloop.first %}<br>{% endif %}{% for s in line %}{% if s.kind == "text" %}{{ s.text }}{% elif s.kind == "bold" %}<strong>{{ s.text }}</strong>{% elif s.kind == "link" %}<a href="/wiki/{{ s.name }}">{{ s.label }}</a>{% else %}<a href="{{ s.url }}" rel="nofollow noopener">{{ s.label }}</a>{% endif %}{% endfor %}{% endfor %}</{{ b.tag }}>
{% endfor %}""")

INDEX = Engine().from_string("""<!doctype html><meta charset="utf-8"><title>Wiki</title>
<h1>Wiki</h1>
<form method="get" action="/wiki"><input type="search" name="q" value="{{ q }}"><button>Search</button></form>
<ul>{% for p in pages %}<li><a href="/wiki/{{ p.name }}">{{ p.title }}</a></li>{% endfor %}</ul>""")

@route("GET", "wiki/<str:name>", html=True)
def wiki_page(request, name):
    page = Page.objects.get(name=name)
    html = PAGE.render(Context({"page": page, "blocks": render_blocks(page.text)}))
    return HttpResponse(html, headers=CSP)

@route("GET", "wiki", html=True)
@route("GET", "wiki/", html=True)
def wiki_index(request):
    q = request.GET.get("q", "")
    pages = search(Page.objects.all(), q).order_by("name")
    return HttpResponse(INDEX.render(Context({"q": q, "pages": pages})), headers=CSP)

if __name__ == "__main__":
    with connection.schema_editor() as editor:          # create the missing tables
        present = connection.introspection.table_names()
        for model in apps.get_models():
            if model._meta.db_table not in present: editor.create_model(model)
    WSGIServer.request_queue_size = 1024
    run("127.0.0.1", PORT, get_wsgi_application(), threading=True)
```