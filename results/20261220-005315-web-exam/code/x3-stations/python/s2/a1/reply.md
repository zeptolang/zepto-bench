```python
import hmac
import json
import math
import os
import re
import secrets
import sqlite3
import sys
import threading
from typing import Optional

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

MAX_BODY = 1_000_000
MAX_TIME = 4102444800
MAX_VALUE = 1_000_000
MAX_ID = 2**63 - 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS stations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    unit TEXT NOT NULL,
    key TEXT NOT NULL,
    high REAL,
    low REAL
);
CREATE TABLE IF NOT EXISTS measurements (
    station_id INTEGER NOT NULL,
    time INTEGER NOT NULL,
    value REAL NOT NULL,
    PRIMARY KEY (station_id, time)
) WITHOUT ROWID;
"""

app = FastAPI()
db: Optional[sqlite3.Connection] = None
db_lock = threading.Lock()
ADMIN_KEY = ""


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


@app.exception_handler(ApiError)
async def _api_error_handler(request, exc: ApiError):
    return JSONResponse({"error": exc.message}, status_code=exc.status)


@app.exception_handler(StarletteHTTPException)
async def _http_error_handler(request, exc: StarletteHTTPException):
    return JSONResponse(
        {"error": str(exc.detail)},
        status_code=exc.status_code,
        headers=exc.headers,
    )


def init_db(datadir: str) -> None:
    global db
    os.makedirs(datadir, exist_ok=True)
    path = os.path.join(datadir, "weather.db")
    db = sqlite3.connect(path, check_same_thread=False)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA synchronous=NORMAL")
    db.executescript(SCHEMA)
    db.commit()


def fetch(sql: str, params=()):
    with db_lock:
        return db.execute(sql, params).fetchall()


def station_exists(sid: int) -> bool:
    return bool(fetch("SELECT 1 FROM stations WHERE id = ?", (sid,)))


def parse_id(s: str) -> Optional[int]:
    if not re.fullmatch(r"[0-9]+", s):
        return None
    v = int(s)
    if v > MAX_ID:
        return None
    return v


def check_auth(request: Request, station_id: Optional[str], station_ok: bool) -> None:
    key = request.headers.get("x-key")
    if not key:
        raise ApiError(401, "missing X-Key header")
    if ADMIN_KEY and hmac.compare_digest(key.encode("utf-8"), ADMIN_KEY.encode("utf-8")):
        if station_id is not None:
            sid = parse_id(station_id)
            if sid is None or not station_exists(sid):
                raise ApiError(404, "station not found")
        return
    rows = fetch("SELECT id FROM stations WHERE key = ?", (key,))
    if not rows:
        raise ApiError(401, "unknown key")
    own = rows[0][0]
    if not station_ok or station_id is None or parse_id(station_id) != own:
        raise ApiError(403, "forbidden")


def _bad_const(name):
    raise ValueError("invalid constant " + name)


async def read_json_object(request: Request) -> dict:
    cl = request.headers.get("content-length")
    if cl is not None and cl.strip().isdigit() and int(cl) > MAX_BODY:
        raise ApiError(413, "request body too large")
    chunks = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > MAX_BODY:
            raise ApiError(413, "request body too large")
        chunks.append(chunk)
    raw = b"".join(chunks)
    try:
        data = json.loads(raw.decode("utf-8"), parse_constant=_bad_const)
    except (ValueError, RecursionError):
        raise ApiError(400, "invalid JSON")
    if not isinstance(data, dict):
        raise ApiError(400, "body must be a JSON object")
    return data


def as_int(v, lo: int, hi: int, name: str) -> int:
    if isinstance(v, bool):
        raise ApiError(400, f"invalid {name}")
    if isinstance(v, int):
        i = v
    elif isinstance(v, float) and v.is_integer():
        i = int(v)
    else:
        raise ApiError(400, f"invalid {name}")
    if not (lo <= i <= hi):
        raise ApiError(400, f"{name} out of range")
    return i


def as_num(v, lo, hi, name: str):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ApiError(400, f"invalid {name}")
    if isinstance(v, float) and not math.isfinite(v):
        raise ApiError(400, f"invalid {name}")
    if not (lo <= v <= hi):
        raise ApiError(400, f"{name} out of range")
    return v


def parse_query_int(s: str, lo: int, hi: int, name: str) -> int:
    if not re.fullmatch(r"-?[0-9]+", s):
        raise ApiError(400, f"invalid {name}")
    i = int(s)
    if not (lo <= i <= hi):
        raise ApiError(400, f"{name} out of range")
    return i


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.post("/stations")
async def create_station(request: Request):
    check_auth(request, None, False)
    body = await read_json_object(request)
    name = body.get("name")
    unit = body.get("unit")
    if not isinstance(name, str) or not (1 <= len(name) <= 60):
        raise ApiError(400, "invalid name")
    if not isinstance(unit, str) or not (1 <= len(unit) <= 10):
        raise ApiError(400, "invalid unit")
    key = secrets.token_urlsafe(32)
    try:
        with db_lock, db:
            cur = db.execute(
                "INSERT INTO stations (name, unit, key) VALUES (?, ?, ?)",
                (name, unit, key),
            )
            sid = cur.lastrowid
    except sqlite3.IntegrityError:
        raise ApiError(409, "station name already exists")
    return JSONResponse(
        {"id": sid, "name": name, "unit": unit, "key": key}, status_code=201
    )


@app.get("/stations")
async def list_stations(request: Request):
    check_auth(request, None, False)
    sort = request.query_params.get("sort", "name")
    if sort not in ("name", "-name"):
        raise ApiError(400, "invalid sort")
    q = request.query_params.get("q")
    rows = fetch(
        """
        SELECT s.id, s.name, s.unit,
               (SELECT m.time FROM measurements m WHERE m.station_id = s.id
                ORDER BY m.time DESC LIMIT 1),
               (SELECT m.value FROM measurements m WHERE m.station_id = s.id
                ORDER BY m.time DESC LIMIT 1)
        FROM stations s
        """
    )
    needle = q.lower() if q is not None else None
    items = []
    for sid, name, unit, lt, lv in rows:
        if needle is not None and needle not in name.lower():
            continue
        items.append(
            {
                "id": sid,
                "name": name,
                "unit": unit,
                "last_time": lt,
                "last_value": lv,
            }
        )
    items.sort(key=lambda x: x["name"], reverse=(sort == "-name"))
    return items


@app.post("/stations/{station_id}/key")
async def new_key(station_id: str, request: Request):
    check_auth(request, station_id, False)
    sid = parse_id(station_id)
    key = secrets.token_urlsafe(32)
    with db_lock, db:
        db.execute("UPDATE stations SET key = ? WHERE id = ?", (key, sid))
    return {"key": key}


@app.delete("/stations/{station_id}")
async def delete_station(station_id: str, request: Request):
    check_auth(request, station_id, False)
    sid = parse_id(station_id)
    with db_lock, db:
        db.execute("DELETE FROM measurements WHERE station_id = ?", (sid,))
        db.execute("DELETE FROM stations WHERE id = ?", (sid,))
    return Response(status_code=204)


@app.post("/stations/{station_id}/measurements")
async def post_measurements(station_id: str, request: Request):
    check_auth(request, station_id, True)
    sid = parse_id(station_id)
    body = await read_json_object(request)
    items = body.get("measurements")
    if not isinstance(items, list) or not (1 <= len(items) <= 1000):
        raise ApiError(400, "measurements must be a list of 1 to 1000 items")
    latest = {}
    for it in items:
        if not isinstance(it, dict):
            raise ApiError(400, "invalid measurement")
        t = as_int(it.get("time"), 0, MAX_TIME, "time")
        v = as_num(it.get("value"), -MAX_VALUE, MAX_VALUE, "value")
        latest[t] = float(v)
    with db_lock, db:
        db.executemany(
            "INSERT OR REPLACE INTO measurements (station_id, time, value) VALUES (?, ?, ?)",
            [(sid, t, v) for t, v in latest.items()],
        )
    return {"received": len(items)}


@app.get("/stations/{station_id}/measurements")
async def get_measurements(station_id: str, request: Request):
    check_auth(request, station_id, True)
    sid = parse_id(station_id)
    qp = request.query_params
    f_raw = qp.get("from")
    t_raw = qp.get("to")
    l_raw = qp.get("limit")
    frm = parse_query_int(f_raw, 0, MAX_TIME, "from") if f_raw is not None else None
    til = parse_query_int(t_raw, 0, MAX_TIME, "to") if t_raw is not None else None
    limit = parse_query_int(l_raw, 1, 1000, "limit") if l_raw is not None else 100
    sql = "SELECT time, value FROM measurements WHERE station_id = ?"
    params = [sid]
    if frm is not None:
        sql += " AND time >= ?"
        params.append(frm)
    if til is not None:
        sql += " AND time < ?"
        params.append(til)
    sql += " ORDER BY time LIMIT ?"
    params.append(limit)
    rows = fetch(sql, params)
    return [{"time": t, "value": v} for t, v in rows]


@app.get("/stations/{station_id}/summary")
async def get_summary(station_id: str, request: Request):
    check_auth(request, station_id, True)
    sid = parse_id(station_id)
    qp = request.query_params
    f_raw = qp.get("from")
    t_raw = qp.get("to")
    s_raw = qp.get("step")
    if f_raw is None or t_raw is None or s_raw is None:
        raise ApiError(400, "from, to and step are required")
    frm = parse_query_int(f_raw, 0, MAX_TIME, "from")
    til = parse_query_int(t_raw, 0, MAX_TIME, "to")
    step = parse_query_int(s_raw, 60, 86400, "step")
    if frm >= til:
        raise ApiError(400, "from must be before to")
    pieces = (til - frm + step - 1) // step
    if pieces > 1000:
        raise ApiError(400, "too many pieces")
    rows = fetch(
        "SELECT time, value FROM measurements "
        "WHERE station_id = ? AND time >= ? AND time < ? ORDER BY time",
        (sid, frm, til),
    )
    buckets = {}
    for t, v in rows:
        buckets.setdefault((t - frm) // step, []).append(v)
    out = []
    for idx in sorted(buckets):
        vals = sorted(buckets[idx])
        n = len(vals)
        if n % 2:
            med = vals[n // 2]
        else:
            med = (vals[n // 2 - 1] + vals[n // 2]) / 2
        out.append(
            {
                "start": frm + idx * step,
                "count": n,
                "min": vals[0],
                "max": vals[-1],
                "mean": round(math.fsum(vals) / n, 3),
                "median": round(med, 3),
            }
        )
    return out


@app.put("/stations/{station_id}/limits")
async def put_limits(station_id: str, request: Request):
    check_auth(request, station_id, False)
    sid = parse_id(station_id)
    body = await read_json_object(request)
    high = as_num(body.get("high"), -MAX_VALUE, MAX_VALUE, "high")
    low = as_num(body.get("low"), -MAX_VALUE, MAX_VALUE, "low")
    if low > high:
        raise ApiError(400, "low must not be greater than high")
    with db_lock, db:
        db.execute(
            "UPDATE stations SET high = ?, low = ? WHERE id = ?",
            (float(high), float(low), sid),
        )
    return {"high": high, "low": low}


@app.get("/stations/{station_id}/alarms")
async def get_alarms(station_id: str, request: Request):
    check_auth(request, station_id, True)
    sid = parse_id(station_id)
    rows = fetch("SELECT high, low FROM stations WHERE id = ?", (sid,))
    if not rows:
        raise ApiError(404, "station not found")
    high, low = rows[0]
    if high is None or low is None:
        return []
    meas = fetch(
        "SELECT time, value FROM measurements WHERE station_id = ? ORDER BY time",
        (sid,),
    )
    alarms = []
    cur = None
    for t, v in meas:
        if cur is None:
            if v > high:
                cur = {"start": t, "end": None, "peak": v}
        else:
            if v > cur["peak"]:
                cur["peak"] = v
            if v < low:
                cur["end"] = t
                alarms.append(cur)
                cur = None
    if cur is not None:
        alarms.append(cur)
    return alarms


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print("usage: python3 main.py PORT DATADIR", file=sys.stderr)
        sys.exit(1)
    port = int(sys.argv[1])
    datadir = sys.argv[2]
    ADMIN_KEY = os.environ.get("ADMIN_KEY", "")
    init_db(datadir)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
```