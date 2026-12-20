```python
import os
import sys
import re
import json
import math
import hmac
import secrets
import sqlite3
from typing import Optional

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

MAX_BODY = 1_000_000
MIN_TIME = 0
MAX_TIME = 4102444800
MAX_VALUE = 1_000_000

ADMIN_KEY = os.environ.get("ADMIN_KEY", "")
DB: Optional[sqlite3.Connection] = None
INT_RE = re.compile(r"-?[0-9]+")
ID_RE = re.compile(r"[0-9]{1,18}")
_MISSING = object()


class ApiError(Exception):
    def __init__(self, status: int, msg: str):
        super().__init__(msg)
        self.status = status
        self.msg = msg


def err(status: int, msg: str):
    raise ApiError(status, msg)


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


@app.exception_handler(ApiError)
async def _api_error_handler(request: Request, exc: ApiError):
    return JSONResponse({"error": exc.msg}, status_code=exc.status)


@app.exception_handler(StarletteHTTPException)
async def _http_error_handler(request: Request, exc: StarletteHTTPException):
    return JSONResponse({"error": str(exc.detail)}, status_code=exc.status_code)


# ---------------------------------------------------------------- database

def init_db(datadir: str) -> sqlite3.Connection:
    os.makedirs(datadir, exist_ok=True)
    conn = sqlite3.connect(
        os.path.join(datadir, "weather.db"),
        check_same_thread=False,
        isolation_level=None,
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS stations(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            unit TEXT NOT NULL,
            key TEXT NOT NULL UNIQUE,
            high REAL,
            low REAL
        );
        CREATE TABLE IF NOT EXISTS measurements(
            station_id INTEGER NOT NULL,
            time INTEGER NOT NULL,
            value REAL NOT NULL,
            PRIMARY KEY(station_id, time)
        ) WITHOUT ROWID;
        """
    )
    return conn


# ---------------------------------------------------------------- helpers

def _bad_const(_):
    raise ValueError("bad constant")


def is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def is_num(v) -> bool:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return False
    if isinstance(v, float) and not math.isfinite(v):
        return False
    return True


def parse_id(s: str) -> int:
    if ID_RE.fullmatch(s):
        return int(s)
    return -1


def new_key() -> str:
    return secrets.token_urlsafe(24)


def auth(request: Request):
    key = request.headers.get("x-key")
    if not key:
        err(401, "missing key")
    if ADMIN_KEY and hmac.compare_digest(key.encode(), ADMIN_KEY.encode()):
        return True, None
    row = DB.execute("SELECT id FROM stations WHERE key = ?", (key,)).fetchone()
    if row is None:
        err(401, "unknown key")
    return False, row["id"]


def require_admin(request: Request):
    is_admin, _ = auth(request)
    if not is_admin:
        err(403, "forbidden")


def require_station(request: Request, sid: int):
    is_admin, own = auth(request)
    if is_admin:
        return
    if own != sid:
        err(403, "forbidden")


def ensure_station(sid: int):
    row = DB.execute(
        "SELECT id, high, low FROM stations WHERE id = ?", (sid,)
    ).fetchone()
    if row is None:
        err(404, "station not found")
    return row


async def read_json(request: Request) -> dict:
    body = await request.body()
    if len(body) > MAX_BODY:
        err(413, "body too large")
    try:
        data = json.loads(body, parse_constant=_bad_const)
    except Exception:
        err(400, "invalid JSON")
    if not isinstance(data, dict):
        err(400, "body must be a JSON object")
    return data


def v_str(d: dict, key: str, minlen: int, maxlen: int) -> str:
    v = d.get(key)
    if not isinstance(v, str):
        err(400, f"{key} must be a string")
    if not (minlen <= len(v) <= maxlen):
        err(400, f"{key} must be {minlen}-{maxlen} characters")
    return v


def v_time(v, name: str = "time") -> int:
    if not is_int(v) or not (MIN_TIME <= v <= MAX_TIME):
        err(400, f"{name} must be an integer time")
    return v


def v_value(v, name: str = "value"):
    if not is_num(v) or not (-MAX_VALUE <= v <= MAX_VALUE):
        err(400, f"{name} must be a number in range")
    return v


def q_int(qp, name: str, lo: int, hi: int, required: bool = False, default=None):
    raw = qp.get(name)
    if raw is None:
        if required:
            err(400, f"{name} is required")
        return default
    if not INT_RE.fullmatch(raw):
        err(400, f"{name} must be an integer")
    v = int(raw)
    if not (lo <= v <= hi):
        err(400, f"{name} out of range")
    return v


# ---------------------------------------------------------------- health

@app.get("/health")
async def health():
    return {"status": "ok"}


# ---------------------------------------------------------------- stations

@app.post("/stations")
async def create_station(request: Request):
    require_admin(request)
    d = await read_json(request)
    name = v_str(d, "name", 1, 60)
    unit = v_str(d, "unit", 1, 10)
    key = new_key()
    try:
        cur = DB.execute(
            "INSERT INTO stations(name, unit, key) VALUES (?, ?, ?)",
            (name, unit, key),
        )
    except sqlite3.IntegrityError:
        err(409, "station name already exists")
    return JSONResponse(
        {"id": cur.lastrowid, "name": name, "unit": unit, "key": key},
        status_code=201,
    )


@app.get("/stations")
async def list_stations(request: Request):
    require_admin(request)
    qp = request.query_params
    sort = qp.get("sort", "name")
    if sort not in ("name", "-name"):
        err(400, "sort must be name or -name")
    q = qp.get("q")
    rows = DB.execute(
        """
        SELECT s.id, s.name, s.unit,
            (SELECT time FROM measurements m WHERE m.station_id = s.id
                ORDER BY time DESC LIMIT 1) AS last_time,
            (SELECT value FROM measurements m WHERE m.station_id = s.id
                ORDER BY time DESC LIMIT 1) AS last_value
        FROM stations s
        """
    ).fetchall()
    items = []
    for r in rows:
        if q is not None and q.lower() not in r["name"].lower():
            continue
        items.append(
            {
                "id": r["id"],
                "name": r["name"],
                "unit": r["unit"],
                "last_time": r["last_time"],
                "last_value": r["last_value"],
            }
        )
    items.sort(key=lambda x: x["name"], reverse=(sort == "-name"))
    return items


@app.post("/stations/{sid}/key")
async def rotate_key(sid: str, request: Request):
    require_admin(request)
    sid_i = parse_id(sid)
    ensure_station(sid_i)
    key = new_key()
    DB.execute("UPDATE stations SET key = ? WHERE id = ?", (key, sid_i))
    return {"key": key}


@app.delete("/stations/{sid}")
async def delete_station(sid: str, request: Request):
    require_admin(request)
    sid_i = parse_id(sid)
    ensure_station(sid_i)
    DB.execute("BEGIN IMMEDIATE")
    try:
        DB.execute("DELETE FROM measurements WHERE station_id = ?", (sid_i,))
        DB.execute("DELETE FROM stations WHERE id = ?", (sid_i,))
        DB.execute("COMMIT")
    except Exception:
        DB.execute("ROLLBACK")
        raise
    return Response(status_code=204)


# ---------------------------------------------------------------- measurements

@app.post("/stations/{sid}/measurements")
async def post_measurements(sid: str, request: Request):
    sid_i = parse_id(sid)
    require_station(request, sid_i)
    ensure_station(sid_i)
    d = await read_json(request)
    ms = d.get("measurements")
    if not isinstance(ms, list) or not (1 <= len(ms) <= 1000):
        err(400, "measurements must be a list of 1-1000 items")
    latest = {}
    for m in ms:
        if not isinstance(m, dict):
            err(400, "each measurement must be an object")
        t = v_time(m.get("time"))
        v = v_value(m.get("value"))
        latest[t] = float(v)
    DB.execute("BEGIN IMMEDIATE")
    try:
        DB.executemany(
            "INSERT OR REPLACE INTO measurements(station_id, time, value) VALUES (?, ?, ?)",
            [(sid_i, t, v) for t, v in latest.items()],
        )
        DB.execute("COMMIT")
    except Exception:
        DB.execute("ROLLBACK")
        raise
    return {"received": len(ms)}


@app.get("/stations/{sid}/measurements")
async def get_measurements(sid: str, request: Request):
    sid_i = parse_id(sid)
    require_station(request, sid_i)
    ensure_station(sid_i)
    qp = request.query_params
    frm = q_int(qp, "from", MIN_TIME, MAX_TIME)
    to = q_int(qp, "to", MIN_TIME, MAX_TIME)
    limit = q_int(qp, "limit", 1, 1000, default=100)
    sql = "SELECT time, value FROM measurements WHERE station_id = ?"
    params = [sid_i]
    if frm is not None:
        sql += " AND time >= ?"
        params.append(frm)
    if to is not None:
        sql += " AND time < ?"
        params.append(to)
    sql += " ORDER BY time ASC LIMIT ?"
    params.append(limit)
    rows = DB.execute(sql, params).fetchall()
    return [{"time": r["time"], "value": r["value"]} for r in rows]


@app.get("/stations/{sid}/summary")
async def get_summary(sid: str, request: Request):
    sid_i = parse_id(sid)
    require_station(request, sid_i)
    ensure_station(sid_i)
    qp = request.query_params
    frm = q_int(qp, "from", MIN_TIME, MAX_TIME, required=True)
    to = q_int(qp, "to", MIN_TIME, MAX_TIME, required=True)
    step = q_int(qp, "step", 60, 86400, required=True)
    if frm >= to:
        err(400, "from must be before to")
    pieces = (to - frm + step - 1) // step
    if pieces > 1000:
        err(400, "too many pieces")
    rows = DB.execute(
        "SELECT time, value FROM measurements "
        "WHERE station_id = ? AND time >= ? AND time < ? ORDER BY time",
        (sid_i, frm, to),
    ).fetchall()
    buckets = {}
    for r in rows:
        k = (r["time"] - frm) // step
        buckets.setdefault(k, []).append(r["value"])
    out = []
    for k in sorted(buckets):
        vals = sorted(buckets[k])
        n = len(vals)
        mean = math.fsum(vals) / n
        if n % 2 == 1:
            median = vals[n // 2]
        else:
            median = (vals[n // 2 - 1] + vals[n // 2]) / 2
        out.append(
            {
                "start": frm + k * step,
                "count": n,
                "min": vals[0],
                "max": vals[-1],
                "mean": round(mean, 3),
                "median": round(median, 3),
            }
        )
    return out


# ---------------------------------------------------------------- alarms

@app.put("/stations/{sid}/limits")
async def put_limits(sid: str, request: Request):
    require_admin(request)
    sid_i = parse_id(sid)
    ensure_station(sid_i)
    d = await read_json(request)
    high = v_value(d.get("high"), "high")
    low = v_value(d.get("low"), "low")
    if low > high:
        err(400, "low must not be greater than high")
    DB.execute(
        "UPDATE stations SET high = ?, low = ? WHERE id = ?",
        (float(high), float(low), sid_i),
    )
    return {"high": high, "low": low}


@app.get("/stations/{sid}/alarms")
async def get_alarms(sid: str, request: Request):
    sid_i = parse_id(sid)
    require_station(request, sid_i)
    st = ensure_station(sid_i)
    if st["high"] is None or st["low"] is None:
        return []
    high = st["high"]
    low = st["low"]
    rows = DB.execute(
        "SELECT time, value FROM measurements WHERE station_id = ? ORDER BY time",
        (sid_i,),
    ).fetchall()
    out = []
    cur = None
    for r in rows:
        t = r["time"]
        v = r["value"]
        if cur is None:
            if v > high:
                cur = {"start": t, "end": None, "peak": v}
        else:
            if v > cur["peak"]:
                cur["peak"] = v
            if v < low:
                cur["end"] = t
                out.append(cur)
                cur = None
    if cur is not None:
        out.append(cur)
    return out


# ---------------------------------------------------------------- main

if __name__ == "__main__":
    port = int(sys.argv[1])
    datadir = sys.argv[2]
    DB = init_db(datadir)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
```