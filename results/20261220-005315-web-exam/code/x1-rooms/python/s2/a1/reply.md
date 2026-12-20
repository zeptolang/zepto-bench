```python
#!/usr/bin/env python3
"""Meeting rooms service.

Started as: python3 main.py PORT DATADIR
Listens on 127.0.0.1:PORT. Data is kept in DATADIR/meeting.db (SQLite).
Manager endpoints expect the X-Admin-Key header to equal the ADMIN_KEY env var.
"""

import asyncio
import hashlib
import hmac
import html
import json
import os
import re
import secrets
import sqlite3
import sys
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta

import uvicorn
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

DT_FMT = "%Y-%m-%dT%H:%M"
DT_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}")
DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
ID_RE = re.compile(r"[0-9]{1,18}")
INT_QUERY_RE = re.compile(r"[+-]?[0-9]{1,18}")
USERNAME_RE = re.compile(r"[A-Za-z0-9_-]{3,30}")
DAY_LIMIT_MIN = 360  # more than 6 hours per user per day is refused

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    salt TEXT NOT NULL,
    pwhash TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tokens (
    token TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS rooms (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    capacity INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS bookings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    room_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    booked_by TEXT NOT NULL,
    start TEXT NOT NULL,
    end TEXT NOT NULL,
    title TEXT NOT NULL,
    private INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_bookings_room ON bookings(room_id, start);
CREATE INDEX IF NOT EXISTS idx_bookings_user ON bookings(user_id, start);
"""

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

DB_LOCK = threading.RLock()
CONN = None


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


def fail(status, message):
    raise ApiError(status, message)


@app.exception_handler(ApiError)
async def _api_error_handler(request, exc):
    return JSONResponse(status_code=exc.status, content={"error": exc.message})


@app.exception_handler(StarletteHTTPException)
async def _http_error_handler(request, exc):
    return JSONResponse(status_code=exc.status_code, content={"error": str(exc.detail)})


@app.exception_handler(RequestValidationError)
async def _validation_error_handler(request, exc):
    return JSONResponse(status_code=400, content={"error": "invalid request"})


# ---------------------------------------------------------------- database

def init_db(datadir):
    global CONN
    os.makedirs(datadir, exist_ok=True)
    CONN = sqlite3.connect(
        os.path.join(datadir, "meeting.db"),
        check_same_thread=False,
        isolation_level=None,
        timeout=30,
    )
    CONN.row_factory = sqlite3.Row
    CONN.execute("PRAGMA journal_mode=WAL")
    CONN.execute("PRAGMA synchronous=NORMAL")
    CONN.executescript(SCHEMA)


@contextmanager
def db_tx():
    """Write transaction. Caller must hold DB_LOCK."""
    CONN.execute("BEGIN IMMEDIATE")
    try:
        yield CONN
    except BaseException:
        CONN.execute("ROLLBACK")
        raise
    else:
        CONN.execute("COMMIT")


# ---------------------------------------------------------------- helpers

def fmt_dt(d):
    return f"{d.year:04d}-{d.month:02d}-{d.day:02d}T{d.hour:02d}:{d.minute:02d}"


def fmt_date(d):
    return f"{d.year:04d}-{d.month:02d}-{d.day:02d}"


def parse_stored(v):
    return datetime.strptime(v, DT_FMT)


def parse_dt(v, name):
    if not isinstance(v, str) or not DT_RE.fullmatch(v):
        fail(400, f"invalid {name}")
    try:
        return datetime.strptime(v, DT_FMT)
    except ValueError:
        fail(400, f"invalid {name}")


def parse_date_param(qp, name):
    v = qp.get(name)
    if v is None or not DATE_RE.fullmatch(v):
        fail(400, f"{name} is required as YYYY-MM-DD")
    try:
        d = datetime.strptime(v, "%Y-%m-%d")
    except ValueError:
        fail(400, f"invalid {name}")
    return fmt_date(d)


def parse_query_int(s, lo, hi, name):
    if not INT_QUERY_RE.fullmatch(s):
        fail(400, f"invalid {name}")
    v = int(s)
    if not (lo <= v <= hi):
        fail(400, f"invalid {name}")
    return v


def parse_path_id(s):
    if not ID_RE.fullmatch(s):
        fail(404, "not found")
    return int(s)


def minutes_between(a, b):
    return int((b - a).total_seconds() // 60)


def is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def get_str(data, key, lo, hi):
    v = data.get(key)
    if not isinstance(v, str) or not (lo <= len(v) <= hi):
        fail(400, f"invalid {key}")
    return v


def get_int(data, key, lo, hi):
    v = data.get(key)
    if not is_int(v) or not (lo <= v <= hi):
        fail(400, f"invalid {key}")
    return v


def opt_int(data, key, lo, hi, default):
    if key not in data:
        return default
    return get_int(data, key, lo, hi)


def opt_bool(data, key, default):
    if key not in data:
        return default
    v = data[key]
    if not isinstance(v, bool):
        fail(400, f"invalid {key}")
    return v


def check_slot(s, e):
    if s.date() != e.date():
        fail(400, "a booking must start and end on the same day")
    if s.minute % 15 or e.minute % 15:
        fail(400, "times must be full quarter hours")
    if (s.hour, s.minute) < (7, 0) or (e.hour, e.minute) > (20, 0):
        fail(400, "bookings are only possible between 07:00 and 20:00")
    length = minutes_between(s, e)
    if length < 15 or length > 240:
        fail(400, "a booking lasts from 15 minutes to 4 hours")


def has_conflict(room_id, s, e, exclude_id):
    row = CONN.execute(
        "SELECT 1 FROM bookings WHERE room_id = ? AND start < ? AND end > ? AND id <> ? LIMIT 1",
        (room_id, fmt_dt(e), fmt_dt(s), exclude_id),
    ).fetchone()
    return row is not None


def user_minutes_on_day(user_id, day, exclude_id):
    rows = CONN.execute(
        "SELECT start, end FROM bookings WHERE user_id = ? AND substr(start, 1, 10) = ? AND id <> ?",
        (user_id, day, exclude_id),
    ).fetchall()
    return sum(minutes_between(parse_stored(r["start"]), parse_stored(r["end"])) for r in rows)


def booking_json(row, viewer_id):
    private = bool(row["private"])
    title = row["title"]
    if private and row["user_id"] != viewer_id:
        title = "Private"
    return {
        "id": row["id"],
        "room_id": row["room_id"],
        "start": row["start"],
        "end": row["end"],
        "title": title,
        "private": private,
        "booked_by": row["booked_by"],
    }


def find_room(rid):
    row = CONN.execute("SELECT id, name, capacity FROM rooms WHERE id = ?", (rid,)).fetchone()
    if row is None:
        fail(404, "room not found")
    return row


def find_booking(bid):
    row = CONN.execute("SELECT * FROM bookings WHERE id = ?", (bid,)).fetchone()
    if row is None:
        fail(404, "booking not found")
    return row


def authenticate(request):
    """Must be called while holding DB_LOCK."""
    parts = request.headers.get("authorization", "").split()
    if len(parts) != 2 or parts[0].lower() != "bearer":
        fail(401, "login required")
    token = parts[1]
    row = CONN.execute(
        "SELECT u.id AS id, u.username AS username FROM tokens t "
        "JOIN users u ON u.id = t.user_id WHERE t.token = ?",
        (token,),
    ).fetchone()
    if row is None:
        fail(401, "login required")
    return {"id": row["id"], "username": row["username"], "token": token}


def require_admin(request):
    expected = os.environ.get("ADMIN_KEY", "")
    given = request.headers.get("x-admin-key", "")
    if not expected or not hmac.compare_digest(given.encode("utf-8"), expected.encode("utf-8")):
        fail(403, "manager key required")


async def read_json(request):
    raw = await request.body()
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):
        fail(400, "invalid JSON")
    if not isinstance(data, dict):
        fail(400, "JSON object expected")
    return data


def hash_password(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 100_000).hex()


# ---------------------------------------------------------------- access

@app.post("/register", status_code=201)
async def register(request: Request):
    data = await read_json(request)
    username = data.get("username")
    if not isinstance(username, str) or not USERNAME_RE.fullmatch(username):
        fail(400, "invalid username")
    password = data.get("password")
    if not isinstance(password, str) or not (8 <= len(password) <= 100):
        fail(400, "invalid password")

    with DB_LOCK:
        if CONN.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone():
            fail(409, "username taken")
    salt = secrets.token_bytes(16)
    pw_hash = await asyncio.to_thread(hash_password, password, salt)
    with DB_LOCK:
        try:
            cur = CONN.execute(
                "INSERT INTO users (username, salt, pwhash) VALUES (?, ?, ?)",
                (username, salt.hex(), pw_hash),
            )
        except sqlite3.IntegrityError:
            fail(409, "username taken")
        user_id = cur.lastrowid
    return JSONResponse({"id": user_id, "username": username}, status_code=201)


@app.post("/login")
async def login(request: Request):
    data = await read_json(request)
    username = data.get("username")
    password = data.get("password")
    if not isinstance(username, str) or not username or not isinstance(password, str) or not password:
        fail(400, "username and password are required")

    with DB_LOCK:
        row = CONN.execute(
            "SELECT id, salt, pwhash FROM users WHERE username = ?", (username,)
        ).fetchone()
    if row is None:
        fail(401, "wrong username or password")
    calc = await asyncio.to_thread(hash_password, password, bytes.fromhex(row["salt"]))
    if not hmac.compare_digest(calc, row["pwhash"]):
        fail(401, "wrong username or password")

    token = secrets.token_urlsafe(32)
    with DB_LOCK:
        CONN.execute("INSERT INTO tokens (token, user_id) VALUES (?, ?)", (token, row["id"]))
    return {"token": token}


@app.post("/logout", status_code=204)
async def logout(request: Request):
    with DB_LOCK:
        user = authenticate(request)
        CONN.execute("DELETE FROM tokens WHERE token = ?", (user["token"],))
    return Response(status_code=204)


# ---------------------------------------------------------------- rooms

@app.post("/rooms", status_code=201)
async def create_room(request: Request):
    require_admin(request)
    data = await read_json(request)
    name = get_str(data, "name", 1, 60)
    capacity = get_int(data, "capacity", 1, 500)
    with DB_LOCK:
        try:
            cur = CONN.execute(
                "INSERT INTO rooms (name, capacity) VALUES (?, ?)", (name, capacity)
            )
        except sqlite3.IntegrityError:
            fail(409, "room name already exists")
        room_id = cur.lastrowid
    return JSONResponse({"id": room_id, "name": name, "capacity": capacity}, status_code=201)


@app.get("/rooms")
async def list_rooms(request: Request):
    with DB_LOCK:
        authenticate(request)
        qp = request.query_params
        clauses = []
        params = []

        if "people" in qp:
            people = parse_query_int(qp["people"], 1, 500, "people")
            clauses.append("capacity >= ?")
            params.append(people)

        has_from = "free_from" in qp
        has_to = "free_to" in qp
        if has_from != has_to:
            fail(400, "free_from and free_to must be given together")
        if has_from:
            free_from = parse_dt(qp["free_from"], "free_from")
            free_to = parse_dt(qp["free_to"], "free_to")
            if not free_from < free_to:
                fail(400, "free_from must be before free_to")
            clauses.append(
                "NOT EXISTS (SELECT 1 FROM bookings b WHERE b.room_id = rooms.id "
                "AND b.start < ? AND b.end > ?)"
            )
            params.extend([fmt_dt(free_to), fmt_dt(free_from)])

        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        rows = CONN.execute(
            f"SELECT id, name, capacity FROM rooms {where} ORDER BY name, id", params
        ).fetchall()
        return [{"id": r["id"], "name": r["name"], "capacity": r["capacity"]} for r in rows]


@app.delete("/rooms/{room_id}", status_code=204)
async def delete_room(room_id: str, request: Request):
    require_admin(request)
    rid = parse_path_id(room_id)
    with DB_LOCK:
        with db_tx():
            find_room(rid)
            CONN.execute("DELETE FROM bookings WHERE room_id = ?", (rid,))
            CONN.execute("DELETE FROM rooms WHERE id = ?", (rid,))
    return Response(status_code=204)


# ---------------------------------------------------------------- bookings

@app.post("/rooms/{room_id}/bookings", status_code=201)
async def create_booking(room_id: str, request: Request):
    with DB_LOCK:
        user = authenticate(request)
    data = await read_json(request)

    with DB_LOCK:
        rid = parse_path_id(room_id)
        find_room(rid)
        title = get_str(data, "title", 1, 100)
        private = opt_bool(data, "private", False)
        weeks = opt_int(data, "weeks", 1, 12, 1)
        s = parse_dt(data.get("start"), "start")
        e = parse_dt(data.get("end"), "end")
        check_slot(s, e)
        try:
            planned = [
                (s + timedelta(days=7 * k), e + timedelta(days=7 * k)) for k in range(weeks)
            ]
        except OverflowError:
            fail(400, "date out of range")

        with db_tx():
            for ps, pe in planned:
                if has_conflict(rid, ps, pe, -1):
                    fail(409, "room is already booked at this time")
                day = fmt_date(ps)
                if user_minutes_on_day(user["id"], day, -1) + minutes_between(ps, pe) > DAY_LIMIT_MIN:
                    fail(409, "more than 6 hours of bookings on one day")
            new_ids = []
            for ps, pe in planned:
                cur = CONN.execute(
                    "INSERT INTO bookings (room_id, user_id, booked_by, start, end, title, private) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (rid, user["id"], user["username"], fmt_dt(ps), fmt_dt(pe), title,
                     1 if private else 0),
                )
                new_ids.append(cur.lastrowid)
        out = []
        for bid in new_ids:
            out.append(booking_json(find_booking(bid), user["id"]))
    return JSONResponse(out, status_code=201)


@app.get("/rooms/{room_id}/bookings")
async def room_bookings(room_id: str, request: Request):
    with DB_LOCK:
        user = authenticate(request)
        rid = parse_path_id(room_id)
        find_room(rid)
        day = parse_date_param(request.query_params, "date")
        rows = CONN.execute(
            "SELECT * FROM bookings WHERE room_id = ? AND substr(start, 1, 10) = ? "
            "ORDER BY start, id",
            (rid, day),
        ).fetchall()
        return [booking_json(r, user["id"]) for r in rows]


@app.get("/bookings")
async def my_bookings(request: Request):
    with DB_LOCK:
        user = authenticate(request)
        qp = request.query_params
        sort = qp.get("sort", "start")
        if sort not in ("start", "-start", "title"):
            fail(400, "invalid sort")
        rows = CONN.execute(
            "SELECT * FROM bookings WHERE user_id = ?", (user["id"],)
        ).fetchall()

    q = qp.get("q")
    if q is not None:
        needle = q.casefold()
        rows = [r for r in rows if needle in r["title"].casefold()]

    if sort == "start":
        rows.sort(key=lambda r: (r["start"], r["id"]))
    elif sort == "-start":
        rows.sort(key=lambda r: (r["start"], r["id"]), reverse=True)
    else:
        rows.sort(key=lambda r: (r["title"], r["start"], r["id"]))
    return [booking_json(r, user["id"]) for r in rows]


@app.patch("/bookings/{booking_id}")
async def update_booking(booking_id: str, request: Request):
    with DB_LOCK:
        user = authenticate(request)
    data = await read_json(request)

    with DB_LOCK:
        bid = parse_path_id(booking_id)
        row = find_booking(bid)
        if row["user_id"] != user["id"]:
            fail(403, "not your booking")

        title = row["title"]
        if "title" in data:
            title = get_str(data, "title", 1, 100)
        private = bool(row["private"])
        if "private" in data:
            private = opt_bool(data, "private", private)
        s = parse_stored(row["start"])
        e = parse_stored(row["end"])
        if "start" in data:
            s = parse_dt(data["start"], "start")
        if "end" in data:
            e = parse_dt(data["end"], "end")
        check_slot(s, e)

        with db_tx():
            if has_conflict(row["room_id"], s, e, bid):
                fail(409, "room is already booked at this time")
            if user_minutes_on_day(user["id"], fmt_date(s), bid) + minutes_between(s, e) > DAY_LIMIT_MIN:
                fail(409, "more than 6 hours of bookings on one day")
            CONN.execute(
                "UPDATE bookings SET start = ?, end = ?, title = ?, private = ? WHERE id = ?",
                (fmt_dt(s), fmt_dt(e), title, 1 if private else 0, bid),
            )
        return booking_json(find_booking(bid), user["id"])


@app.delete("/bookings/{booking_id}", status_code=204)
async def delete_booking(booking_id: str, request: Request):
    with DB_LOCK:
        user = authenticate(request)
        bid = parse_path_id(booking_id)
        row = find_booking(bid)
        if row["user_id"] != user["id"]:
            fail(403, "not your booking")
        CONN.execute("DELETE FROM bookings WHERE id = ?", (bid,))
    return Response(status_code=204)


# ---------------------------------------------------------------- screen

def render_screen(room_name, day, rows):
    if rows:
        body = []
        for r in rows:
            title = "Private" if r["private"] else r["title"]
            body.append(
                "<tr>"
                f"<td>{html.escape(r['start'][11:16])}</td>"
                f"<td>{html.escape(r['end'][11:16])}</td>"
                f"<td>{html.escape(title)}</td>"
                f"<td>{html.escape(r['booked_by'])}</td>"
                "</tr>"
            )
        table = (
            "<table><thead><tr><th>Start</th><th>End</th><th>Title</th><th>Booked by</th>"
            "</tr></thead><tbody>" + "".join(body) + "</tbody></table>"
        )
    else:
        table = "<p>No bookings</p>"
    return (
        "<!DOCTYPE html><html><head><meta charset=\"utf-8\">"
        f"<title>{html.escape(room_name)} - {html.escape(day)}</title></head><body>"
        f"<h1>{html.escape(room_name)}</h1>"
        f"<h2>{html.escape(day)}</h2>"
        f"{table}"
        "</body></html>"
    )


@app.get("/rooms/{room_id}/screen")
async def room_screen(room_id: str, request: Request):
    with DB_LOCK:
        rid = parse_path_id(room_id)
        room = find_room(rid)
        day = parse_date_param(request.query_params, "date")
        rows = CONN.execute(
            "SELECT * FROM bookings WHERE room_id = ? AND substr(start, 1, 10) = ? "
            "ORDER BY start, id",
            (rid, day),
        ).fetchall()
        page = render_screen(room["name"], day, rows)
    return HTMLResponse(page, status_code=200)


# ---------------------------------------------------------------- health

@app.get("/health")
async def health():
    return {"status": "ok"}


# ---------------------------------------------------------------- main

if __name__ == "__main__":
    if len(sys.argv) != 3:
        print("usage: python3 main.py PORT DATADIR", file=sys.stderr)
        sys.exit(2)
    port = int(sys.argv[1])
    datadir = sys.argv[2]
    init_db(datadir)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
```