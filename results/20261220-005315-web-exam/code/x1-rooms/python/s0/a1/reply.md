```python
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
from datetime import date, datetime, time, timedelta

import uvicorn
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

DB_LOCK = threading.Lock()
CONN = None
PBKDF_ITER = 150_000

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT UNIQUE NOT NULL,
    password TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tokens (
    token TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS rooms (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL,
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
    private INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_bookings_room ON bookings(room_id, start);
CREATE INDEX IF NOT EXISTS ix_bookings_user ON bookings(user_id, start);
"""


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


def bad(message="invalid request"):
    return ApiError(400, message)


def not_found(message="not found"):
    return ApiError(404, message)


@app.exception_handler(ApiError)
async def api_error_handler(request, exc):
    return JSONResponse({"error": exc.message}, status_code=exc.status)


@app.exception_handler(StarletteHTTPException)
async def http_error_handler(request, exc):
    return JSONResponse({"error": str(exc.detail)}, status_code=exc.status_code)


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request, exc):
    return JSONResponse({"error": "invalid request"}, status_code=400)


# ---------------------------------------------------------------- database

def init_db(datadir):
    global CONN
    os.makedirs(datadir, exist_ok=True)
    CONN = sqlite3.connect(os.path.join(datadir, "meeting.db"),
                           check_same_thread=False, timeout=30)
    CONN.row_factory = sqlite3.Row
    CONN.execute("PRAGMA journal_mode=WAL")
    CONN.executescript(SCHEMA)
    CONN.commit()


def run(fn, *args):
    """Run a database function under the global lock inside a transaction."""
    with DB_LOCK:
        try:
            result = fn(CONN, *args)
            CONN.commit()
            return result
        except BaseException:
            CONN.rollback()
            raise


# ---------------------------------------------------------------- helpers

def is_text(v):
    if not isinstance(v, str):
        return False
    try:
        v.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def req(body, key):
    if key not in body:
        raise bad(f"{key} is required")
    return body[key]


def opt(body, key, default):
    return body[key] if key in body else default


def v_str(v, lo, hi, key):
    if not is_text(v) or not (lo <= len(v) <= hi):
        raise bad(f"{key} must be text of {lo} to {hi} characters")
    return v


def v_bool(v, key):
    if not isinstance(v, bool):
        raise bad(f"{key} must be a boolean")
    return v


def v_int(v, lo, hi, key):
    if isinstance(v, bool) or not isinstance(v, int) or not (lo <= v <= hi):
        raise bad(f"{key} must be an integer from {lo} to {hi}")
    return v


def v_query_int(text, lo, hi, key):
    if not re.fullmatch(r"[0-9]{1,6}", text):
        raise bad(f"{key} must be an integer")
    return v_int(int(text), lo, hi, key)


DT_RE = re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2})T([0-9]{2}):([0-9]{2})(?::([0-9]{2}))?")
DATE_RE = re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2})")


def parse_dt(v):
    if not isinstance(v, str):
        raise bad("time must look like 2031-05-20T09:30")
    m = DT_RE.fullmatch(v)
    if not m:
        raise bad("time must look like 2031-05-20T09:30")
    y, mo, d, h, mi, s = m.groups()
    try:
        return datetime(int(y), int(mo), int(d), int(h), int(mi), int(s or 0))
    except ValueError:
        raise bad("invalid time")


def parse_date(v):
    if not isinstance(v, str):
        raise bad("date is required")
    m = DATE_RE.fullmatch(v)
    if not m:
        raise bad("date must look like 2031-05-20")
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        raise bad("invalid date")


def db_fmt(dt):
    return (f"{dt.year:04d}-{dt.month:02d}-{dt.day:02d}T"
            f"{dt.hour:02d}:{dt.minute:02d}:{dt.second:02d}")


def day_key(d):
    return f"{d.year:04d}-{d.month:02d}-{d.day:02d}"


def parse_id(text):
    if re.fullmatch(r"[0-9]{1,18}", text):
        return int(text)
    return None


def minutes_between(s, e):
    return (datetime.fromisoformat(e) - datetime.fromisoformat(s)).total_seconds() / 60


def check_times(s, e):
    if s.second or e.second or s.microsecond or e.microsecond:
        raise bad("times must be full quarter hours")
    if s.date() != e.date():
        raise bad("a booking must start and end on the same day")
    if s.minute % 15 or e.minute % 15:
        raise bad("times must be full quarter hours")
    day = s.date()
    if s < datetime.combine(day, time(7, 0)) or e > datetime.combine(day, time(20, 0)):
        raise bad("bookings are possible from 07:00 to 20:00")
    minutes = (e - s).total_seconds() / 60
    if minutes < 15 or minutes > 240:
        raise bad("a booking lasts 15 minutes to 4 hours")


def check_slot(c, user_id, room_id, s, e, exclude_id):
    clash = c.execute(
        "SELECT 1 FROM bookings WHERE room_id = ? AND id != ? AND start < ? AND end > ? LIMIT 1",
        (room_id, exclude_id, db_fmt(e), db_fmt(s))).fetchone()
    if clash is not None:
        raise ApiError(409, "room is already booked at this time")
    rows = c.execute(
        "SELECT start, end FROM bookings WHERE user_id = ? AND id != ? AND substr(start, 1, 10) = ?",
        (user_id, exclude_id, day_key(s))).fetchall()
    total = (e - s).total_seconds() / 60
    total += sum(minutes_between(r["start"], r["end"]) for r in rows)
    if total > 360:
        raise ApiError(409, "more than 6 hours of bookings on this day")


def fetch_booking(c, bid):
    return c.execute("SELECT * FROM bookings WHERE id = ?", (bid,)).fetchone()


def booking_out(row, viewer_id):
    title = row["title"]
    if row["private"] and row["user_id"] != viewer_id:
        title = "Private"
    return {
        "id": row["id"],
        "room_id": row["room_id"],
        "start": row["start"][:16],
        "end": row["end"][:16],
        "title": title,
        "private": bool(row["private"]),
        "booked_by": row["booked_by"],
    }


async def read_body(request):
    raw = await request.body()
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):
        raise bad("invalid JSON")
    if not isinstance(data, dict):
        raise bad("a JSON object is required")
    return data


def hash_pw(password):
    salt = secrets.token_bytes(16)
    h = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF_ITER)
    return salt.hex() + "$" + h.hex()


def check_pw(password, stored):
    salt_hex, h_hex = stored.split("$")
    h = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"),
                            bytes.fromhex(salt_hex), PBKDF_ITER)
    return hmac.compare_digest(h.hex(), h_hex)


def current_user(request):
    header = request.headers.get("authorization")
    if not header:
        raise ApiError(401, "login required")
    scheme, _, token = header.partition(" ")
    token = token.strip()
    if scheme.lower() != "bearer" or not token:
        raise ApiError(401, "login required")
    row = run(lambda c: c.execute(
        "SELECT u.id AS id, u.username AS username FROM tokens t "
        "JOIN users u ON u.id = t.user_id WHERE t.token = ?",
        (token,)).fetchone())
    if row is None:
        raise ApiError(401, "login required")
    return row, token


def require_admin(request):
    expected = os.environ.get("ADMIN_KEY")
    given = request.headers.get("x-admin-key")
    if not expected or given is None:
        raise ApiError(403, "manager key required")
    if not hmac.compare_digest(given.encode("utf-8"), expected.encode("utf-8")):
        raise ApiError(403, "manager key required")


USERNAME_RE = re.compile(r"[A-Za-z0-9_-]{3,30}")


# ---------------------------------------------------------------- basics

@app.get("/health")
async def health():
    return {"status": "ok"}


# ---------------------------------------------------------------- access

@app.post("/register")
async def register(request: Request):
    body = await read_body(request)
    username = v_str(req(body, "username"), 3, 30, "username")
    if not USERNAME_RE.fullmatch(username):
        raise bad("username may contain only letters, digits, _ and -")
    password = v_str(req(body, "password"), 8, 100, "password")
    pw_hash = await asyncio.to_thread(hash_pw, password)

    def work(c):
        try:
            cur = c.execute("INSERT INTO users (username, password) VALUES (?, ?)",
                            (username, pw_hash))
        except sqlite3.IntegrityError:
            raise ApiError(409, "username is taken")
        return cur.lastrowid

    uid = run(work)
    return JSONResponse({"id": uid, "username": username}, status_code=201)


@app.post("/login")
async def login(request: Request):
    body = await read_body(request)
    username = req(body, "username")
    password = req(body, "password")
    if not is_text(username) or not is_text(password):
        raise bad("username and password must be text")
    row = run(lambda c: c.execute(
        "SELECT id, password FROM users WHERE username = ?", (username,)).fetchone())
    ok = False
    if row is not None:
        ok = await asyncio.to_thread(check_pw, password, row["password"])
    if not ok:
        raise ApiError(401, "wrong username or password")
    token = secrets.token_urlsafe(32)
    uid = row["id"]
    run(lambda c: c.execute("INSERT INTO tokens (token, user_id) VALUES (?, ?)",
                            (token, uid)))
    return {"token": token}


@app.post("/logout")
async def logout(request: Request):
    _, token = current_user(request)
    run(lambda c: c.execute("DELETE FROM tokens WHERE token = ?", (token,)))
    return Response(status_code=204)


# ---------------------------------------------------------------- rooms

@app.post("/rooms")
async def create_room(request: Request):
    require_admin(request)
    body = await read_body(request)
    name = v_str(req(body, "name"), 1, 60, "name")
    capacity = v_int(req(body, "capacity"), 1, 500, "capacity")

    def work(c):
        try:
            cur = c.execute("INSERT INTO rooms (name, capacity) VALUES (?, ?)",
                            (name, capacity))
        except sqlite3.IntegrityError:
            raise ApiError(409, "room name is taken")
        return {"id": cur.lastrowid, "name": name, "capacity": capacity}

    return JSONResponse(run(work), status_code=201)


@app.get("/rooms")
async def list_rooms(request: Request):
    current_user(request)
    q = request.query_params
    where = []
    params = []
    if "people" in q:
        people = v_query_int(q["people"], 1, 500, "people")
        where.append("capacity >= ?")
        params.append(people)
    has_from = "free_from" in q
    has_to = "free_to" in q
    if has_from or has_to:
        if not (has_from and has_to):
            raise bad("free_from and free_to must be given together")
        f = parse_dt(q["free_from"])
        t = parse_dt(q["free_to"])
        if not f < t:
            raise bad("free_from must be before free_to")
        where.append("NOT EXISTS (SELECT 1 FROM bookings b WHERE b.room_id = rooms.id "
                     "AND b.start < ? AND b.end > ?)")
        params.append(db_fmt(t))
        params.append(db_fmt(f))
    sql = "SELECT id, name, capacity FROM rooms"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY name, id"
    rows = run(lambda c: c.execute(sql, params).fetchall())
    return [{"id": r["id"], "name": r["name"], "capacity": r["capacity"]} for r in rows]


@app.delete("/rooms/{rid}")
async def delete_room(rid: str, request: Request):
    require_admin(request)
    room_id = parse_id(rid)

    def work(c):
        if room_id is None or c.execute(
                "SELECT 1 FROM rooms WHERE id = ?", (room_id,)).fetchone() is None:
            raise not_found("room not found")
        c.execute("DELETE FROM bookings WHERE room_id = ?", (room_id,))
        c.execute("DELETE FROM rooms WHERE id = ?", (room_id,))

    run(work)
    return Response(status_code=204)


# ---------------------------------------------------------------- bookings

@app.post("/rooms/{rid}/bookings")
async def create_booking(rid: str, request: Request):
    user, _ = current_user(request)
    body = await read_body(request)
    start = parse_dt(req(body, "start"))
    end = parse_dt(req(body, "end"))
    title = v_str(req(body, "title"), 1, 100, "title")
    private = v_bool(opt(body, "private", False), "private")
    weeks = v_int(opt(body, "weeks", 1), 1, 12, "weeks")
    check_times(start, end)
    room_id = parse_id(rid)
    try:
        slots = [(start + timedelta(days=7 * i), end + timedelta(days=7 * i))
                 for i in range(weeks)]
    except OverflowError:
        raise bad("date out of range")
    user_id = user["id"]

    def work(c):
        if room_id is None or c.execute(
                "SELECT 1 FROM rooms WHERE id = ?", (room_id,)).fetchone() is None:
            raise not_found("room not found")
        created = []
        for s, e in slots:
            check_slot(c, user_id, room_id, s, e, -1)
            cur = c.execute(
                "INSERT INTO bookings (room_id, user_id, booked_by, start, end, title, private) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (room_id, user_id, user["username"], db_fmt(s), db_fmt(e),
                 title, 1 if private else 0))
            created.append(fetch_booking(c, cur.lastrowid))
        return [booking_out(r, user_id) for r in created]

    result = run(work)
    return JSONResponse(result, status_code=201)


@app.get("/rooms/{rid}/bookings")
async def room_bookings(rid: str, request: Request):
    user, _ = current_user(request)
    day = parse_date(request.query_params.get("date"))
    room_id = parse_id(rid)
    user_id = user["id"]

    def work(c):
        if room_id is None or c.execute(
                "SELECT 1 FROM rooms WHERE id = ?", (room_id,)).fetchone() is None:
            raise not_found("room not found")
        return c.execute(
            "SELECT * FROM bookings WHERE room_id = ? AND substr(start, 1, 10) = ? "
            "ORDER BY start, id",
            (room_id, day_key(day))).fetchall()

    rows = run(work)
    return [booking_out(r, user_id) for r in rows]


@app.get("/bookings")
async def my_bookings(request: Request):
    user, _ = current_user(request)
    sort = request.query_params.get("sort", "start")
    orders = {
        "start": "start, id",
        "-start": "start DESC, id DESC",
        "title": "title, start, id",
    }
    if sort not in orders:
        raise bad("sort must be start, -start or title")
    q = request.query_params.get("q")
    user_id = user["id"]
    rows = run(lambda c: c.execute(
        "SELECT * FROM bookings WHERE user_id = ? ORDER BY " + orders[sort],
        (user_id,)).fetchall())
    if q is not None:
        needle = q.casefold()
        rows = [r for r in rows if needle in r["title"].casefold()]
    return [booking_out(r, user_id) for r in rows]


@app.patch("/bookings/{bid}")
async def update_booking(bid: str, request: Request):
    user, _ = current_user(request)
    body = await read_body(request)
    new_start = parse_dt(body["start"]) if "start" in body else None
    new_end = parse_dt(body["end"]) if "end" in body else None
    new_title = v_str(body["title"], 1, 100, "title") if "title" in body else None
    new_private = v_bool(body["private"], "private") if "private" in body else None
    booking_id = parse_id(bid)
    user_id = user["id"]

    def work(c):
        if booking_id is None:
            raise not_found("booking not found")
        row = fetch_booking(c, booking_id)
        if row is None:
            raise not_found("booking not found")
        if row["user_id"] != user_id:
            raise ApiError(403, "this booking belongs to another user")
        s = new_start if new_start is not None else datetime.fromisoformat(row["start"])
        e = new_end if new_end is not None else datetime.fromisoformat(row["end"])
        check_times(s, e)
        title = new_title if new_title is not None else row["title"]
        private = new_private if new_private is not None else bool(row["private"])
        check_slot(c, user_id, row["room_id"], s, e, booking_id)
        c.execute(
            "UPDATE bookings SET start = ?, end = ?, title = ?, private = ? WHERE id = ?",
            (db_fmt(s), db_fmt(e), title, 1 if private else 0, booking_id))
        return booking_out(fetch_booking(c, booking_id), user_id)

    return JSONResponse(run(work))


@app.delete("/bookings/{bid}")
async def delete_booking(bid: str, request: Request):
    user, _ = current_user(request)
    booking_id = parse_id(bid)
    user_id = user["id"]

    def work(c):
        if booking_id is None:
            raise not_found("booking not found")
        row = fetch_booking(c, booking_id)
        if row is None:
            raise not_found("booking not found")
        if row["user_id"] != user_id:
            raise ApiError(403, "this booking belongs to another user")
        c.execute("DELETE FROM bookings WHERE id = ?", (booking_id,))

    run(work)
    return Response(status_code=204)


# ---------------------------------------------------------------- screen

@app.get("/rooms/{rid}/screen")
async def room_screen(rid: str, request: Request):
    day = parse_date(request.query_params.get("date"))
    room_id = parse_id(rid)

    def work(c):
        if room_id is None:
            raise not_found("room not found")
        room = c.execute("SELECT id, name FROM rooms WHERE id = ?", (room_id,)).fetchone()
        if room is None:
            raise not_found("room not found")
        rows = c.execute(
            "SELECT * FROM bookings WHERE room_id = ? AND substr(start, 1, 10) = ? "
            "ORDER BY start, id",
            (room_id, day_key(day))).fetchall()
        return room, rows

    room, rows = run(work)
    if rows:
        body_rows = []
        for r in rows:
            title = "Private" if r["private"] else r["title"]
            body_rows.append(
                "<tr><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>".format(
                    html.escape(r["start"][11:16]),
                    html.escape(r["end"][11:16]),
                    html.escape(title),
                    html.escape(r["booked_by"])))
        table_body = "\n".join(body_rows)
    else:
        table_body = '<tr><td colspan="4">No bookings today.</td></tr>'

    page = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>{html.escape(room["name"])} {day.isoformat()}</title>
<style>
body {{ font-family: sans-serif; font-size: 2em; margin: 0.5em; }}
table {{ border-collapse: collapse; width: 100%; }}
th, td {{ border-bottom: 1px solid #999; padding: 0.3em; text-align: left; }}
</style>
</head>
<body>
<h1>{html.escape(room["name"])}</h1>
<p>{day.isoformat()}</p>
<table>
<tr><th>Start</th><th>End</th><th>Title</th><th>Booked by</th></tr>
{table_body}
</table>
</body>
</html>
"""
    return HTMLResponse(page)


# ---------------------------------------------------------------- main

if __name__ == "__main__":
    if len(sys.argv) != 3:
        print("usage: python3 main.py PORT DATADIR", file=sys.stderr)
        sys.exit(2)
    port = int(sys.argv[1])
    datadir = sys.argv[2]
    init_db(datadir)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning", access_log=False)
```