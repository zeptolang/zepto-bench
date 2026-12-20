```python
import hmac
import os
import re
import sys
from datetime import datetime, timezone
from html import escape
from typing import Annotated, Literal

import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException, Path, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator
from sqlalchemy import JSON, delete, event, func, or_
from sqlmodel import Field, Session, SQLModel, create_engine, select
from starlette.exceptions import HTTPException as StarletteHTTPException

PORT, DATADIR = int(sys.argv[1]), sys.argv[2]
os.makedirs(DATADIR, exist_ok=True)
EDITOR_KEY = os.environ.get("EDITOR_KEY", "")

NAME = re.compile(r"[a-z0-9-]{1,60}")
Title = Annotated[str, StringConstraints(min_length=1, max_length=100)]
Author = Annotated[str, StringConstraints(min_length=1, max_length=50)]
Body = Annotated[str, StringConstraints(max_length=50000)]
Tag = Annotated[str, StringConstraints(pattern=r"^[a-z0-9-]{1,30}$")]

# --- input models (validation); tables are separate


class Input(BaseModel):
    model_config = ConfigDict(strict=True)


class PageIn(Input):
    title: Title
    text: Body
    author: Author
    tags: list[Tag] = Field(default_factory=list, max_length=10)
    version: int | None = None

    @field_validator("version")
    @classmethod
    def not_null(cls, v: int | None) -> int | None:
        if v is None:
            raise ValueError("must not be null")
        return v


class RestoreIn(Input):
    version: int
    author: Author


class LockIn(Input):
    locked: bool


# --- tables

class Page(SQLModel, table=True):
    __tablename__ = "page"
    name: str = Field(primary_key=True)
    title: str
    text: str
    author: str
    version: int
    updated: str
    locked: bool = False
    tags: list[str] = Field(default_factory=list, sa_type=JSON)


class PageVersion(SQLModel, table=True):
    __tablename__ = "pageversion"
    page: str = Field(foreign_key="page.name", ondelete="CASCADE", primary_key=True)
    version: int = Field(primary_key=True)
    title: str
    text: str
    author: str
    tags: list[str] = Field(default_factory=list, sa_type=JSON)
    updated: str


class PageTag(SQLModel, table=True):
    __tablename__ = "pagetag"
    page: str = Field(foreign_key="page.name", ondelete="CASCADE", primary_key=True)
    tag: str = Field(primary_key=True, index=True)


class PageLink(SQLModel, table=True):
    __tablename__ = "pagelink"
    source: str = Field(foreign_key="page.name", ondelete="CASCADE", primary_key=True)
    target: str = Field(primary_key=True, index=True)


# --- helpers

engine = create_engine(f"sqlite:///{DATADIR}/data.db", connect_args={"timeout": 20})


def _regexp(pattern, value):
    return value is not None and re.search(pattern, value) is not None


@event.listens_for(engine, "connect")
def connect(conn, _):
    conn.isolation_level = None                         # we send BEGIN ourselves
    conn.create_function("regexp", 2, _regexp, deterministic=True)
    for pragma in ["journal_mode=WAL", "synchronous=NORMAL", "foreign_keys=ON"]:
        conn.execute("PRAGMA " + pragma)


@event.listens_for(engine, "begin")
def begin(conn):
    conn.exec_driver_sql("BEGIN IMMEDIATE" if conn.get_execution_options().get("write") else "BEGIN")


def session(request: Request):
    """One transaction per request, committed before the answer is sent. Writers queue at their first query."""
    with Session(engine.execution_options(write=request.method != "GET")) as db:
        yield db
        db.commit()


DB = Annotated[Session, Depends(session, scope="function")]


def body_limit(app, limit=1 << 20):
    async def wrapped(scope, receive, send):
        size = 0

        async def counted():
            nonlocal size
            message = await receive()
            size += len(message.get("body", b""))
            if size > limit:
                raise HTTPException(413, "body over 1 MB")
            return message

        await app(scope, counted, send)
    return wrapped


def is_editor(key: str | None) -> bool:
    return bool(EDITOR_KEY) and key is not None and hmac.compare_digest(key.encode(), EDITOR_KEY.encode())


def need_editor(key: str | None) -> None:
    if not is_editor(key):
        raise HTTPException(403, "editor key needed")


def check_name(name: str) -> None:
    if not NAME.fullmatch(name):
        raise HTTPException(400, "name: 1-60 lower-case letters, digits or hyphens")


def find_page(db: Session, name: str) -> Page:
    page = db.get(Page, name)
    if page is None:
        raise HTTPException(404, "unknown page")
    return page


def stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def page_json(p: Page, full: bool = True) -> dict:
    out = {"name": p.name, "title": p.title, "author": p.author, "tags": list(p.tags),
           "version": p.version, "updated": p.updated, "locked": p.locked}
    if full:
        out["text"] = p.text
    return out


LINK = re.compile(r"\[\[([a-z0-9-]{1,60})(?:\|([^\[\]|\n]*))?\]\]")
BOLD = re.compile(r"\*\*(.+?)\*\*")
EXTERNAL = re.compile(r"\[([^\[\]\n]+)\]\((https?://[^\s()<>*]+)\)")


def link_targets(text: str) -> list[str]:
    return sorted({m[1] for m in LINK.finditer(text)})


def inline(line: str) -> str:
    s = escape(line)
    s = BOLD.sub(r"<strong>\1</strong>", s)
    s = LINK.sub(lambda m: f'<a href="/wiki/{m[1]}">{m[2] or m[1]}</a>', s)
    s = EXTERNAL.sub(lambda m: f'<a href="{m[2]}">{m[1]}</a>', s)
    return s


def render_text(text: str) -> str:
    blocks: list[str] = []
    para: list[str] = []

    def flush():
        if para:
            blocks.append("<p>" + "<br>".join(inline(line) for line in para) + "</p>")
            para.clear()

    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if not line.strip():
            flush()
        elif line.startswith("# "):
            flush()
            blocks.append(f"<h2>{inline(line[2:])}</h2>")
        else:
            para.append(line)
    flush()
    return "\n".join(blocks)


def page_html(p: Page) -> str:
    title = escape(p.title)
    tags = ", ".join(escape(t) for t in p.tags) or "none"
    return ('<!doctype html><meta charset="utf-8">'
            f"<title>{title}</title>"
            f"<h1>{title}</h1>"
            f"<p>by {escape(p.author)}, version {p.version}, updated {p.updated}</p>"
            f"<p>tags: {tags}</p>"
            f"{render_text(p.text)}")


def filtered(tag: str, q: str):
    query = select(Page)
    if tag:
        query = query.where(Page.name.in_(select(PageTag.page).where(PageTag.tag == tag)))
    if q:
        pattern = "(?i)" + re.escape(q)
        query = query.where(or_(Page.title.regexp_match(pattern), Page.text.regexp_match(pattern)))
    return query


def sync(db: Session, page: Page) -> None:
    db.execute(delete(PageTag).where(PageTag.page == page.name))
    db.execute(delete(PageLink).where(PageLink.source == page.name))
    db.add_all([PageTag(page=page.name, tag=t) for t in page.tags])
    db.add_all([PageLink(source=page.name, target=t) for t in link_targets(page.text)])


def publish(db: Session, page: Page, title: str, text: str, author: str, tags: list[str]) -> None:
    page.title, page.text, page.author, page.tags = title, text, author, tags
    page.version += 1
    page.updated = stamp()
    db.add(page)
    db.add(PageVersion(page=page.name, version=page.version, title=title, text=text,
                       author=author, tags=list(tags), updated=page.updated))
    db.flush()
    sync(db, page)
    db.flush()


# --- app

app = FastAPI(openapi_url=None, redirect_slashes=False)
app.add_middleware(body_limit)


@app.exception_handler(StarletteHTTPException)
def http_error(request, e):
    return JSONResponse({"error": e.detail}, e.status_code)


@app.exception_handler(RequestValidationError)
def invalid(request, e):
    first = e.errors()[0]
    loc = first.get("loc", ())
    if loc and loc[0] == "path":
        return JSONResponse({"error": "not found"}, 404)
    field = loc[-1] if loc else "body"
    return JSONResponse({"error": f"{field}: {first['msg']}"}, 400)


@app.exception_handler(Exception)
def crash(request, e):
    return JSONResponse({"error": "internal error"}, 500)


@app.get("/health")
def health():
    return {"ok": True}


@app.put("/api/pages/{name}")
def put_page(name: str, d: PageIn, response: Response, db: DB,
             x_editor_key: Annotated[str | None, Header()] = None):
    check_name(name)
    tags = sorted(set(d.tags))
    page = db.get(Page, name)
    if page is None:
        page = Page(name=name, version=0, locked=False, title="", text="", author="", tags=[], updated="")
        response.status_code = 201
    else:
        if page.locked and not is_editor(x_editor_key):
            raise HTTPException(403, "page is locked")
        if d.version != page.version:
            raise HTTPException(409, "not the current version")
    publish(db, page, d.title, d.text, d.author, tags)
    return page_json(page)


@app.get("/api/pages/{name}")
def get_page(name: str, db: DB):
    return page_json(find_page(db, name))


@app.get("/api/pages")
def list_pages(db: DB,
               tag: Annotated[str, Query(pattern=r"^[a-z0-9-]{0,30}$")] = "",
               q: str = "",
               sort: Literal["name", "title", "-version"] = "name",
               limit: Annotated[int, Query(ge=1, le=100)] = 20,
               offset: Annotated[int, Query(ge=0, le=2**63 - 1)] = 0):
    query = filtered(tag, q)
    total = db.exec(select(func.count()).select_from(query.subquery())).one()
    order = {"name": (Page.name,),
             "title": (Page.title, Page.name),
             "-version": (Page.version.desc(), Page.name)}[sort]
    rows = db.exec(query.order_by(*order).offset(offset).limit(limit)).all()
    return {"total": total, "pages": [page_json(p, full=False) for p in rows]}


@app.delete("/api/pages/{name}", status_code=204)
def delete_page(name: str, db: DB, x_editor_key: Annotated[str | None, Header()] = None):
    need_editor(x_editor_key)
    page = find_page(db, name)
    db.execute(delete(PageVersion).where(PageVersion.page == name))
    db.execute(delete(PageTag).where(PageTag.page == name))
    db.execute(delete(PageLink).where(PageLink.source == name))
    db.delete(page)
    return Response(status_code=204)


@app.put("/api/pages/{name}/lock")
def lock_page(name: str, d: LockIn, db: DB, x_editor_key: Annotated[str | None, Header()] = None):
    need_editor(x_editor_key)
    page = find_page(db, name)
    page.locked = d.locked
    return page_json(page)


@app.get("/api/pages/{name}/versions")
def list_versions(name: str, db: DB):
    find_page(db, name)
    rows = db.exec(select(PageVersion).where(PageVersion.page == name)
                   .order_by(PageVersion.version.desc())).all()
    return [{"version": v.version, "title": v.title, "author": v.author, "updated": v.updated} for v in rows]


@app.get("/api/pages/{name}/versions/{version}")
def get_version(name: str, version: Annotated[int, Path(ge=0, lt=2**63)], db: DB):
    v = db.get(PageVersion, (name, version))
    if v is None:
        raise HTTPException(404, "unknown version")
    return {"version": v.version, "title": v.title, "text": v.text, "author": v.author,
            "tags": list(v.tags), "updated": v.updated}


@app.post("/api/pages/{name}/restore")
def restore(name: str, d: RestoreIn, db: DB, x_editor_key: Annotated[str | None, Header()] = None):
    page = find_page(db, name)
    if page.locked and not is_editor(x_editor_key):
        raise HTTPException(403, "page is locked")
    old = db.get(PageVersion, (name, d.version)) if 0 < d.version < 2**63 else None
    if old is None:
        raise HTTPException(404, "unknown version")
    publish(db, page, old.title, old.text, d.author, list(old.tags))
    return page_json(page)


@app.get("/api/pages/{name}/backlinks")
def backlinks(name: str, db: DB):
    rows = db.exec(select(Page.name, Page.title)
                   .join(PageLink, PageLink.source == Page.name)
                   .where(PageLink.target == name)
                   .order_by(Page.name)).all()
    return [{"name": n, "title": t} for n, t in rows]


@app.get("/api/wanted")
def wanted(db: DB):
    count = func.count(PageLink.source)
    rows = db.exec(select(PageLink.target, count)
                   .where(PageLink.target.not_in(select(Page.name)))
                   .group_by(PageLink.target)
                   .order_by(count.desc(), PageLink.target)).all()
    return [{"name": t, "pages": n} for t, n in rows]


@app.get("/api/tags")
def tags(db: DB):
    rows = db.exec(select(PageTag.tag, func.count())
                   .group_by(PageTag.tag)
                   .order_by(func.count().desc(), PageTag.tag)).all()
    return [{"tag": t, "pages": n} for t, n in rows]


CSP = {"Content-Security-Policy": "default-src 'none'"}
NOT_FOUND_HTML = ('<!doctype html><meta charset="utf-8"><title>Not found</title>'
                  "<h1>Not found</h1><p>unknown page</p>")


@app.get("/wiki/{name}", response_class=HTMLResponse)
def wiki_page(name: str, db: DB):
    page = db.get(Page, name)
    if page is None:
        return HTMLResponse(NOT_FOUND_HTML, status_code=404)
    return HTMLResponse(page_html(page), headers=CSP)


@app.get("/wiki", response_class=HTMLResponse)
def wiki_index(db: DB, q: str = ""):
    pages = db.exec(filtered("", q).order_by(Page.name)).all()
    items = "".join(f'<li><a href="/wiki/{p.name}">{escape(p.title)}</a></li>' for p in pages)
    return HTMLResponse(
        '<!doctype html><meta charset="utf-8"><title>Wiki</title><h1>Search</h1>'
        f'<form action="/wiki" method="get"><input name="q" value="{escape(q)}">'
        '<button>Search</button></form>'
        f"<ul>{items}</ul>",
        headers=CSP)


if __name__ == "__main__":
    SQLModel.metadata.create_all(engine)
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
```