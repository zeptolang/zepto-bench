```python
import csv
import hashlib
import hmac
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
from html import escape as hesc
from urllib.parse import urlsplit

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException


class ApiError(Exception):
    def __init__(self, status, msg):
        super().__init__(msg)
        self.status = status
        self.msg = msg


def bad(msg):
    raise ApiError(400, msg)


def forbidden():
    raise ApiError(403, "forbidden")


def not_found(msg="not found"):
    raise ApiError(404, msg)


def conflict(msg):
    raise ApiError(409, msg)


app = FastAPI()
DB_LOCK = threading.RLock()
conn = None  # set in main


def init_db(datadir):
    os.makedirs(datadir, exist_ok=True)
    path = os.path.join(datadir, "events.db")
    c = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=30)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA foreign_keys=ON")
    c.executescript(
        """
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
            email_lc TEXT NOT NULL,
            seats INTEGER NOT NULL,
            note TEXT NOT NULL,
            status TEXT NOT NULL,
            key_hash TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS guests_event ON guests(event_id, id);
        CREATE INDEX IF NOT EXISTS guests_email ON guests(event_id, email_lc);
        """
    )
    return c


@contextmanager
def tx():
    with DB_LOCK:
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        else:
            conn.execute("COMMIT")


# ---------- keys ----------

def digest(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def new_key():
    return secrets.token_urlsafe(24)


def key_matches(presented, stored_hash):
    if not presented:
        return False
    return hmac.compare_digest(digest(presented), stored_hash)


def bearer(request):
    h = request.headers.get("authorization", "")
    if len(h) > 7 and h[:7].lower() == "bearer ":
        return h[7:].strip()
    return ""


def require_host(request, ev):
    if not key_matches(bearer(request), ev["host_hash"]):
        forbidden()


# ---------- validation ----------

def parse_json(raw):
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        bad("invalid JSON")
    if not isinstance(data, dict):
        bad("body must be a JSON object")
    return data


def v_str(d, key, minlen, maxlen, required=False, default=None):
    if key not in d:
        if required:
            bad(f"{key} is required")
        return default
    v = d[key]
    if not isinstance(v, str):
        bad(f"{key} must be a string")
    if not (minlen <= len(v) <= maxlen):
        bad(f"{key} must have {minlen}-{maxlen} characters")
    return v


def v_int(d, key, lo, hi, required=False, default=None):
    if key not in d:
        if required:
            bad(f"{key} is required")
        return default
    v = d[key]
    if isinstance(v, bool) or not isinstance(v, int):
        bad(f"{key} must be an integer")
    if not (lo <= v <= hi):
        bad(f"{key} must be between {lo} and {hi}")
    return v


def v_bool(d, key, default=None):
    if key not in d:
        return default
    v = d[key]
    if not isinstance(v, bool):
        bad(f"{key} must be a boolean")
    return v


STARTS_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}(:[0-9]{2})?")


def v_starts(d, required=False, default=None):
    key = "starts_at"
    if key not in d:
        if required:
            bad("starts_at is required")
        return default
    v = d[key]
    if not isinstance(v, str) or not STARTS_RE.fullmatch(v):
        bad("starts_at must look like 2031-05-20T19:30")
    fmt = "%Y-%m-%dT%H:%M:%S" if len(v) == 19 else "%Y-%m-%dT%H:%M"
    try:
        datetime.strptime(v, fmt)
    except ValueError:
        bad("starts_at is not a valid date and time")
    return v


URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)


def v_website(d, default=None):
    if "website" not in d:
        return default
    v = d["website"]
    if v is None:
        return None
    if not isinstance(v, str) or len(v) > 300 or not URL_RE.fullmatch(v):
        bad("website must be an http:// or https:// address")
    if not urlsplit(v).netloc:
        bad("website must be an http:// or https:// address")
    return v


EMAIL_RE = re.compile(r"[^@\s]+@[^@\s]+")


def v_email(d):
    if "email" not in d:
        bad("email is required")
    v = d["email"]
    if not isinstance(v, str) or len(v) > 100 or not EMAIL_RE.fullmatch(v):
        bad("email is invalid")
    return v


# ---------- views and helpers ----------

def confirmed_seats(c, eid):
    return c.execute(
        "SELECT COALESCE(SUM(seats),0) FROM guests WHERE event_id=? AND status='confirmed'",
        (eid,),
    ).fetchone()[0]


def free_seats(c, eid):
    seats = c.execute("SELECT seats FROM events WHERE id=?", (eid,)).fetchone()[0]
    return seats - confirmed_seats(c, eid)


def event_view(c, row):
    eid = row["id"]
    waiting = c.execute(
        "SELECT COUNT(*) FROM guests WHERE event_id=? AND status='waiting'", (eid,)
    ).fetchone()[0]
    return {
        "id": eid,
        "title": row["title"],
        "description": row["description"],
        "website": row["website"],
        "starts_at": row["starts_at"],
        "seats": row["seats"],
        "listed": bool(row["listed"]),
        "seats_left": row["seats"] - confirmed_seats(c, eid),
        "waiting": waiting,
    }


def guest_view(row):
    return {
        "id": row["id"],
        "name": row["name"],
        "email": row["email"],
        "seats": row["seats"],
        "note": row["note"],
        "status": row["status"],
    }


def load_event(c, eid):
    row = c.execute("SELECT * FROM events WHERE id=?", (eid,)).fetchone()
    if row is None:
        not_found("event not found")
    return row


def parse_gid(s):
    try:
        return int(s)
    except (TypeError, ValueError):
        return None


def load_guest(c, eid, gid):
    if gid is None:
        return None
    return c.execute(
        "SELECT * FROM guests WHERE id=? AND event_id=?", (gid, eid)
    ).fetchone()


def authz_guest(request, c, ev, gid):
    k = bearer(request)
    if not k:
        forbidden()
    g = load_guest(c, ev["id"], gid)
    if key_matches(k, ev["host_hash"]):
        if g is None:
            not_found("guest not found")
        return g
    if g is None or not key_matches(k, g["key_hash"]):
        forbidden()
    return g


def promote(c, eid):
    left = free_seats(c, eid)
    waiting = c.execute(
        "SELECT id, seats FROM guests WHERE event_id=? AND status='waiting' ORDER BY id",
        (eid,),
    ).fetchall()
    for w in waiting:
        if w["seats"] <= left:
            c.execute("UPDATE guests SET status='confirmed' WHERE id=?", (w["id"],))
            left -= w["seats"]


# ---------- error handlers ----------

@app.exception_handler(ApiError)
async def _api_error_handler(request, exc):
    return JSONResponse({"error": exc.msg}, status_code=exc.status)


@app.exception_handler(StarletteHTTPException)
async def _http_error_handler(request, exc):
    return JSONResponse({"error": str(exc.detail)}, status_code=exc.status_code)


# ---------- health ----------

@app.get("/health")
async def health():
    return JSONResponse({"status": "ok"})


# ---------- events ----------

@app.post("/events")
async def create_event(request: Request):
    raw = await request.body()
    d = parse_json(raw)
    title = v_str(d, "title", 1, 100, required=True)
    description = v_str(d, "description", 0, 2000, default="")
    website = v_website(d)
    starts_at = v_starts(d, required=True)
    seats = v_int(d, "seats", 1, 1000, required=True)
    listed = v_bool(d, "listed", default=True)
    eid = uuid.uuid4().hex
    host_key = new_key()
    with tx() as c:
        c.execute(
            "INSERT INTO events (id,title,description,website,starts_at,seats,listed,host_hash)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (eid, title, description, website, starts_at, seats, int(listed), digest(host_key)),
        )
        row = load_event(c, eid)
        view = event_view(c, row)
    view["host_key"] = host_key
    return JSONResponse(view, status_code=201)


@app.get("/events")
async def list_events(request: Request):
    qp = request.query_params
    sort = qp.get("sort", "starts_at")
    if sort not in ("starts_at", "title"):
        bad("sort must be starts_at or title")
    q = qp.get("q")
    needle = q.lower() if q is not None else None
    with DB_LOCK:
        rows = conn.execute("SELECT * FROM events WHERE listed=1").fetchall()
        views = []
        for r in rows:
            if needle is not None and needle not in r["title"].lower():
                continue
            views.append(event_view(conn, r))
    if sort == "title":
        views.sort(key=lambda v: (v["title"].lower(), v["id"]))
    else:
        views.sort(key=lambda v: (v["starts_at"], v["id"]))
    return JSONResponse(views)


@app.get("/events/{eid}")
async def get_event(eid: str):
    with DB_LOCK:
        row = load_event(conn, eid)
        view = event_view(conn, row)
    return JSONResponse(view)


@app.patch("/events/{eid}")
async def patch_event(eid: str, request: Request):
    raw = await request.body()
    with tx() as c:
        ev = load_event(c, eid)
        require_host(request, ev)
        d = parse_json(raw)
        title = v_str(d, "title", 1, 100, default=ev["title"])
        description = v_str(d, "description", 0, 2000, default=ev["description"])
        website = v_website(d, default=ev["website"])
        starts_at = v_starts(d, default=ev["starts_at"])
        seats = v_int(d, "seats", 1, 1000, default=ev["seats"])
        listed = v_bool(d, "listed", default=bool(ev["listed"]))
        if seats < confirmed_seats(c, eid):
            conflict("fewer seats than confirmed guests")
        c.execute(
            "UPDATE events SET title=?, description=?, website=?, starts_at=?, seats=?, listed=?"
            " WHERE id=?",
            (title, description, website, starts_at, seats, int(listed), eid),
        )
        promote(c, eid)
        row = load_event(c, eid)
        view = event_view(c, row)
    return JSONResponse(view)


@app.delete("/events/{eid}")
async def delete_event(eid: str, request: Request):
    with tx() as c:
        ev = load_event(c, eid)
        require_host(request, ev)
        c.execute("DELETE FROM guests WHERE event_id=?", (eid,))
        c.execute("DELETE FROM events WHERE id=?", (eid,))
    return Response(status_code=204)


# ---------- guests ----------

@app.post("/events/{eid}/guests")
async def create_guest(eid: str, request: Request):
    raw = await request.body()
    with tx() as c:
        ev = load_event(c, eid)
        d = parse_json(raw)
        name = v_str(d, "name", 1, 60, required=True)
        email = v_email(d)
        seats = v_int(d, "seats", 1, 5, default=1)
        note = v_str(d, "note", 0, 300, default="")
        lc = email.lower()
        dup = c.execute(
            "SELECT 1 FROM guests WHERE event_id=? AND email_lc=?", (eid, lc)
        ).fetchone()
        if dup is not None:
            conflict("this email has already signed up")
        status = "confirmed" if seats <= free_seats(c, eid) else "waiting"
        gkey = new_key()
        cur = c.execute(
            "INSERT INTO guests (event_id,name,email,email_lc,seats,note,status,key_hash)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (eid, name, email, lc, seats, note, status, digest(gkey)),
        )
        row = load_guest(c, eid, cur.lastrowid)
        view = guest_view(row)
    view["guest_key"] = gkey
    return JSONResponse(view, status_code=201)


@app.get("/events/{eid}/guests")
async def list_guests(eid: str, request: Request):
    with DB_LOCK:
        ev = load_event(conn, eid)
        require_host(request, ev)
        rows = conn.execute(
            "SELECT * FROM guests WHERE event_id=? ORDER BY id", (eid,)
        ).fetchall()
        views = [guest_view(r) for r in rows]
    return JSONResponse(views)


@app.get("/events/{eid}/guests.csv")
async def guests_csv(eid: str, request: Request):
    with DB_LOCK:
        ev = load_event(conn, eid)
        require_host(request, ev)
        rows = conn.execute(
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
async def get_guest(eid: str, gid: str, request: Request):
    with DB_LOCK:
        ev = load_event(conn, eid)
        g = authz_guest(request, conn, ev, parse_gid(gid))
        view = guest_view(g)
    return JSONResponse(view)


@app.patch("/events/{eid}/guests/{gid}")
async def patch_guest(eid: str, gid: str, request: Request):
    raw = await request.body()
    with tx() as c:
        ev = load_event(c, eid)
        g = authz_guest(request, c, ev, parse_gid(gid))
        d = parse_json(raw)
        name = v_str(d, "name", 1, 60, default=g["name"])
        seats = v_int(d, "seats", 1, 5, default=g["seats"])
        note = v_str(d, "note", 0, 300, default=g["note"])
        if g["status"] == "confirmed":
            delta = seats - g["seats"]
            if delta > 0 and delta > free_seats(c, eid):
                conflict("not enough seats left")
        c.execute(
            "UPDATE guests SET name=?, seats=?, note=? WHERE id=?",
            (name, seats, note, g["id"]),
        )
        promote(c, eid)
        row = load_guest(c, eid, g["id"])
        view = guest_view(row)
    return JSONResponse(view)


@app.delete("/events/{eid}/guests/{gid}")
async def delete_guest(eid: str, gid: str, request: Request):
    with tx() as c:
        ev = load_event(c, eid)
        g = authz_guest(request, c, ev, parse_gid(gid))
        c.execute("DELETE FROM guests WHERE id=?", (g["id"],))
        promote(c, eid)
    return Response(status_code=204)


# ---------- public page ----------

def render_page(view, names):
    title = hesc(view["title"])
    description = hesc(view["description"])
    website_html = ""
    if view["website"]:
        w = hesc(view["website"], quote=True)
        website_html = f'<p>Website: <a href="{w}" rel="noopener noreferrer">{w}</a></p>'
    items = "".join(f"<li>{hesc(n)}</li>" for n in names)
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
body {{ font-family: sans-serif; max-width: 42em; margin: 2em auto; padding: 0 1em; }}
.description {{ white-space: pre-wrap; }}
</style>
</head>
<body>
<h1>{title}</h1>
<div class="description">{description}</div>
{website_html}
<p>Starts: {hesc(view["starts_at"])}</p>
<p>Seats left: {view["seats_left"]}</p>
<h2>Guests</h2>
<ul>{items}</ul>
</body>
</html>
"""


@app.get("/e/{eid}")
async def event_page(eid: str):
    with DB_LOCK:
        ev = load_event(conn, eid)
        view = event_view(conn, ev)
        names = [
            r["name"]
            for r in conn.execute(
                "SELECT name FROM guests WHERE event_id=? AND status='confirmed' ORDER BY id",
                (eid,),
            ).fetchall()
        ]
    return HTMLResponse(render_page(view, names))


if __name__ == "__main__":
    port = int(sys.argv[1])
    datadir = sys.argv[2]
    conn = init_db(datadir)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
```