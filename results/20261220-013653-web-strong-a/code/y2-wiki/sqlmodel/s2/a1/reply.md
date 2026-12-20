```python
import hmac, os, re, sys
from datetime import datetime, timezone
from html import escape
from typing import Annotated, Literal

import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException, Path, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import StringConstraints
from sqlalchemy import JSON, delete, event, func, or_
from sqlmodel import Field, Session, SQLModel, create_engine, select
from starlette.exceptions import HTTPException as StarletteHTTPException

PORT, DATADIR = int(sys.argv[1]), sys.argv[2]
EDITOR_KEY = os.environ.get("EDITOR_KEY", "")
os.makedirs(DATADIR, exist_ok=True)

# --- models

class Input(SQLModel):
    model_config = {"strict": True}

Tag = Annotated[str, StringConstraints(pattern=r"^[a-z0-9-]{1,30}$")]

class PageIn(Input):
    title: str = Field(min_length=1, max_length=100)
    text: str = Field(max_length=50000)
    author: str = Field(min_length=1, max_length=50)
    tags: list[Tag] = Field(default_factory=list, max_length=10)
    version: int = Field(0, ge=0, lt=2**63)          # missing -> 0, never current

class LockIn(Input):
    locked: bool

class RestoreIn(Input):
    version: int = Field(ge=1, lt=2**63)
    author: str = Field(min_length=1, max_length=50)

class Page(SQLModel, table=True):
    name: str = Field(primary_key=True)
    title: str
    text: str
    author: str
    version: int
    updated: str
    locked: bool = False

class PageTag(SQLModel, table=True):
    page: str = Field(foreign_key="page.name", ondelete="CASCADE", primary_key=True)
    tag: str = Field(primary_key=True, index=True)

class Revision(SQLModel, table=True):
    page: str = Field(foreign_key="page.name", ondelete="CASCADE", primary_key=True)
    version: int = Field(primary_key=True)
    title: str
    text: str
    author: str
    tags: list[str] = Field(default_factory=list, sa_type=JSON)
    updated: str

class PageLink(SQLModel, table=True):
    source: str = Field(foreign_key="page.name", ondelete="CASCADE", primary_key=True)
    target: str = Field(primary_key=True, index=True)

# --- database helpers

engine = create_engine(f"sqlite:///{DATADIR}/data.db",
                       connect_args={"timeout": 20, "check_same_thread": False})

def ci_contains(hay, needle):
    return 1 if needle.casefold() in (hay or "").casefold() else 0

@event.listens_for(engine, "connect")
def connect(conn, _):
    conn.isolation_level = None                         # we send BEGIN ourselves
    for pragma in ["journal_mode=WAL", "synchronous=NORMAL", "foreign_keys=ON"]:
        conn.execute("PRAGMA " + pragma)
    conn.create_function("ci_contains", 2, ci_contains, deterministic=True)

@event.listens_for(engine, "begin")
def begin(conn):
    conn.exec_driver_sql("BEGIN IMMEDIATE" if conn.get_execution_options().get("write") else "BEGIN")

def session(request: Request):
    """One transaction per request, committed before the answer is sent."""
    with Session(engine.execution_options(write=request.method != "GET")) as db:
        yield db
        db.commit()

DB = Annotated[Session, Depends(session, scope="function")]

# --- domain helpers

NAME = re.compile(r"[a-z0-9-]{1,60}")
LINK = re.compile(r"\[\[([a-z0-9-]{1,60})(?:\|([^\[\]\n]*))?\]\]")
INLINE = re.compile(
    r"\[\[([a-z0-9-]{1,60})(?:\|([^\[\]\n]*))?\]\]"
    r"|\[([^\[\]\n]+)\]\((https?://[^\s()]+)\)"
    r"|\*\*(.+?)\*\*")
HTML_HEADERS = {"Content-Security-Policy": "default-src 'none'; form-action 'self'"}

def valid_name(name: str) -> bool:
    return NAME.fullmatch(name) is not None

def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

def is_editor(key: str | None) -> bool:
    return bool(EDITOR_KEY) and key is not None and hmac.compare_digest(key.encode(), EDITOR_KEY.encode())

def require_editor(key: str | None):
    if not is_editor(key): raise HTTPException(403, "editor key required")

def find_page(db: Session, name: str) -> Page:
    page = db.get(Page, name)
    if page is None: raise HTTPException(404, "unknown page")
    return page

def link_targets(text: str) -> set[str]:
    return {m.group(1) for m in LINK.finditer(text)}

def tags_of(db: Session, names: list[str]) -> dict[str, list[str]]:
    found = {n: [] for n in names}
    if names:
        rows = db.exec(select(PageTag.page, PageTag.tag)
                       .where(PageTag.page.in_(names)).order_by(PageTag.tag)).all()
        for n, t in rows: found[n].append(t)
    return found

def page_out(db: Session, page: Page) -> dict:
    tags = tags_of(db, [page.name])[page.name]
    return {"name": page.name, "title": page.title, "text": page.text, "author": page.author,
            "tags": tags, "version": page.version, "updated": page.updated, "locked": page.locked}

def summary(page: Page, tags: list[str]) -> dict:
    return {"name": page.name, "title": page.title, "author": page.author, "tags": tags,
            "version": page.version, "updated": page.updated, "locked": page.locked}

def matches(q: str):
    return or_(func.ci_contains(Page.title, q) == 1, func.ci_contains(Page.text, q) == 1)

def save(db: Session, page: Page, title: str, text: str, author: str, tags: list[str], when: str):
    """Writes a new version of the page and keeps tags, links and revisions in sync."""
    page.version += 1
    page.title, page.text, page.author, page.updated = title, text, author, when
    db.add(page)
    db.flush()
    db.execute(delete(PageTag).where(PageTag.page == page.name))
    db.execute(delete(PageLink).where(PageLink.source == page.name))
    db.add(Revision(page=page.name, version=page.version, title=title, text=text,
                    author=author, tags=tags, updated=when))
    db.add_all([PageTag(page=page.name, tag=t) for t in tags])
    db.add_all([PageLink(source=page.name, target=t) for t in sorted(link_targets(text))])
    db.flush()

# --- HTML rendering

def inline(line: str) -> str:
    out, pos = [], 0
    for m in INLINE.finditer(line):
        out.append(escape(line[pos:m.start()]))
        if m[1]:
            out.append(f'<a href="/wiki/{m[1]}">{escape(m[2] or m[1])}</a>')
        elif m[3]:
            out.append(f'<a href="{escape(m[4])}">{escape(m[3])}</a>')
        else:
            out.append(f"<strong>{escape(m[5])}</strong>")
        pos = m.end()
    out.append(escape(line[pos:]))
    return "".join(out)

def render(text: str) -> str:
    blocks, para = [], []

    def flush():
        if para:
            blocks.append("<p>" + "<br>".join(inline(l) for l in para) + "</p>")
            para.clear()

    for line in text.splitlines():
        if line.strip() == "":
            flush()
        elif line.startswith("# "):
            flush()
            blocks.append("<h2>" + inline(line[2:]) + "</h2>")
        else:
            para.append(line)
    flush()
    return "\n".join(blocks)

def page_html(page: Page, tags: list[str]) -> str:
    shown = ", ".join(escape(t) for t in tags) or "none"
    return ('<!doctype html><meta charset="utf-8">'
            f'<title>{escape(page.title)}</title>'
            f'<h1>{escape(page.title)}</h1>'
            f'<p class="meta">by {escape(page.author)}, version {page.version}, '
            f'updated {escape(page.updated)}, tags: {shown}</p>'
            f'{render(page.text)}'
            '<p><a href="/wiki">all pages</a></p>')

# --- app

class BodyLimit:
    def __init__(self, app, limit: int = 1 << 20):
        self.app, self.limit = app, limit

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            length = dict(scope["headers"]).get(b"content-length", b"0")
            if length.isdigit() and int(length) > self.limit:
                return await JSONResponse({"error": "body over 1 MB"}, 413)(scope, receive, send)
        await self.app(scope, receive, send)

app = FastAPI(openapi_url=None, redirect_slashes=False)
app.add_middleware(BodyLimit)

@app.exception_handler(StarletteHTTPException)
def http_error(request: Request, e: StarletteHTTPException):
    if request.url.path.startswith("/wiki") and e.status_code == 404:
        return HTMLResponse('<!doctype html><meta charset="utf-8"><title>Not found</title>'
                            f'<h1>Not found</h1><p>{escape(str(e.detail))}</p>', 404, headers=HTML_HEADERS)
    return JSONResponse({"error": e.detail}, e.status_code)

@app.exception_handler(RequestValidationError)
def invalid(request: Request, e: RequestValidationError):
    first = e.errors()[0]
    loc = first.get("loc", ())
    if loc and loc[0] == "path": return JSONResponse({"error": "not found"}, 404)
    field = str(loc[-1]) if loc else "body"
    return JSONResponse({"error": f"{field}: {first['msg']}"}, 400)

@app.exception_handler(Exception)
def crash(request: Request, e: Exception):
    return JSONResponse({"error": "internal error"}, 500)

Id = Annotated[int, Path(ge=0, lt=2**63)]

@app.get("/health")
def health():
    return {"ok": True}

# --- pages

@app.put("/api/pages/{name}")
def put_page(name: str, d: PageIn, response: Response, db: DB,
             x_editor_key: Annotated[str | None, Header()] = None):
    if not valid_name(name):
        raise HTTPException(400, "name: 1-60 lower-case letters, digits or hyphens")
    page = db.get(Page, name)
    if page is None:
        page = Page(name=name, title="", text="", author="", version=0, updated="", locked=False)
        response.status_code = 201
    else:
        if page.locked and not is_editor(x_editor_key):
            raise HTTPException(403, "page is locked")
        if d.version != page.version:
            raise HTTPException(409, "not the current version")
    save(db, page, d.title, d.text, d.author, sorted(set(d.tags)), now())
    return page_out(db, page)

@app.get("/api/pages/{name}")
def get_page(name: str, db: DB):
    return page_out(db, find_page(db, name))

@app.get("/api/pages")
def list_pages(db: DB, tag: str | None = None, q: str = "",
               sort: Literal["name", "title", "-version"] = "name",
               limit: Annotated[int, Query(ge=1, le=100)] = 20,
               offset: Annotated[int, Query(ge=0, lt=2**63)] = 0):
    query = select(Page)
    if tag is not None:
        query = query.where(Page.name.in_(select(PageTag.page).where(PageTag.tag == tag)))
    if q:
        query = query.where(matches(q))
    total = db.exec(select(func.count()).select_from(query.subquery())).one()
    order = {"name": (Page.name,),
             "title": (Page.title, Page.name),
             "-version": (Page.version.desc(), Page.name)}[sort]
    rows = db.exec(query.order_by(*order).offset(offset).limit(limit)).all()
    tags = tags_of(db, [p.name for p in rows])
    return {"total": total, "pages": [summary(p, tags[p.name]) for p in rows]}

@app.get("/api/tags")
def list_tags(db: DB):
    rows = db.exec(select(PageTag.tag, func.count()).group_by(PageTag.tag)
                   .order_by(func.count().desc(), PageTag.tag)).all()
    return [{"tag": t, "pages": n} for t, n in rows]

@app.delete("/api/pages/{name}", status_code=204)
def delete_page(name: str, db: DB, x_editor_key: Annotated[str | None, Header()] = None):
    require_editor(x_editor_key)
    page = find_page(db, name)
    db.execute(delete(Revision).where(Revision.page == name))
    db.execute(delete(PageTag).where(PageTag.page == name))
    db.execute(delete(PageLink).where(PageLink.source == name))
    db.delete(page)

@app.put("/api/pages/{name}/lock")
def lock_page(name: str, d: LockIn, db: DB, x_editor_key: Annotated[str | None, Header()] = None):
    require_editor(x_editor_key)
    page = find_page(db, name)
    page.locked = d.locked
    db.add(page)
    db.flush()
    return page_out(db, page)

# --- versions

@app.get("/api/pages/{name}/versions")
def list_versions(name: str, db: DB):
    find_page(db, name)
    rows = db.exec(select(Revision).where(Revision.page == name)
                   .order_by(Revision.version.desc())).all()
    return [{"version": r.version, "title": r.title, "author": r.author, "updated": r.updated}
            for r in rows]

@app.get("/api/pages/{name}/versions/{version}")
def get_version(name: str, version: Id, db: DB):
    rev = db.get(Revision, (name, version))
    if rev is None: raise HTTPException(404, "unknown version")
    return {"version": rev.version, "title": rev.title, "text": rev.text, "author": rev.author,
            "tags": sorted(rev.tags), "updated": rev.updated}

@app.post("/api/pages/{name}/restore")
def restore(name: str, d: RestoreIn, db: DB, x_editor_key: Annotated[str | None, Header()] = None):
    page = find_page(db, name)
    if page.locked and not is_editor(x_editor_key):
        raise HTTPException(403, "page is locked")
    rev = db.get(Revision, (name, d.version))
    if rev is None: raise HTTPException(404, "unknown version")
    save(db, page, rev.title, rev.text, d.author, sorted(set(rev.tags)), now())
    return page_out(db, page)

# --- links

@app.get("/api/pages/{name}/backlinks")
def backlinks(name: str, db: DB):
    rows = db.exec(select(Page.name, Page.title).select_from(Page)
                   .join(PageLink, PageLink.source == Page.name)
                   .where(PageLink.target == name).order_by(Page.name)).all()
    return [{"name": n, "title": t} for n, t in rows]

@app.get("/api/wanted")
def wanted(db: DB):
    rows = db.exec(select(PageLink.target, func.count())
                   .where(PageLink.target.not_in(select(Page.name)))
                   .group_by(PageLink.target)
                   .order_by(func.count().desc(), PageLink.target)).all()
    return [{"name": t, "pages": n} for t, n in rows]

# --- HTML

@app.get("/wiki/{name}", response_class=HTMLResponse)
def wiki_page(name: str, db: DB):
    page = find_page(db, name)
    tags = tags_of(db, [name])[name]
    return HTMLResponse(page_html(page, tags), headers=HTML_HEADERS)

@app.get("/wiki", response_class=HTMLResponse)
def wiki_index(db: DB, q: str = ""):
    query = select(Page.name, Page.title).order_by(Page.name)
    if q:
        query = query.where(matches(q))
    rows = db.exec(query).all()
    items = "".join(f'<li><a href="/wiki/{n}">{escape(t)}</a></li>' for n, t in rows)
    return HTMLResponse(
        '<!doctype html><meta charset="utf-8"><title>Search</title><h1>Search</h1>'
        f'<form action="/wiki" method="get"><input name="q" value="{escape(q, quote=True)}">'
        '<button>Search</button></form>'
        f'<ul>{items}</ul>', headers=HTML_HEADERS)

if __name__ == "__main__":
    SQLModel.metadata.create_all(engine)
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
```