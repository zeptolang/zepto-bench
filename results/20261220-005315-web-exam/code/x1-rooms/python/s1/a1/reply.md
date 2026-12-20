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
from datetime import datetime, time, timedelta

import uvicorn
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

LOCK = threading.RLock()
DB = None

USERNAME_RE = re.compile(r"[A-Za-z0-9_-]{3,30}")
DT_RE = re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2})T([0-9]{2}):([0-9]{2})")
DATE_RE = re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2})")
INT_RE = re.compile(r"[0-9]{1,18}")

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  username TEXT NOT NULL UNIQUE,
  salt TEXT NOT NULL,
  pw_hash TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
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
  start_at TEXT NOT NULL,
  end_at TEXT NOT NULL,
  title TEXT NOT NULL,
  private INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_bookings_room ON bookings(room_id, start_at);
CREATE INDEX IF NOT EXISTS idx_bookings_user ON bookings(user_id, start_at);
"""


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


def bad(msg="invalid request"):
    return ApiError(400, msg)


def not_found():
    return ApiError(404, "not found")


@app.exception_handler(ApiError)
async def _api_error_handler(request: Request, exc: ApiError):
    return JSONResponse(status_code=exc.status, content={"error": exc.message})


@app.exception_handler(StarletteHTTPException)
async def _http_error_handler(request: Request, exc: StarletteHTTPException):
    return JSONResponse(status_code=exc.status_code, content={"error": str(exc.detail)})


@app.exception_handler(RequestValidationError)
async def _validation_error_handler(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=400, content={"error": "invalid request"})


# ---------------------------------------------------------------- helpers

def init_db(datadir):
    global DB
    os.makedirs(datadir, exist_ok=True)
    DB = sqlite3.connect(os.path.join(datadir, "meeting.db"), check_same_thread=False)
    DB.row_factory = sqlite3.Row
    DB.executescript(SCHEMA)
    DB.commit()


def fmt_dt(d):
    return "%04d-%02d-%02dT%02d:%02d" % (d.year, d.month, d.day, d.hour, d.minute)


def fmt_day(d):
    return "%04d-%02d-%02d" % (d.year, d.month, d.day)


def parse_dt(v):
    if not isinstance(v, str):
        return None
    m = DT_RE.fullmatch(v)
    if not m:
        return None
    try:
        return datetime(*(int(x) for x in m.groups()))
    except ValueError:
        return None


def parse_date(v):
    if not isinstance(v, str):
        return None
    m = DATE_RE.fullmatch(v)
    if not m:
        return None
    try:
        return datetime(*(int(x) for x in m.groups())).date()
    except ValueError:
        return None


def hash_password(password, salt):
    return hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8", "surrogatepass"), salt, 100_000
    ).hex()


def parse_id(s):
    if not INT_RE.fullmatch(s):
        raise not_found()
    return int(s)


def parse_body(raw):
    try:
        data = json.loads(raw.decode("utf-8"))
    except Exception:
        raise bad("invalid JSON")
    if not isinstance(data, dict):
        raise bad("body must be a JSON object")
    return data


def get_str(d, key, lo, hi, required=True, default=None):
    if key not in d:
        if required:
            raise bad(f"{key} is required")
        return default
    v = d[key]
    if not isinstance(v, str):
        raise bad(f"{key} must be a string")
    if len(v) < lo or len(v) > hi:
        raise bad(f"{key} has invalid length")
    try:
        v.encode("utf-8")
    except UnicodeEncodeError:
        raise bad(f"{key} has invalid characters")
    return v


def get_int(d, key, lo, hi, required=False, default=None):
    if key not in d:
        if required:
            raise bad(f"{key} is required")
        return default
    v = d[key]
    if isinstance(v, bool) or not isinstance(v, int):
        raise bad(f"{key} must be an integer")
    if v < lo or v > hi:
        raise bad(f"{key} out of range")
    return v


def get_bool(d, key, default):
    if key not in d:
        return default
    v = d[key]
    if not isinstance(v, bool):
        raise bad(f"{key} must be a boolean")
    return v


def get_dt(d, key, required, default=None):
    if key not in d:
        if required:
            raise bad(f"{key} is required")
        return default
    v = parse_dt(d[key])
    if v is None:
        raise bad(f"{key} is not a valid local time")
    return v


def query_int(q, key, lo, hi):
    v = q.get(key)
    if v is None:
        return None
    if not re.fullmatch(r"[0-9]{1,9}", v):
        raise bad(f"{key} must be an integer")
    n = int(v)
    if n < lo or n > hi:
        raise bad(f"{key} out of range")
    return n


def query_date(q, key):
    v = q.get(key)
    if v is None:
        raise bad(f"{key} is required")
    d = parse_date(v)
    if d is None:
        raise bad(f"{key} is not a valid date")
    return fmt_day(d)


def check_admin(request):
    expected = os.environ.get("ADMIN_KEY")
    provided = request.headers.get("x-admin-key")
    if not expected or provided is None:
        raise ApiError(403, "forbidden")
    if not hmac.compare_digest(provided.encode("utf-8", "surrogatepass"),
                               expected.encode("utf-8", "surrogatepass")):
        raise ApiError(403, "forbidden")


def authenticate(auth):
    # must be called with LOCK held
    if not auth:
        raise ApiError(401, "login required")
    parts = auth.strip().split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise ApiError(401, "login required")
    token = parts[1].strip()
    row = DB.execute(
        "SELECT u.id AS id, u.username AS username FROM sessions s "
        "JOIN users u ON u.id = s.user_id WHERE s.token = ?",
        (token,),
    ).fetchone()
    if row is None:
        raise ApiError(401, "login required")
    return {"id": row["id"], "username": row["username"], "token": token}


def check_span(s, e):
    if s.date() != e.date():
        raise bad("a booking must start and end on the same day")
    if s.minute % 15 or e.minute % 15:
        raise bad("times must be full quarter hours")
    if s.time() < time(7, 0) or e.time() > time(20, 0):
        raise bad("bookings are only possible between 07:00 and 20:00")
    minutes = (e - s).total_seconds() / 60
    if minutes < 15 or minutes > 240:
        raise bad("a booking lasts between 15 minutes and 4 hours")


def ensure_room_free(rid, s, e, exclude_id):
    # must be called with LOCK held
    row = DB.execute(
        "SELECT 1 FROM bookings WHERE room_id = ? AND start_at < ? AND end_at > ? "
        "AND id != ? LIMIT 1",
        (rid, fmt_dt(e), fmt_dt(s), exclude_id if exclude_id is not None else -1),
    ).fetchone()
    if row is not None:
        raise ApiError(409, "room is already booked at this time")


def ensure_user_day(uid, s, e, exclude_id):
    # must be called with LOCK held
    day = fmt_day(s)
    rows = DB.execute(
        "SELECT start_at, end_at FROM bookings WHERE user_id = ? "
        "AND substr(start_at, 1, 10) = ? AND id != ?",
        (uid, day, exclude_id if exclude_id is not None else -1),
    ).fetchall()
    total = 0.0
    for r in rows:
        rs = parse_dt(r["start_at"])
        re_ = parse_dt(r["end_at"])
        total += (re_ - rs).total_seconds() / 60
    new = (e - s).total_seconds() / 60
    if total + new > 360:
        raise ApiError(409, "more than 6 hours of bookings on this day")


def booking_view(row, viewer):
    private = bool(row["private"])
    title = row["title"]
    if private and row["booked_by"] != viewer:
        title = "Private"
    return {
        "id": row["id"],
        "room_id": row["room_id"],
        "start": row["start_at"],
        "end": row["end_at"],
        "title": title,
        "private": private,
        "booked_by": row["booked_by"],
    }


# ---------------------------------------------------------------- health

@app.get("/health")
async def health():
    return {"status": "ok"}


# ---------------------------------------------------------------- access

@app.post("/register", status_code=201)
async def register(request: Request):
    raw = await request.body()
    return await asyncio.to_thread(_register, raw)


def _register(raw):
    d = parse_body(raw)
    username = get_str(d, "username", 0, 1000)
    password = get_str(d, "password", 0, 1000)
    if not USERNAME_RE.fullmatch(username):
        raise bad("invalid username")
    if not (8 <= len(password) <= 100):
        raise bad("password must be 8-100 characters")
    salt = secrets.token_bytes(16)
    pw_hash = hash_password(password, salt)
    with LOCK:
        try:
            cur = DB.execute(
                "INSERT INTO users (username, salt, pw_hash) VALUES (?, ?, ?)",
                (username, salt.hex(), pw_hash),
            )
            DB.commit()
        except sqlite3.IntegrityError:
            DB.rollback()
            raise ApiError(409, "username already taken")
        return {"id": cur.lastrowid, "username": username}


@app.post("/login")
async def login(request: Request):
    raw = await request.body()
    return await asyncio.to_thread(_login, raw)


def _login(raw):
    d = parse_body(raw)
    username = get_str(d, "username", 0, 1000)
    password = get_str(d, "password", 0, 1000)
    with LOCK:
        row = DB.execute(
            "SELECT id, salt, pw_hash FROM users WHERE username = ?", (username,)
        ).fetchone()
    if row is None:
        raise ApiError(401, "wrong username or password")
    if not hmac.compare_digest(
        hash_password(password, bytes.fromhex(row["salt"])), row["pw_hash"]
    ):
        raise ApiError(401, "wrong username or password")
    token = secrets.token_urlsafe(32)
    with LOCK:
        DB.execute("INSERT INTO sessions (token, user_id) VALUES (?, ?)",
                   (token, row["id"]))
        DB.commit()
    return {"token": token}


@app.post("/logout", status_code=204)
async def logout(request: Request):
    auth = request.headers.get("authorization")
    return await asyncio.to_thread(_logout, auth)


def _logout(auth):
    with LOCK:
        user = authenticate(auth)
        DB.execute("DELETE FROM sessions WHERE token = ?", (user["token"],))
        DB.commit()
    return Response(status_code=204)


# ---------------------------------------------------------------- rooms

@app.post("/rooms", status_code=201)
async def create_room(request: Request):
    check_admin(request)
    raw = await request.body()
    return await asyncio.to_thread(_create_room, raw)


def _create_room(raw):
    d = parse_body(raw)
    name = get_str(d, "name", 1, 60)
    capacity = get_int(d, "capacity", 1, 500, required=True)
    with LOCK:
        try:
            cur = DB.execute("INSERT INTO rooms (name, capacity) VALUES (?, ?)",
                             (name, capacity))
            DB.commit()
        except sqlite3.IntegrityError:
            DB.rollback()
            raise ApiError(409, "room name already exists")
        return {"id": cur.lastrowid, "name": name, "capacity": capacity}


@app.get("/rooms")
async def list_rooms(request: Request):
    auth = request.headers.get("authorization")
    return await asyncio.to_thread(_list_rooms, auth, request.query_params)


def _list_rooms(auth, q):
    with LOCK:
        authenticate(auth)
        people = query_int(q, "people", 1, 500)
        ff_raw = q.get("free_from")
        ft_raw = q.get("free_to")
        if (ff_raw is None) != (ft_raw is None):
            raise bad("free_from and free_to must be given together")
        conds, params = [], []
        if people is not None:
            conds.append("capacity >= ?")
            params.append(people)
        if ff_raw is not None:
            ff = parse_dt(ff_raw)
            ft = parse_dt(ft_raw)
            if ff is None or ft is None or ff >= ft:
                raise bad("invalid free time range")
            conds.append("NOT EXISTS (SELECT 1 FROM bookings b "
                         "WHERE b.room_id = rooms.id AND b.start_at < ? AND b.end_at > ?)")
            params.extend([fmt_dt(ft), fmt_dt(ff)])
        sql = "SELECT id, name, capacity FROM rooms"
        if conds:
            sql += " WHERE " + " AND ".join(conds)
        sql += " ORDER BY name, id"
        rows = DB.execute(sql, params).fetchall()
        return [{"id": r["id"], "name": r["name"], "capacity": r["capacity"]}
                for r in rows]


@app.delete("/rooms/{room_id}", status_code=204)
async def delete_room(room_id: str, request: Request):
    check_admin(request)
    return await asyncio.to_thread(_delete_room, room_id)


def _delete_room(room_id):
    rid = parse_id(room_id)
    with LOCK:
        row = DB.execute("SELECT id FROM rooms WHERE id = ?", (rid,)).fetchone()
        if row is None:
            raise not_found()
        DB.execute("DELETE FROM bookings WHERE room_id = ?", (rid,))
        DB.execute("DELETE FROM rooms WHERE id = ?", (rid,))
        DB.commit()
    return Response(status_code=204)


# ---------------------------------------------------------------- bookings

@app.post("/rooms/{room_id}/bookings", status_code=201)
async def create_bookings(room_id: str, request: Request):
    auth = request.headers.get("authorization")
    raw = await request.body()
    return await asyncio.to_thread(_create_bookings, room_id, auth, raw)


def _create_bookings(room_id, auth, raw):
    rid = parse_id(room_id)
    with LOCK:
        user = authenticate(auth)
        room = DB.execute("SELECT id FROM rooms WHERE id = ?", (rid,)).fetchone()
        if room is None:
            raise not_found()
        d = parse_body(raw)
        s = get_dt(d, "start", True)
        e = get_dt(d, "end", True)
        title = get_str(d, "title", 1, 100)
        private = get_bool(d, "private", False)
        weeks = get_int(d, "weeks", 1, 12, default=1)
        check_span(s, e)

        slots = []
        for k in range(weeks):
            ns = s + timedelta(days=7 * k)
            ne = e + timedelta(days=7 * k)
            ensure_room_free(rid, ns, ne, None)
            ensure_user_day(user["id"], ns, ne, None)
            slots.append((ns, ne))

        result = []
        for ns, ne in slots:
            cur = DB.execute(
                "INSERT INTO bookings (room_id, user_id, booked_by, start_at, end_at, "
                "title, private) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (rid, user["id"], user["username"], fmt_dt(ns), fmt_dt(ne),
                 title, 1 if private else 0),
            )
            result.append({
                "id": cur.lastrowid,
                "room_id": rid,
                "start": fmt_dt(ns),
                "end": fmt_dt(ne),
                "title": title,
                "private": private,
                "booked_by": user["username"],
            })
        DB.commit()
        return result


@app.get("/rooms/{room_id}/bookings")
async def room_bookings(room_id: str, request: Request):
    auth = request.headers.get("authorization")
    return await asyncio.to_thread(_room_bookings, room_id, auth, request.query_params)


def _room_bookings(room_id, auth, q):
    rid = parse_id(room_id)
    with LOCK:
        user = authenticate(auth)
        room = DB.execute("SELECT id FROM rooms WHERE id = ?", (rid,)).fetchone()
        if room is None:
            raise not_found()
        day = query_date(q, "date")
        rows = DB.execute(
            "SELECT * FROM bookings WHERE room_id = ? AND substr(start_at, 1, 10) = ? "
            "ORDER BY start_at, id",
            (rid, day),
        ).fetchall()
        return [booking_view(r, user["username"]) for r in rows]


@app.get("/bookings")
async def my_bookings(request: Request):
    auth = request.headers.get("authorization")
    return await asyncio.to_thread(_my_bookings, auth, request.query_params)


def _my_bookings(auth, q):
    with LOCK:
        user = authenticate(auth)
        sort = q.get("sort", "start")
        if sort not in ("start", "-start", "title"):
            raise bad("invalid sort")
        text = q.get("q")
        rows = DB.execute(
            "SELECT * FROM bookings WHERE user_id = ?", (user["id"],)
        ).fetchall()
    if text is not None and text != "":
        needle = text.casefold()
        rows = [r for r in rows if needle in r["title"].casefold()]
    if sort == "start":
        rows = sorted(rows, key=lambda r: (r["start_at"], r["id"]))
    elif sort == "-start":
        rows = sorted(rows, key=lambda r: (r["start_at"], r["id"]), reverse=True)
    else:
        rows = sorted(rows, key=lambda r: (r["title"], r["start_at"], r["id"]))
    return [booking_view(r, user["username"]) for r in rows]


@app.patch("/bookings/{booking_id}")
async def patch_booking(booking_id: str, request: Request):
    auth = request.headers.get("authorization")
    raw = await request.body()
    return await asyncio.to_thread(_patch_booking, booking_id, auth, raw)


def _patch_booking(booking_id, auth, raw):
    bid = parse_id(booking_id)
    with LOCK:
        user = authenticate(auth)
        b = DB.execute("SELECT * FROM bookings WHERE id = ?", (bid,)).fetchone()
        if b is None:
            raise not_found()
        if b["user_id"] != user["id"]:
            raise ApiError(403, "not your booking")
        d = parse_body(raw)
        s = get_dt(d, "start", False)
        if s is None:
            s = parse_dt(b["start_at"])
        e = get_dt(d, "end", False)
        if e is None:
            e = parse_dt(b["end_at"])
        title = get_str(d, "title", 1, 100, required=False, default=b["title"])
        private = get_bool(d, "private", bool(b["private"]))
        check_span(s, e)
        ensure_room_free(b["room_id"], s, e, bid)
        ensure_user_day(user["id"], s, e, bid)
        DB.execute(
            "UPDATE bookings SET start_at = ?, end_at = ?, title = ?, private = ? "
            "WHERE id = ?",
            (fmt_dt(s), fmt_dt(e), title, 1 if private else 0, bid),
        )
        DB.commit()
        row = DB.execute("SELECT * FROM bookings WHERE id = ?", (bid,)).fetchone()
        return booking_view(row, user["username"])


@app.delete("/bookings/{booking_id}", status_code=204)
async def delete_booking(booking_id: str, request: Request):
    auth = request.headers.get("authorization")
    return await asyncio.to_thread(_delete_booking, booking_id, auth)


def _delete_booking(booking_id, auth):
    bid = parse_id(booking_id)
    with LOCK:
        user = authenticate(auth)
        b = DB.execute("SELECT user_id FROM bookings WHERE id = ?", (bid,)).fetchone()
        if b is None:
            raise not_found()
        if b["user_id"] != user["id"]:
            raise ApiError(403, "not your booking")
        DB.execute("DELETE FROM bookings WHERE id = ?", (bid,))
        DB.commit()
    return Response(status_code=204)


# ---------------------------------------------------------------- screen

@app.get("/rooms/{room_id}/screen")
async def room_screen(room_id: str, request: Request):
    return await asyncio.to_thread(_room_screen, room_id, request.query_params)


def _room_screen(room_id, q):
    rid = parse_id(room_id)
    with LOCK:
        room = DB.execute("SELECT name FROM rooms WHERE id = ?", (rid,)).fetchone()
        if room is None:
            raise not_found()
        day = query_date(q, "date")
        rows = DB.execute(
            "SELECT * FROM bookings WHERE room_id = ? AND substr(start_at, 1, 10) = ? "
            "ORDER BY start_at, id",
            (rid, day),
        ).fetchall()
        name = room["name"]

    items = []
    for r in rows:
        title = "Private" if r["private"] else r["title"]
        items.append(
            "<tr><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>".format(
                html.escape(r["start_at"][11:16]),
                html.escape(r["end_at"][11:16]),
                html.escape(title),
                html.escape(r["booked_by"]),
            )
        )
    if items:
        body = (
            "<table>\n<tr><th>Start</th><th>End</th><th>Title</th><th>Booked by</th></tr>\n"
            + "\n".join(items)
            + "\n</table>"
        )
    else:
        body = "<p>No bookings on this day.</p>"

    page = (
        "<!DOCTYPE html>\n<html>\n<head><meta charset=\"utf-8\">"
        f"<title>{html.escape(name)}</title></head>\n<body>\n"
        f"<h1>{html.escape(name)}</h1>\n"
        f"<p>{html.escape(day)}</p>\n"
        f"{body}\n</body>\n</html>\n"
    )
    return HTMLResponse(content=page)


# ---------------------------------------------------------------- main

if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("usage: python3 main.py PORT DATADIR", file=sys.stderr)
        sys.exit(1)
    port = int(sys.argv[1])
    datadir = sys.argv[2]
    init_db(datadir)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
```