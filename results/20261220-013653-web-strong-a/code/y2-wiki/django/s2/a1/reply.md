```python
import datetime, json, os, re, secrets, sys, traceback
from collections import defaultdict
from contextlib import nullcontext

import django
from django.conf import settings

PORT, DATADIR = int(sys.argv[1]), sys.argv[2]
os.makedirs(DATADIR, exist_ok=True)
settings.configure(
    ALLOWED_HOSTS=["*"], ROOT_URLCONF=__name__, INSTALLED_APPS=[__name__], USE_TZ=True,
    DATA_UPLOAD_MAX_MEMORY_SIZE=2 << 20, DEFAULT_AUTO_FIELD="django.db.models.BigAutoField",
    DATABASES={"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": f"{DATADIR}/data.db", "OPTIONS": {
        "transaction_mode": "IMMEDIATE", "timeout": 20,
        "init_command": "PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL"}}},
)
django.setup()

from django.apps import apps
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
    version = models.IntegerField()
    updated = models.DateTimeField()
    locked = models.BooleanField(default=False)

class PageVersion(models.Model):
    page = models.ForeignKey(Page, models.CASCADE, related_name="versions")
    version = models.IntegerField()
    title = models.CharField(max_length=100)
    text = models.TextField()
    author = models.CharField(max_length=50)
    tags = models.JSONField()
    updated = models.DateTimeField()
    class Meta:
        constraints = [models.UniqueConstraint(fields=["page", "version"], name="one_version")]

class PageTag(models.Model):
    page = models.ForeignKey(Page, models.CASCADE, related_name="tags")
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
REQUIRED = object()
NAME = re.compile(r"[a-z0-9-]{1,60}")
SLUG = r"[a-z0-9-]+"
LINK = re.compile(r"\[\[([^\[\]|]*)(?:\|[^\[\]]*)?\]\]")
INLINE = re.compile(r"\*\*(.+?)\*\*|\[\[([^\[\]|]*)(?:\|([^\[\]]*))?\]\]|\[([^\[\]]*)\]\((https?://[^\s()]*)\)")

def string(lo, hi, pattern="(?s).*"):
    return lambda v: isinstance(v, str) and lo <= len(v) <= hi and re.fullmatch(pattern, v) is not None
def integer(lo, hi): return lambda v: type(v) is int and lo <= v <= hi
def boolean(v): return isinstance(v, bool)
def items(check, lo, hi): return lambda v: isinstance(v, list) and lo <= len(v) <= hi and all(map(check, v))
TAG = string(1, 30, SLUG)

def route(method, url, editor=False):
    def add(view):
        if url not in ROUTES:
            ROUTES[url] = {}
            urlpatterns.append(path(url, lambda request, **kw: dispatch(ROUTES[url], request, kw)))
        ROUTES[url][method] = view, editor
        return view
    return add

def read(request, **fields):
    """Checked fields of the JSON body. A field is a check, or (check, default) if it may be missing."""
    try: data = json.loads(request.body)
    except (ValueError, RecursionError): raise Error(400, "invalid JSON")
    if not isinstance(data, dict): raise Error(400, "expected a JSON object")
    out = {}
    for name, field in fields.items():
        check, default = field if isinstance(field, tuple) else (field, REQUIRED)
        if name in data:
            if not check(data[name]): raise Error(400, f"missing or invalid: {name}")
            out[name] = data[name]
        elif default is REQUIRED: raise Error(400, f"missing or invalid: {name}")
        else: out[name] = default
    return out

def is_editor(request):
    key = os.environ.get("EDITOR_KEY", "")
    got = request.headers.get("X-Editor-Key")
    return bool(key) and got is not None and secrets.compare_digest(got.encode(), key.encode())

def dispatch(methods, request, kw):
    try:
        method = "GET" if request.method == "HEAD" else request.method
        if method not in methods: raise Error(405, "method not allowed")
        view, editor = methods[method]
        request.body                                   # read before the transaction takes the write lock
        if editor and not is_editor(request): raise Error(403, "editor key needed")
        with transaction.atomic() if method != "GET" else nullcontext():
            result = view(request, **kw)
    except Error as e: return error(e.status, e.message)
    except ObjectDoesNotExist: return error(404, "not found")
    except RequestDataTooBig: return error(413, "body over 2 MB")
    except UnicodeEncodeError: return error(400, "invalid text")
    except Exception:
        traceback.print_exc()
        return error(500, "internal error")
    status, data = result
    return HttpResponse(status=204) if status == 204 else JsonResponse(data, status=status, safe=False)

def stamp(t): return t.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

def links_of(text):
    return sorted({m.group(1) for m in LINK.finditer(text) if NAME.fullmatch(m.group(1))})

def store(page, title, text, author, tags):
    """Write a new version of the page: current row, history, tags and links."""
    now = timezone.now().replace(microsecond=0)
    page.title, page.text, page.author = title, text, author
    page.version += 1
    page.updated = now
    page.save()
    PageVersion.objects.create(page=page, version=page.version, title=title, text=text,
                               author=author, tags=tags, updated=now)
    PageTag.objects.filter(page=page).delete()
    PageTag.objects.bulk_create([PageTag(page=page, tag=t) for t in tags])
    Link.objects.filter(source=page).delete()
    Link.objects.bulk_create([Link(source=page, target=t) for t in links_of(text)])

def describe(pages, with_text):
    tags = defaultdict(list)
    for page_id, tag in PageTag.objects.filter(page__in=[p.id for p in pages]).values_list("page", "tag"):
        tags[page_id].append(tag)
    out = []
    for p in pages:
        d = {"name": p.name, "title": p.title}
        if with_text: d["text"] = p.text
        d.update({"author": p.author, "tags": sorted(tags[p.id]), "version": p.version,
                  "updated": stamp(p.updated), "locked": p.locked})
        out.append(d)
    return out

def check_name(name):
    if not NAME.fullmatch(name): raise Error(400, "invalid page name")

def get_page(name):
    page = Page.objects.filter(name=name).first() if NAME.fullmatch(name) else None
    if page is None: raise Error(404, "not found")
    return page

def version_of(page, number):
    v = PageVersion.objects.filter(page=page, version=number).first() if 0 <= number < 2**63 else None
    if v is None: raise Error(404, "version not found")
    return v

def query_int(request, key, default, lo, hi):
    raw = request.GET.get(key)
    if raw is None: return default
    if not re.fullmatch(r"[0-9]{1,18}", raw) or not lo <= int(raw) <= hi:
        raise Error(400, f"invalid {key}")
    return int(raw)

# --- endpoints

@route("GET", "health")
def health(request): return 200, {"ok": True}

@route("PUT", "api/pages/<str:name>")
def put_page(request, name):
    check_name(name)
    d = read(request, title=string(1, 100), text=string(0, 50000), author=string(1, 50),
             tags=(items(TAG, 0, 10), []), version=(integer(0, 2**63 - 1), None))
    tags = sorted(set(d["tags"]))
    page = Page.objects.filter(name=name).first()
    if page is None:
        page = Page(name=name, version=0, locked=False)
        status = 201
    else:
        status = 200
        if page.locked and not is_editor(request): raise Error(403, "page is locked")
        if d["version"] != page.version: raise Error(409, "version conflict")
    store(page, d["title"], d["text"], d["author"], tags)
    return status, describe([page], True)[0]

@route("GET", "api/pages/<str:name>")
def show_page(request, name):
    return 200, describe([get_page(name)], True)[0]

@route("GET", "api/pages")
def list_pages(request):
    order = {"name": ("name",), "title": ("title", "name"), "-version": ("-version", "name")}.get(
        request.GET.get("sort", "name"))
    if order is None: raise Error(400, "invalid sort")
    limit = query_int(request, "limit", 20, 1, 100)
    offset = query_int(request, "offset", 0, 0, 2**53)
    found = Page.objects.all()
    if "tag" in request.GET:
        tag = request.GET["tag"]
        if not TAG(tag): raise Error(400, "invalid tag")
        found = found.filter(tags__tag=tag)
    q = request.GET.get("q", "")
    if q: found = found.filter(Q(title__iregex=re.escape(q)) | Q(text__iregex=re.escape(q)))
    total = found.count()
    pages = list(found.order_by(*order)[offset:offset + limit])
    return 200, {"total": total, "pages": describe(pages, False)}

@route("DELETE", "api/pages/<str:name>", editor=True)
def delete_page(request, name):
    get_page(name).delete()
    return 204, None

@route("PUT", "api/pages/<str:name>/lock", editor=True)
def lock_page(request, name):
    d = read(request, locked=boolean)
    page = get_page(name)
    page.locked = d["locked"]
    page.save(update_fields=["locked"])
    return 200, describe([page], True)[0]

@route("GET", "api/pages/<str:name>/versions")
def list_versions(request, name):
    rows = PageVersion.objects.filter(page=get_page(name)).order_by("-version")
    return 200, [{"version": v.version, "title": v.title, "author": v.author, "updated": stamp(v.updated)}
                 for v in rows]

@route("GET", "api/pages/<str:name>/versions/<int:version>")
def get_version(request, name, version):
    v = version_of(get_page(name), version)
    return 200, {"version": v.version, "title": v.title, "text": v.text, "author": v.author,
                 "tags": list(v.tags), "updated": stamp(v.updated)}

@route("POST", "api/pages/<str:name>/restore")
def restore(request, name):
    d = read(request, version=integer(1, 2**63 - 1), author=string(1, 50))
    page = get_page(name)
    if page.locked and not is_editor(request): raise Error(403, "page is locked")
    old = version_of(page, d["version"])
    store(page, old.title, old.text, d["author"], list(old.tags))
    return 200, describe([page], True)[0]

@route("GET", "api/pages/<str:name>/backlinks")
def backlinks(request, name):
    rows = Page.objects.filter(links__target=name).order_by("name").values("name", "title")
    return 200, list(rows)

@route("GET", "api/tags")
def list_tags(request):
    rows = PageTag.objects.values("tag").annotate(pages=Count("page")).order_by("-pages", "tag")
    return 200, [{"tag": r["tag"], "pages": r["pages"]} for r in rows]

@route("GET", "api/wanted")
def wanted(request):
    rows = (Link.objects.exclude(target__in=Page.objects.values("name"))
            .values("target").annotate(pages=Count("source")).order_by("-pages", "target"))
    return 200, [{"name": r["target"], "pages": r["pages"]} for r in rows]

# --- HTML

def seg(kind, text, href=""): return {"kind": kind, "text": text, "href": href}

def inline(line):
    segs, pos = [], 0
    for m in INLINE.finditer(line):
        if m.start() > pos: segs.append(seg("text", line[pos:m.start()]))
        if m.group(1) is not None:
            segs.append(seg("bold", m.group(1)))
        elif m.group(2) is not None:
            target = m.group(2)
            if NAME.fullmatch(target): segs.append(seg("link", m.group(3) or target, f"/wiki/{target}"))
            else: segs.append(seg("text", m.group(0)))
        else:
            segs.append(seg("ext", m.group(4) or m.group(5), m.group(5)))
        pos = m.end()
    if pos < len(line): segs.append(seg("text", line[pos:]))
    return segs

def blocks_of(text):
    blocks, para = [], []
    def flush():
        if para:
            blocks.append({"heading": False, "lines": [inline(l) for l in para]})
            para.clear()
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if not line.strip(): flush()
        elif line.startswith("# "):
            flush()
            blocks.append({"heading": True, "lines": [inline(line[2:])]})
        else: para.append(line)
    flush()
    return blocks

CSP = {"Content-Security-Policy": "default-src 'none'"}
NOT_FOUND = '<!doctype html><meta charset="utf-8"><title>Not found</title><h1>Not found</h1>'

PAGE_HTML = Engine().from_string("""<!doctype html><meta charset="utf-8"><title>{{ title }}</title>
<h1>{{ title }}</h1>
<p>By {{ author }}{% if tags %} | Tags: {{ tags|join:", " }}{% endif %}</p>
{% for b in blocks %}{% if b.heading %}<h2>{% else %}<p>{% endif %}{% for line in b.lines %}{% if not forloop.first %}<br>{% endif %}{% for s in line %}{% if s.kind == "bold" %}<strong>{{ s.text }}</strong>{% elif s.kind == "link" %}<a href="{{ s.href }}">{{ s.text }}</a>{% elif s.kind == "ext" %}<a href="{{ s.href }}" rel="nofollow noopener">{{ s.text }}</a>{% else %}{{ s.text }}{% endif %}{% endfor %}{% endfor %}{% if b.heading %}</h2>{% else %}</p>{% endif %}
{% endfor %}""")

SEARCH_HTML = Engine().from_string("""<!doctype html><meta charset="utf-8"><title>Wiki search</title>
<h1>Wiki</h1>
<form action="/wiki" method="get"><input type="search" name="q" value="{{ q }}"> <button type="submit">Search</button></form>
<ul>{% for p in pages %}<li><a href="/wiki/{{ p.name }}">{{ p.title }}</a></li>{% endfor %}</ul>""")

def wiki_index(request):
    if request.method != "GET": return HttpResponse(status=405)
    q = request.GET.get("q", "")
    found = Page.objects.all()
    if q: found = found.filter(Q(title__iregex=re.escape(q)) | Q(text__iregex=re.escape(q)))
    pages = list(found.order_by("name").values("name", "title"))
    return HttpResponse(SEARCH_HTML.render(Context({"q": q, "pages": pages})), headers=CSP)

def wiki_page(request, name):
    if request.method != "GET": return HttpResponse(status=405)
    page = Page.objects.filter(name=name).first() if NAME.fullmatch(name) else None
    if page is None: return HttpResponse(NOT_FOUND, status=404, headers=CSP)
    tags = sorted(PageTag.objects.filter(page=page).values_list("tag", flat=True))
    html = PAGE_HTML.render(Context({"title": page.title, "author": page.author,
                                     "tags": tags, "blocks": blocks_of(page.text)}))
    return HttpResponse(html, headers=CSP)

urlpatterns += [path("wiki", wiki_index), path("wiki/<str:name>", wiki_page)]

if __name__ == "__main__":
    with connection.schema_editor() as editor:          # create the missing tables
        present = connection.introspection.table_names()
        for model in apps.get_models():
            if model._meta.db_table not in present: editor.create_model(model)
    WSGIServer.request_queue_size = 1024
    run("127.0.0.1", PORT, get_wsgi_application(), threading=True)
```