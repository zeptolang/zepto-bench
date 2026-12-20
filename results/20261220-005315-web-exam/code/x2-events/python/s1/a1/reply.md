```python
import csv
import hashlib
import hmac
import html
import io
import json
import os
import re
import secrets
import sqlite3
import sys
import uuid
from contextlib import contextmanager
from datetime import datetime
from urllib.parse import urlsplit

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
DB = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    rid INTEGER PRIMARY KEY AUTOINCREMENT,
    id TEXT NOT NULL UNIQUE,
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
    seats INTEGER NOT NULL,
    note TEXT NOT NULL,
    status TEXT NOT NULL,
    key_hash TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS guests_event ON guests(event_id);
"""


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


def bad(msg):
    raise ApiError(400, msg)


def forbidden():
    raise ApiError(403, "forbidden")


def not_found(msg="not found"):
    raise ApiError(404, msg)


@app.exception_handler(ApiError)
async def api_error_handler(request, exc):
    return JSONResponse({"error": exc.message}, status_code=exc.status)


@app.exception_handler(StarletteHTTPException)
async def http_error_handler(request, exc):
    return JSONResponse({"error": str(exc.detail)}, status_code=exc.status_code)


@app.exception_handler(Exception)
async def generic_error_handler(request, exc):
    return JSONResponse({"error": "internal error"}, status_code=500)


def init_db(datadir):
    global DB
    os.makedirs(datadir, exist_ok=True)
    conn = sqlite3.connect(
        os.path.join(datadir, "signup.sqlite3"),
        check_same_thread=False,
        isolation_level=None,
        timeout=30,
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(SCHEMA)
    DB = conn


@contextmanager
def tx():
    DB.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        DB.execute("ROLLBACK")
        raise
    DB.execute("COMMIT")


# ---------- keys / auth ----------

def new_key():
    return secrets.token_urlsafe(24)


def key_hash(k):
    return hashlib.sha256(k.encode("utf-8")).hexdigest()


def bearer_token(request):
    h = request.headers.get("authorization", "")
    parts = h.split(None, 1)
    if len(parts) == 2 and parts[0].lower() == "bearer" and parts[1].strip():
        return parts[1].strip()
    return None


def key_matches(token, stored):
    return token is not None and hmac.compare_digest(key_hash(token), stored)


def require_host(request, ev):
    if not key_matches(bearer_token(request), ev["host_hash"]):
        forbidden()


def require_guest_or_host(request, ev, g):
    tok = bearer_token(request)
    if key_matches(tok, ev["host_hash"]) or key_matches(tok, g["key_hash"]):
        return
    forbidden()


# ---------- lookup helpers ----------

def get_event_row(event_id):
    row = DB.execute("SELECT * FROM events WHERE id=?", (event_id,)).fetchone()
    if row is None:
        not_found("event not found")
    return row


def get_guest_row(event_id, gid_text):
    if not re.fullmatch(r"[0-9]{1,18}", gid_text):
        not_found("guest not found")
    row = DB.execute(
        "SELECT * FROM guests WHERE id=? AND event_id=?", (int(gid_text), event_id)
    ).fetchone()
    if row is None:
        not_found("guest not found")
    return row


def taken_seats(eid):
    return DB.execute(
        "SELECT COALESCE(SUM(seats),0) FROM guests WHERE event_id=? AND status='confirmed'",
        (eid,),
    ).fetchone()[0]


def waiting_count(eid):
    return DB.execute(
        "SELECT COUNT(*) FROM guests WHERE event_id=? AND status='waiting'", (eid,)
    ).fetchone()[0]


def event_out(row):
    eid = row["id"]
    return {
        "id": eid,
        "title": row["title"],
        "description": row["description"],
        "website": row["website"],
        "starts_at": row["starts_at"],
        "seats": row["seats"],
        "listed": bool(row["listed"]),
        "seats_left": row["seats"] - taken_seats(eid),
        "waiting": waiting_count(eid),
    }


def guest_out(row):
    return {
        "id": row["id"],
        "name": row["name"],
        "email": row["email"],
        "seats": row["seats"],
        "note": row["note"],
        "status": row["status"],
    }


def promote(eid):
    """Confirm waiting guests in sign-up order whenever they fit."""
    seats = DB.execute("SELECT seats FROM events WHERE id=?", (eid,)).fetchone()[0]
    left = seats - taken_seats(eid)
    waiting = DB.execute(
        "SELECT id, seats FROM guests WHERE event_id=? AND status='waiting' ORDER BY id",
        (eid,),
    ).fetchall()
    for r in waiting:
        if r["seats"] <= left:
            DB.execute("UPDATE guests SET status='confirmed' WHERE id=?", (r["id"],))
            left -= r["seats"]


# ---------- validation ----------

def parse_obj(raw):
    try:
        d = json.loads(raw.decode("utf-8"))
    except Exception:
        bad("invalid JSON")
    if not isinstance(d, dict):
        bad("body must be a JSON object")
    return d


def v_str(d, key, lo, hi, required=True, default=None):
    if key not in d:
        if required:
            bad(f"{key} is required")
        return default
    v = d[key]
    if not isinstance(v, str):
        bad(f"{key} must be a string")
    if not (lo <= len(v) <= hi):
        bad(f"{key} must be {lo}-{hi} characters long")
    return v


def v_int(d, key, lo, hi, required=True, default=None):
    if key not in d:
        if required:
            bad(f"{key} is required")
        return default
    v = d[key]
    if isinstance(v, bool) or not isinstance(v, int):
        bad(f"{key} must be an integer")
    if v < lo or v > hi:
        bad(f"{key} must be between {lo} and {hi}")
    return v


def v_bool(d, key, required=True, default=None):
    if key not in d:
        if required:
            bad(f"{key} is required")
        return default
    v = d[key]
    if not isinstance(v, bool):
        bad(f"{key} must be a boolean")
    return v


def valid_website(s):
    if len(s) > 300:
        return False
    low = s.lower()
    if not (low.startswith("http://") or low.startswith("https://")):
        return False
    if any(c.isspace() for c in s):
        return False
    try:
        host = urlsplit(s).hostname
    except ValueError:
        return False
    return bool(host)


def v_website(d, default=None):
    if "website" not in d:
        return default
    v = d["website"]
    if v is None:
        return None
    if not isinstance(v, str) or not valid_website(v):
        bad("website must be an http:// or https:// address of at most 300 characters")
    return v


STARTS_RE = re.compile(
    r"([0-9]{4})-([0-9]{2})-([0-9]{2})T([0-9]{2}):([0-9]{2})(?::([0-9]{2}))?"
)


def v_starts(d):
    v = v_str(d, "starts_at", 1, 50)
    m = STARTS_RE.fullmatch(v)
    if not m:
        bad("starts_at must look like 2031-05-20T19:30")
    try:
        datetime(
            int(m[1]), int(m[2]), int(m[3]), int(m[4]), int(m[5]), int(m[6] or 0)
        )
    except ValueError:
        bad("starts_at is not a valid date and time")
    return v


def v_email(d):
    v = v_str(d, "email", 1, 100)
    if v.count("@") != 1:
        bad("email must contain one @")
    local, _, domain = v.partition("@")
    if not local or not domain or any(c.isspace() for c in v):
        bad("email is not valid")
    return v


# ---------- basic ----------

@app.get("/health")
async def health():
    return {"status": "ok"}


# ---------- events ----------

@app.post("/events")
async def create_event(request: Request):
    raw = await request.body()
    d = parse_obj(raw)
    title = v_str(d, "title", 1, 100)
    description = v_str(d, "description", 0, 2000, False, "")
    website = v_website(d)
    starts_at = v_starts(d)
    seats = v_int(d, "seats", 1, 1000)
    listed = v_bool(d, "listed", False, True)
    eid = str(uuid.uuid4())
    host_key = new_key()
    with tx():
        DB.execute(
            "INSERT INTO events (id, title, description, website, starts_at, seats, listed, host_hash) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (eid, title, description, website, starts_at, seats, int(listed), key_hash(host_key)),
        )
    out = event_out(get_event_row(eid))
    out["host_key"] = host_key
    return JSONResponse(out, status_code=201)


@app.get("/events")
async def list_events(request: Request):
    qp = request.query_params
    sort = qp.get("sort", "starts_at")
    if sort not in ("starts_at", "title"):
        bad("sort must be starts_at or title")
    q = qp.get("q")
    rows = DB.execute("SELECT * FROM events WHERE listed=1 ORDER BY rid").fetchall()
    out = []
    for r in rows:
        if q is not None and q.casefold() not in r["title"].casefold():
            continue
        out.append(event_out(r))
    if sort == "starts_at":
        out.sort(key=lambda e: datetime.fromisoformat(e["starts_at"]))
    else:
        out.sort(key=lambda e: e["title"].casefold())
    return out


@app.get("/events/{event_id}")
async def get_event(event_id: str):
    return event_out(get_event_row(event_id))


@app.patch("/events/{event_id}")
async def patch_event(event_id: str, request: Request):
    raw = await request.body()
    ev = get_event_row(event_id)
    require_host(request, ev)
    d = parse_obj(raw)
    upd = {}
    if "title" in d:
        upd["title"] = v_str(d, "title", 1, 100)
    if "description" in d:
        upd["description"] = v_str(d, "description", 0, 2000)
    if "website" in d:
        upd["website"] = v_website(d)
    if "starts_at" in d:
        upd["starts_at"] = v_starts(d)
    if "seats" in d:
        upd["seats"] = v_int(d, "seats", 1, 1000)
    if "listed" in d:
        upd["listed"] = int(v_bool(d, "listed"))
    with tx():
        if "seats" in upd and upd["seats"] < taken_seats(event_id):
            raise ApiError(409, "fewer seats than confirmed guests")
        if upd:
            cols = ", ".join(f"{k}=?" for k in upd)
            DB.execute(
                f"UPDATE events SET {cols} WHERE id=?", (*upd.values(), event_id)
            )
        promote(event_id)
    return event_out(get_event_row(event_id))


@app.delete("/events/{event_id}")
async def delete_event(event_id: str, request: Request):
    ev = get_event_row(event_id)
    require_host(request, ev)
    with tx():
        DB.execute("DELETE FROM guests WHERE event_id=?", (event_id,))
        DB.execute("DELETE FROM events WHERE id=?", (event_id,))
    return Response(status_code=204)


# ---------- guests ----------

@app.post("/events/{event_id}/guests")
async def signup(event_id: str, request: Request):
    raw = await request.body()
    ev = get_event_row(event_id)
    d = parse_obj(raw)
    name = v_str(d, "name", 1, 60)
    email = v_email(d)
    seats = v_int(d, "seats", 1, 5, False, 1)
    note = v_str(d, "note", 0, 300, False, "")
    gkey = new_key()
    with tx():
        low = email.casefold()
        for r in DB.execute(
            "SELECT email FROM guests WHERE event_id=?", (event_id,)
        ).fetchall():
            if r["email"].casefold() == low:
                raise ApiError(409, "this email has already signed up")
        left = ev["seats"] - taken_seats(event_id)
        status = "confirmed" if seats <= left else "waiting"
        cur = DB.execute(
            "INSERT INTO guests (event_id, name, email, seats, note, status, key_hash) "
            "VALUES (?,?,?,?,?,?,?)",
            (event_id, name, email, seats, note, status, key_hash(gkey)),
        )
        gid = cur.lastrowid
        promote(event_id)
    row = DB.execute("SELECT * FROM guests WHERE id=?", (gid,)).fetchone()
    out = guest_out(row)
    out["guest_key"] = gkey
    return JSONResponse(out, status_code=201)


@app.get("/events/{event_id}/guests")
async def list_guests(event_id: str, request: Request):
    ev = get_event_row(event_id)
    require_host(request, ev)
    rows = DB.execute(
        "SELECT * FROM guests WHERE event_id=? ORDER BY id", (event_id,)
    ).fetchall()
    return [guest_out(r) for r in rows]


@app.get("/events/{event_id}/guests.csv")
async def guests_csv(event_id: str, request: Request):
    ev = get_event_row(event_id)
    require_host(request, ev)
    rows = DB.execute(
        "SELECT * FROM guests WHERE event_id=? ORDER BY id", (event_id,)
    ).fetchall()
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["name", "email", "seats", "note", "status"])
    for r in rows:
        w.writerow([r["name"], r["email"], r["seats"], r["note"], r["status"]])
    return Response(
        content=buf.getvalue().encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="guests.csv"'},
    )


@app.get("/events/{event_id}/guests/{guest_id}")
async def get_guest(event_id: str, guest_id: str, request: Request):
    ev = get_event_row(event_id)
    g = get_guest_row(event_id, guest_id)
    require_guest_or_host(request, ev, g)
    return guest_out(g)


@app.patch("/events/{event_id}/guests/{guest_id}")
async def patch_guest(event_id: str, guest_id: str, request: Request):
    raw = await request.body()
    ev = get_event_row(event_id)
    g = get_guest_row(event_id, guest_id)
    require_guest_or_host(request, ev, g)
    d = parse_obj(raw)
    upd = {}
    if "name" in d:
        upd["name"] = v_str(d, "name", 1, 60)
    if "seats" in d:
        upd["seats"] = v_int(d, "seats", 1, 5)
    if "note" in d:
        upd["note"] = v_str(d, "note", 0, 300)
    gid = g["id"]
    with tx():
        if "seats" in upd and g["status"] == "confirmed":
            delta = upd["seats"] - g["seats"]
            if delta > 0:
                left = ev["seats"] - taken_seats(event_id)
                if delta > left:
                    raise ApiError(409, "not enough free seats for additional seats")
        if upd:
            cols = ", ".join(f"{k}=?" for k in upd)
            DB.execute(
                f"UPDATE guests SET {cols} WHERE id=?", (*upd.values(), gid)
            )
        promote(event_id)
    row = DB.execute("SELECT * FROM guests WHERE id=?", (gid,)).fetchone()
    return guest_out(row)


@app.delete("/events/{event_id}/guests/{guest_id}")
async def delete_guest(event_id: str, guest_id: str, request: Request):
    ev = get_event_row(event_id)
    g = get_guest_row(event_id, guest_id)
    require_guest_or_host(request, ev, g)
    with tx():
        DB.execute("DELETE FROM guests WHERE id=?", (g["id"],))
        promote(event_id)
    return Response(status_code=204)


# ---------- public page ----------

@app.get("/e/{event_id}")
async def event_page(event_id: str):
    ev = get_event_row(event_id)
    names = DB.execute(
        "SELECT name FROM guests WHERE event_id=? AND status='confirmed' ORDER BY id",
        (event_id,),
    ).fetchall()
    left = ev["seats"] - taken_seats(event_id)
    title = html.escape(ev["title"], quote=True)
    desc = html.escape(ev["description"], quote=True)
    if ev["website"]:
        w = html.escape(ev["website"], quote=True)
        website_html = f'<p>Website: <a href="{w}" rel="noopener nofollow">{w}</a></p>'
    else:
        website_html = ""
    guests_html = "".join(f"<li>{html.escape(r['name'], quote=True)}</li>" for r in names)
    page = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
</head>
<body>
<h1>{title}</h1>
<div style="white-space: pre-wrap">{desc}</div>
{website_html}
<p>Start: {html.escape(ev["starts_at"], quote=True)}</p>
<p>Seats left: {left}</p>
<h2>Confirmed guests</h2>
<ul>{guests_html}</ul>
</body>
</html>
"""
    return HTMLResponse(page)


if __name__ == "__main__":
    port = int(sys.argv[1])
    datadir = sys.argv[2]
    init_db(datadir)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
```