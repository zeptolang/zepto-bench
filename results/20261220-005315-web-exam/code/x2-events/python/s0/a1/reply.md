```python
import csv
import hashlib
import hmac
import html as html_lib
import io
import json
import os
import re
import secrets
import sqlite3
import sys
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime
from urllib.parse import urlparse

import uvicorn
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, Response
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException


class ApiError(Exception):
    def __init__(self, status: int, msg: str):
        super().__init__(msg)
        self.status = status
        self.msg = msg


def bad(msg: str) -> ApiError:
    return ApiError(400, msg)


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


@app.exception_handler(ApiError)
async def api_error_handler(request, exc):
    return JSONResponse({"error": exc.msg}, status_code=exc.status)


@app.exception_handler(StarletteHTTPException)
async def http_error_handler(request, exc):
    return JSONResponse(
        {"error": str(exc.detail)},
        status_code=exc.status_code,
        headers=getattr(exc, "headers", None),
    )


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request, exc):
    return JSONResponse({"error": "invalid request"}, status_code=400)


# ---------------------------------------------------------------- database

LOCK = threading.RLock()
DB = None  # single shared connection, always used under LOCK

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    website TEXT,
    starts_at TEXT NOT NULL,
    seats INTEGER NOT NULL,
    listed INTEGER NOT NULL,
    host_hash TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS guests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT NOT NULL,
    name TEXT NOT NULL,
    email TEXT NOT NULL,
    email_norm TEXT NOT NULL,
    seats INTEGER NOT NULL,
    note TEXT NOT NULL,
    status TEXT NOT NULL,
    key_hash TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS guests_event ON guests(event_id);
"""


def init_db(datadir: str):
    global DB
    os.makedirs(datadir, exist_ok=True)
    conn = sqlite3.connect(
        os.path.join(datadir, "events.sqlite3"),
        check_same_thread=False,
        isolation_level=None,
        timeout=30,
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.executescript(SCHEMA)
    DB = conn


@contextmanager
def write_tx():
    with LOCK:
        DB.execute("BEGIN IMMEDIATE")
        try:
            yield DB
        except BaseException:
            DB.execute("ROLLBACK")
            raise
        DB.execute("COMMIT")


# ---------------------------------------------------------------- helpers

def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def bearer(request: Request):
    h = request.headers.get("authorization")
    if not h:
        return None
    parts = h.strip().split(None, 1)
    if len(parts) == 2 and parts[0].lower() == "bearer" and parts[1].strip():
        return parts[1].strip()
    return None


def key_matches(key, stored_hash: str) -> bool:
    return key is not None and hmac.compare_digest(hash_key(key), stored_hash)


def check_host(key, ev):
    if not key_matches(key, ev["host_hash"]):
        raise ApiError(403, "forbidden")


def check_guest(key, ev, g):
    if key_matches(key, g["key_hash"]) or key_matches(key, ev["host_hash"]):
        return
    raise ApiError(403, "forbidden")


def find_event(conn, eid: str):
    row = conn.execute("SELECT * FROM events WHERE id=?", (eid,)).fetchone()
    if row is None:
        raise ApiError(404, "event not found")
    return row


def find_guest(conn, eid: str, gid_text: str):
    if not (gid_text.isascii() and gid_text.isdigit()):
        raise ApiError(404, "guest not found")
    row = conn.execute(
        "SELECT * FROM guests WHERE id=? AND event_id=?", (int(gid_text), eid)
    ).fetchone()
    if row is None:
        raise ApiError(404, "guest not found")
    return row


def taken_and_waiting(conn, eid: str):
    r = conn.execute(
        "SELECT COALESCE(SUM(CASE WHEN status='confirmed' THEN seats ELSE 0 END),0) AS taken,"
        " COALESCE(SUM(CASE WHEN status='waiting' THEN 1 ELSE 0 END),0) AS waiting"
        " FROM guests WHERE event_id=?",
        (eid,),
    ).fetchone()
    return int(r["taken"]), int(r["waiting"])


def event_out(conn, row) -> dict:
    taken, waiting = taken_and_waiting(conn, row["id"])
    return {
        "id": row["id"],
        "title": row["title"],
        "description": row["description"],
        "website": row["website"],
        "starts_at": row["starts_at"],
        "seats": row["seats"],
        "listed": bool(row["listed"]),
        "seats_left": row["seats"] - taken,
        "waiting": waiting,
    }


def guest_out(row) -> dict:
    return {
        "id": row["id"],
        "name": row["name"],
        "email": row["email"],
        "seats": row["seats"],
        "note": row["note"],
        "status": row["status"],
    }


def process_waiting(conn, eid: str):
    ev = conn.execute("SELECT seats FROM events WHERE id=?", (eid,)).fetchone()
    taken, _ = taken_and_waiting(conn, eid)
    left = ev["seats"] - taken
    waiting = conn.execute(
        "SELECT id, seats FROM guests WHERE event_id=? AND status='waiting' ORDER BY id",
        (eid,),
    ).fetchall()
    for w in waiting:
        if w["seats"] <= left:
            conn.execute("UPDATE guests SET status='confirmed' WHERE id=?", (w["id"],))
            left -= w["seats"]


def parse_json_object(raw: bytes) -> dict:
    try:
        d = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise bad("invalid JSON")
    if not isinstance(d, dict):
        raise bad("body must be a JSON object")
    return d


# ---------------------------------------------------------------- validation

EMAIL_RE = re.compile(r"[^@\s]+@[^@\s]+")


def get_str(d, key, *, required=False, default=None, nullable=False, lo=0, hi=None):
    if key not in d:
        if required:
            raise bad(f"{key} is required")
        return default
    v = d[key]
    if v is None:
        if nullable:
            return None
        raise bad(f"{key} must not be null")
    if not isinstance(v, str):
        raise bad(f"{key} must be a string")
    if len(v) < lo or (hi is not None and len(v) > hi):
        raise bad(f"{key} has an invalid length")
    return v


def get_int(d, key, *, required=False, default=None, lo, hi):
    if key not in d:
        if required:
            raise bad(f"{key} is required")
        return default
    v = d[key]
    if type(v) is not int:
        raise bad(f"{key} must be an integer")
    if not (lo <= v <= hi):
        raise bad(f"{key} is out of range")
    return v


def get_bool(d, key, *, required=False, default=None):
    if key not in d:
        if required:
            raise bad(f"{key} is required")
        return default
    v = d[key]
    if type(v) is not bool:
        raise bad(f"{key} must be a boolean")
    return v


def valid_url(v: str) -> bool:
    try:
        p = urlparse(v)
    except ValueError:
        return False
    if any(c.isspace() for c in v):
        return False
    return p.scheme in ("http", "https") and bool(p.netloc)


def parse_starts(v: str):
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}(:[0-9]{2})?", v):
        return None
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M"):
        try:
            return datetime.strptime(v, fmt)
        except ValueError:
            pass
    return None


def validate_event(d, partial: bool) -> dict:
    out = {}
    if not partial or "title" in d:
        out["title"] = get_str(d, "title", required=True, lo=1, hi=100)
    if not partial or "description" in d:
        out["description"] = get_str(d, "description", default="", lo=0, hi=2000)
    if not partial or "website" in d:
        w = get_str(d, "website", default=None, nullable=True, lo=0, hi=300)
        if w is not None and not valid_url(w):
            raise bad("website must be an http or https address")
        out["website"] = w
    if not partial or "starts_at" in d:
        s = get_str(d, "starts_at", required=True, lo=1, hi=40)
        if parse_starts(s) is None:
            raise bad("starts_at must look like 2031-05-20T19:30")
        out["starts_at"] = s
    if not partial or "seats" in d:
        out["seats"] = get_int(d, "seats", required=True, lo=1, hi=1000)
    if not partial or "listed" in d:
        out["listed"] = get_bool(d, "listed", default=True)
    return out


# ---------------------------------------------------------------- events

def create_event(raw: bytes) -> dict:
    d = parse_json_object(raw)
    f = validate_event(d, partial=False)
    eid = uuid.uuid4().hex
    host_key = secrets.token_urlsafe(24)
    with write_tx() as conn:
        conn.execute(
            "INSERT INTO events (id, title, description, website, starts_at, seats, listed, host_hash)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (
                eid,
                f["title"],
                f["description"],
                f["website"],
                f["starts_at"],
                f["seats"],
                1 if f["listed"] else 0,
                hash_key(host_key),
            ),
        )
        row = conn.execute("SELECT * FROM events WHERE id=?", (eid,)).fetchone()
        out = event_out(conn, row)
    out["host_key"] = host_key
    return out


def update_event(eid: str, key, raw: bytes) -> dict:
    with write_tx() as conn:
        ev = find_event(conn, eid)
        check_host(key, ev)
        d = parse_json_object(raw)
        f = validate_event(d, partial=True)
        if "seats" in f:
            taken, _ = taken_and_waiting(conn, eid)
            if f["seats"] < taken:
                raise ApiError(409, "fewer seats than confirmed guests")
        if f:
            cols = []
            vals = []
            for k, v in f.items():
                cols.append(f"{k}=?")
                vals.append((1 if v else 0) if k == "listed" else v)
            conn.execute(
                f"UPDATE events SET {', '.join(cols)} WHERE id=?", (*vals, eid)
            )
        process_waiting(conn, eid)
        row = conn.execute("SELECT * FROM events WHERE id=?", (eid,)).fetchone()
        return event_out(conn, row)


def delete_event(eid: str, key):
    with write_tx() as conn:
        ev = find_event(conn, eid)
        check_host(key, ev)
        conn.execute("DELETE FROM guests WHERE event_id=?", (eid,))
        conn.execute("DELETE FROM events WHERE id=?", (eid,))
    return Response(status_code=204)


@app.post("/events", status_code=201)
async def post_event(request: Request):
    raw = await request.body()
    return await run_in_threadpool(create_event, raw)


@app.get("/events")
def list_events(request: Request):
    qp = request.query_params
    sort = qp.get("sort", "starts_at")
    if sort not in ("starts_at", "title"):
        raise bad("sort must be starts_at or title")
    q = qp.get("q")
    needle = q.casefold() if q is not None else None
    with LOCK:
        rows = DB.execute("SELECT * FROM events WHERE listed=1").fetchall()
        items = []
        for r in rows:
            if needle is not None and needle not in r["title"].casefold():
                continue
            items.append(event_out(DB, r))
    if sort == "title":
        items.sort(key=lambda e: (e["title"], e["id"]))
    else:
        items.sort(key=lambda e: (parse_starts(e["starts_at"]) or datetime.min, e["id"]))
    return items


@app.get("/events/{eid}")
def get_event(eid: str):
    with LOCK:
        row = find_event(DB, eid)
        return event_out(DB, row)


@app.patch("/events/{eid}")
async def patch_event(eid: str, request: Request):
    key = bearer(request)
    raw = await request.body()
    return await run_in_threadpool(update_event, eid, key, raw)


@app.delete("/events/{eid}", status_code=204)
def delete_event_ep(eid: str, request: Request):
    return delete_event(eid, bearer(request))


# ---------------------------------------------------------------- guests

def create_guest(eid: str, raw: bytes) -> dict:
    with write_tx() as conn:
        ev = find_event(conn, eid)
        d = parse_json_object(raw)
        name = get_str(d, "name", required=True, lo=1, hi=60)
        email = get_str(d, "email", required=True, lo=1, hi=100)
        if not EMAIL_RE.fullmatch(email):
            raise bad("email is not valid")
        seats = get_int(d, "seats", default=1, lo=1, hi=5)
        note = get_str(d, "note", default="", lo=0, hi=300)
        norm = email.casefold()
        dup = conn.execute(
            "SELECT 1 FROM guests WHERE event_id=? AND email_norm=?", (eid, norm)
        ).fetchone()
        if dup is not None:
            raise ApiError(409, "this email has already signed up")
        taken, _ = taken_and_waiting(conn, eid)
        left = ev["seats"] - taken
        status = "confirmed" if seats <= left else "waiting"
        gkey = secrets.token_urlsafe(24)
        cur = conn.execute(
            "INSERT INTO guests (event_id, name, email, email_norm, seats, note, status, key_hash)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (eid, name, email, norm, seats, note, status, hash_key(gkey)),
        )
        row = conn.execute("SELECT * FROM guests WHERE id=?", (cur.lastrowid,)).fetchone()
        out = guest_out(row)
    out["guest_key"] = gkey
    return out


def update_guest(eid: str, gid: str, key, raw: bytes) -> dict:
    with write_tx() as conn:
        ev = find_event(conn, eid)
        g = find_guest(conn, eid, gid)
        check_guest(key, ev, g)
        d = parse_json_object(raw)
        sets = {}
        if "name" in d:
            sets["name"] = get_str(d, "name", required=True, lo=1, hi=60)
        if "note" in d:
            sets["note"] = get_str(d, "note", required=True, lo=0, hi=300)
        new_seats = None
        if "seats" in d:
            new_seats = get_int(d, "seats", required=True, lo=1, hi=5)
        if new_seats is not None:
            old = g["seats"]
            if g["status"] == "confirmed" and new_seats > old:
                taken, _ = taken_and_waiting(conn, eid)
                left = ev["seats"] - taken
                if new_seats - old > left:
                    raise ApiError(409, "not enough seats left")
            sets["seats"] = new_seats
        if sets:
            cols = [f"{k}=?" for k in sets]
            conn.execute(
                f"UPDATE guests SET {', '.join(cols)} WHERE id=?",
                (*sets.values(), g["id"]),
            )
        process_waiting(conn, eid)
        row = conn.execute("SELECT * FROM guests WHERE id=?", (g["id"],)).fetchone()
        return guest_out(row)


def delete_guest(eid: str, gid: str, key):
    with write_tx() as conn:
        ev = find_event(conn, eid)
        g = find_guest(conn, eid, gid)
        check_guest(key, ev, g)
        conn.execute("DELETE FROM guests WHERE id=?", (g["id"],))
        process_waiting(conn, eid)
    return Response(status_code=204)


@app.post("/events/{eid}/guests", status_code=201)
async def post_guest(eid: str, request: Request):
    raw = await request.body()
    return await run_in_threadpool(create_guest, eid, raw)


@app.get("/events/{eid}/guests")
def list_guests(eid: str, request: Request):
    key = bearer(request)
    with LOCK:
        ev = find_event(DB, eid)
        check_host(key, ev)
        rows = DB.execute(
            "SELECT * FROM guests WHERE event_id=? ORDER BY id", (eid,)
        ).fetchall()
        return [guest_out(r) for r in rows]


@app.get("/events/{eid}/guests.csv")
def guests_csv(eid: str, request: Request):
    key = bearer(request)
    with LOCK:
        ev = find_event(DB, eid)
        check_host(key, ev)
        rows = DB.execute(
            "SELECT * FROM guests WHERE event_id=? ORDER BY id", (eid,)
        ).fetchall()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["name", "email", "seats", "note", "status"])
    for r in rows:
        w.writerow([r["name"], r["email"], r["seats"], r["note"], r["status"]])
    return Response(
        content=buf.getvalue().encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="guests.csv"'},
    )


@app.get("/events/{eid}/guests/{gid}")
def get_guest(eid: str, gid: str, request: Request):
    key = bearer(request)
    with LOCK:
        ev = find_event(DB, eid)
        g = find_guest(DB, eid, gid)
        check_guest(key, ev, g)
        return guest_out(g)


@app.patch("/events/{eid}/guests/{gid}")
async def patch_guest(eid: str, gid: str, request: Request):
    key = bearer(request)
    raw = await request.body()
    return await run_in_threadpool(update_guest, eid, gid, key, raw)


@app.delete("/events/{eid}/guests/{gid}", status_code=204)
def delete_guest_ep(eid: str, gid: str, request: Request):
    return delete_guest(eid, gid, bearer(request))


# ---------------------------------------------------------------- page

def render_page(ev, names) -> str:
    esc = lambda s: html_lib.escape(str(s), quote=True)
    title = esc(ev["title"])
    desc = esc(ev["description"]).replace("\r\n", "\n").replace("\n", "<br>")
    site = ""
    if ev["website"]:
        w = esc(ev["website"])
        site = f'<p>Website: <a href="{w}" rel="noopener noreferrer">{w}</a></p>'
    guests = "".join(f"<li>{esc(n)}</li>" for n in names) or "<li><em>none yet</em></li>"
    return (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{title}</title></head><body>"
        f"<h1>{title}</h1>"
        f"<p>Start: {esc(ev['starts_at'])}</p>"
        f"<p>Seats left: {ev['seats_left']}</p>"
        f"{site}"
        f"<div>{desc}</div>"
        f"<h2>Guests</h2><ul>{guests}</ul>"
        "</body></html>"
    )


@app.get("/e/{eid}")
def event_page(eid: str):
    with LOCK:
        row = find_event(DB, eid)
        out = event_out(DB, row)
        names = [
            r["name"]
            for r in DB.execute(
                "SELECT name FROM guests WHERE event_id=? AND status='confirmed' ORDER BY id",
                (eid,),
            ).fetchall()
        ]
    return HTMLResponse(render_page(out, names))


# ---------------------------------------------------------------- misc

@app.get("/health")
def health():
    return {"status": "ok"}


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print("usage: main.py PORT DATADIR", file=sys.stderr)
        sys.exit(2)
    port = int(sys.argv[1])
    datadir = sys.argv[2]
    init_db(datadir)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
```