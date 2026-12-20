```python
import hmac, os, re, sys
from datetime import datetime, timezone
from html import escape as esc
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

NAME_RE = re.compile(r"[a-z0-9-]{1,60}")
TAG_RE = re.compile(r"[a-z0-9-]{1,30}")

# --- models

class Input(SQLModel):
    model_config = {"strict": True}

Tag = Annotated[str, StringConstraints(pattern=r"^[a-z0-9-]{1,30}$")]

class PageIn(Input):
    title: str = Field(min_length=1, max_length=100)
    text: str = Field(max_length=50000)
    author: str = Field(min_length=1, max_length=50)
    tags: list[Tag] = Field(default_factory=list, max_length=10)
    version: int | None = None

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

class PageVersion(SQLModel, table=True):
    page_name: str = Field(foreign_key="page.name", ondelete="CASCADE", primary_key=True)
    version: int = Field(primary_key=True)
    title: str
    text: str
    author: str
    tags: list[str] = Field(default_factory=list, sa_type=JSON)
    updated: str

class PageTag(SQLModel, table=True):
    page_name: str = Field(foreign_key="page.name", ondelete="CASCADE", primary_key=True)
    tag: str = Field(primary_key=True, index=True)

class PageLink(SQLModel, table=True):
    src: str = Field(foreign_key="page.name", ondelete="CASCADE", primary_key=True)
    dst: str = Field(primary_key=True, index=True)

# --- database helpers

engine = create_engine(f"sqlite:///{DATADIR}/data.db", connect_args={"timeout": 20})

def regexp(pattern, value):
    return value is not None and re.search(pattern, value) is not None

@event.listens_for(engine, "connect")
def connect(conn, _):
    conn.isolation_level = None                         # we send BEGIN ourselves
    conn.create_function("regexp", 2, regexp, deterministic=True)
    for pragma in ["journal_mode=WAL", "synchronous=NORMAL", "foreign_keys=ON"]: conn.execute("PRAGMA " + pragma)

@event.listens_for(engine, "begin")
def begin(conn): conn.exec_driver_sql("BEGIN IMMEDIATE" if conn.get_execution_options().get("write") else "BEGIN")

def session(request: Request):
    """One transaction per request, committed before the answer is sent. Writers queue at their first query."""
    with Session(engine.execution_options(write=request.method != "GET")) as db:
        yield db
        db.commit()

DB = Annotated[Session, Depends(session, scope="function")]

KeyHeader = Annotated[str | None, Header(alias="X-Editor-Key")]

def editor_ok(key: str | None) -> bool:
    return bool(EDITOR_KEY) and key is not None and hmac.compare_digest(key.encode(), EDITOR_KEY.encode())

def require_editor(key: KeyHeader = None):
    if not editor_ok(key): raise HTTPException(403, "editor key required")

Editor = Annotated[object, Depends(require_editor)]

def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

def check_name(name: str):
    if not NAME_RE.fullmatch(name):
        raise HTTPException(400, "name: 1-60 lower-case letters, digits and hyphens")

def find_page(db: Session, name: str) -> Page:
    page = db.get(Page, name) if NAME_RE.fullmatch(name) else None
    if page is None: raise HTTPException(404, "unknown page")
    return page

def find_version(db: Session, name: str, version: int) -> PageVersion:
    row = db.get(PageVersion, (name, version))
    if row is None: raise HTTPException(404, "unknown version")
    return row

def tags_for(db: Session, names: list[str]) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {n: [] for n in names}
    if names:
        rows = db.exec(select(PageTag.page_name, PageTag.tag)
                       .where(PageTag.page_name.in_(names)).order_by(PageTag.tag))
        for name, tag in rows: found[name].append(tag)
    return found

def page_json(page: Page, tags: list[str], text: bool = True) -> dict:
    out = {"name": page.name, "title": page.title, "author": page.author, "tags": tags,
           "version": page.version, "updated": page.updated, "locked": page.locked}
    if text: out["text"] = page.text
    return out

def filtered(tag: str | None, q: str):
    stmt = select(Page)
    if tag is not None:
        stmt = stmt.where(Page.name.in_(select(PageTag.page_name).where(PageTag.tag == tag)))
    if q:
        pattern = "(?i)" + re.escape(q)
        stmt = stmt.where(or_(Page.title.regexp_match(pattern), Page.text.regexp_match(pattern)))
    return stmt

WIKI = r"\[\[([a-z0-9-]{1,60})(?:\|([^\]\n]*))?\]\]"
WIKI_RE = re.compile(WIKI)
TOKEN = re.compile(WIKI + r"|\[([^\[\]\n]+)\]\((https?://[^\s()\[\]]+)\)|\*\*(.+?)\*\*")

def wiki_links(text: str) -> set[str]:
    return {m.group(1) for m in WIKI_RE.finditer(text)}

def store(db: Session, page: Page, tags: list[str]):
    """Replace tags and outgoing links of the page and add a version row for its current state."""
    db.execute(delete(PageTag).where(PageTag.page_name == page.name))
    db.execute(delete(PageLink).where(PageLink.src == page.name))
    db.add_all([PageTag(page_name=page.name, tag=t) for t in tags])
    db.add_all([PageLink(src=page.name, dst=d) for d in sorted(wiki_links(page.text))])
    db.add(PageVersion(page_name=page.name, version=page.version, title=page.title, text=page.text,
                       author=page.author, tags=tags, updated=page.updated))

# --- rendering

def inline(s: str) -> str:
    out, pos = [], 0
    for m in TOKEN.finditer(s):
        out.append(esc(s[pos:m.start()]))
        name, label, text, url, bold = m.groups()
        if name is not None:
            label = (label or "").strip() or name
            out.append(f'<a href="/wiki/{name}">{esc(label)}</a>')
        elif text is not None:
            out.append(f'<a href="{esc(url)}">{esc(text)}</a>')
        else:
            out.append(f"<strong>{inline(bold)}</strong>")
        pos = m.end()
    out.append(esc(s[pos:]))
    return "".join(out)

def render(text: str) -> str:
    out: list[str] = []
    para: list[str] = []

    def flush():
        if para:
            out.append("<p>" + inline("\n".join(para)).replace("\n", "<br>") + "</p>")
            para.clear()

    for line in text.splitlines():
        if not line.strip():
            flush()
        elif line.startswith("# "):
            flush()
            out.append(f"<h2>{inline(line[2:])}</h2>")
        else:
            para.append(line)
    flush()
    return "".join(out)

CSP = {"Content-Security-Policy": "default-src 'none'"}

def html_page(title: str, body: str, status: int = 200) -> HTMLResponse:
    return HTMLResponse(f'<!doctype html><meta charset="utf-8"><title>{esc(title)}</title>{body}',
                        status_code=status, headers=CSP)

# --- app and error handling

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

# --- endpoints: health

@app.get("/health")
def health(): return {"ok": True}

# --- endpoints: pages

@app.put("/api/pages/{name}")
def put_page(name: str, d: PageIn, response: Response, db: DB, key: KeyHeader = None):
    check_name(name)
    if "version" in d.model_fields_set and d.version is None:
        raise HTTPException(400, "version: must be a number, not null")
    tags = sorted(set(d.tags))
    page = db.get(Page, name)
    if page is None:
        page = Page(name=name, title=d.title, text=d.text, author=d.author,
                    version=1, updated=now(), locked=False)
        db.add(page)
        db.flush()
        response.status_code = 201
    else:
        if page.locked and not editor_ok(key): raise HTTPException(403, "page is locked")
        if d.version != page.version:
            raise HTTPException(409, f"version conflict: current version is {page.version}")
        page.title, page.text, page.author = d.title, d.text, d.author
        page.version += 1
        page.updated = now()
    store(db, page, tags)
    return page_json(page, tags)

@app.get("/api/pages/{name}")
def get_page(name: str, db: DB):
    page = find_page(db, name)
    return page_json(page, tags_for(db, [name])[name])

ORDER = {"name": (Page.name,), "title": (Page.title, Page.name), "-version": (Page.version.desc(), Page.name)}

@app.get("/api/pages")
def list_pages(db: DB, tag: str | None = None, q: str = "",
               sort: Literal["name", "title", "-version"] = "name",
               limit: Annotated[int, Query(ge=1, le=100)] = 20,
               offset: Annotated[int, Query(ge=0, lt=2**63)] = 0):
    if tag is not None and not TAG_RE.fullmatch(tag):
        raise HTTPException(400, "tag: 1-30 lower-case letters, digits and hyphens")
    stmt = filtered(tag, q)
    total = db.exec(select(func.count()).select_from(stmt.subquery())).one()
    rows = db.exec(stmt.order_by(*ORDER[sort]).offset(offset).limit(limit)).all()
    tags = tags_for(db, [p.name for p in rows])
    return {"total": total, "pages": [page_json(p, tags[p.name], text=False) for p in rows]}

@app.get("/api/tags")
def list_tags(db: DB):
    count = func.count(PageTag.page_name)
    rows = db.exec(select(PageTag.tag, count).group_by(PageTag.tag)
                   .order_by(count.desc(), PageTag.tag)).all()
    return [{"tag": t, "pages": n} for t, n in rows]

@app.delete("/api/pages/{name}", status_code=204)
def delete_page(name: str, _: Editor, db: DB):
    page = find_page(db, name)
    db.execute(delete(PageTag).where(PageTag.page_name == name))
    db.execute(delete(PageLink).where(PageLink.src == name))
    db.execute(delete(PageVersion).where(PageVersion.page_name == name))
    db.delete(page)

@app.put("/api/pages/{name}/lock")
def lock_page(name: str, d: LockIn, _: Editor, db: DB):
    check_name(name)
    page = find_page(db, name)
    page.locked = d.locked
    return page_json(page, tags_for(db, [name])[name])

# --- endpoints: versions

@app.get("/api/pages/{name}/versions")
def list_versions(name: str, db: DB):
    find_page(db, name)
    rows = db.exec(select(PageVersion).where(PageVersion.page_name == name)
                   .order_by(PageVersion.version.desc())).all()
    return [{"version": v.version, "title": v.title, "author": v.author, "updated": v.updated} for v in rows]

@app.get("/api/pages/{name}/versions/{version}")
def get_version(name: str, version: Annotated[int, Path(ge=1, lt=2**63)], db: DB):
    find_page(db, name)
    v = find_version(db, name, version)
    return {"version": v.version, "title": v.title, "text": v.text, "author": v.author,
            "tags": v.tags, "updated": v.updated}

@app.post("/api/pages/{name}/restore")
def restore_page(name: str, d: RestoreIn, db: DB, key: KeyHeader = None):
    check_name(name)
    page = find_page(db, name)
    if page.locked and not editor_ok(key): raise HTTPException(403, "page is locked")
    old = find_version(db, name, d.version)
    tags = sorted(old.tags)
    page.title, page.text, page.author = old.title, old.text, d.author
    page.version += 1
    page.updated = now()
    store(db, page, tags)
    return page_json(page, tags)

# --- endpoints: links

@app.get("/api/pages/{name}/backlinks")
def backlinks(name: str, db: DB):
    rows = db.exec(select(Page.name, Page.title)
                   .where(Page.name == PageLink.src, PageLink.dst == name)
                   .order_by(Page.name)).all()
    return [{"name": n, "title": t} for n, t in rows]

@app.get("/api/wanted")
def wanted(db: DB):
    count = func.count(PageLink.src)
    rows = db.exec(select(PageLink.dst, count)
                   .where(PageLink.dst.not_in(select(Page.name)))
                   .group_by(PageLink.dst)
                   .order_by(count.desc(), PageLink.dst)).all()
    return [{"name": n, "pages": c} for n, c in rows]

# --- endpoints: HTML

@app.get("/wiki/{name}", response_class=HTMLResponse)
def wiki_page(name: str, db: DB):
    page = db.get(Page, name) if NAME_RE.fullmatch(name) else None
    if page is None:
        return html_page("not found", "<h1>Not found</h1>", 404)
    tags = tags_for(db, [name])[name]
    tag_line = f"<p>Tags: {', '.join(esc(t) for t in tags)}</p>" if tags else ""
    body = (f"<h1>{esc(page.title)}</h1><p>by {esc(page.author)}</p>{tag_line}"
            f"<div>{render(page.text)}</div>")
    return html_page(page.title, body)

@app.get("/wiki", response_class=HTMLResponse)
def wiki_index(db: DB, q: str = ""):
    pages = db.exec(filtered(None, q).order_by(Page.name)).all()
    items = "".join(f'<li><a href="/wiki/{esc(p.name)}">{esc(p.title)}</a></li>' for p in pages)
    body = (f'<h1>Search</h1><form action="/wiki"><input name="q" value="{esc(q)}"> '
            f'<button>Search</button></form><ul>{items}</ul>')
    return html_page("Wiki", body)

if __name__ == "__main__":
    SQLModel.metadata.create_all(engine)
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
```