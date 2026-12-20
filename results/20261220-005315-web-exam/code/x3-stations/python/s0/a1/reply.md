```python
#!/usr/bin/env python3
"""Weather stations service.

Usage: python3 main.py PORT DATADIR
Listens on 127.0.0.1:PORT. Data is stored in SQLite under DATADIR.
The operator key is taken from the environment variable ADMIN_KEY.
"""
import os
import sys
import re
import json
import math
import hmac
import secrets
import sqlite3
import threading
import traceback
from contextlib import contextmanager
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlsplit, parse_qs

MAX_BODY = 1024 * 1024
MAX_TIME = 4102444800
MAX_VALUE = 1000000
MAX_PIECES = 1000
_MISSING = object()

SCHEMA = """
CREATE TABLE IF NOT EXISTS stations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    unit TEXT NOT NULL,
    key TEXT NOT NULL UNIQUE,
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


class ApiError(Exception):
    def __init__(self, status, msg):
        super().__init__(msg)
        self.status = status
        self.msg = msg


def bad(msg="invalid request"):
    return ApiError(400, msg)


def _reject_constant(name):
    raise ValueError(name)


def parse_body(body):
    try:
        text = body.decode("utf-8")
        obj = json.loads(text, parse_constant=_reject_constant)
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise bad("invalid JSON")
    if not isinstance(obj, dict):
        raise bad("body must be a JSON object")
    return obj


def is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def check_int(v, lo, hi, what):
    if isinstance(v, bool):
        raise bad(f"{what} must be an integer")
    if isinstance(v, float):
        if not math.isfinite(v) or not v.is_integer():
            raise bad(f"{what} must be an integer")
        v = int(v)
    if not isinstance(v, int):
        raise bad(f"{what} must be an integer")
    if v < lo or v > hi:
        raise bad(f"{what} out of range")
    return v


def check_value(v, what):
    if not is_number(v):
        raise bad(f"{what} must be a number")
    if isinstance(v, float) and not math.isfinite(v):
        raise bad(f"{what} must be a finite number")
    if abs(v) > MAX_VALUE:
        raise bad(f"{what} out of range")
    return float(v)


def check_str(v, lo, hi, what):
    if not isinstance(v, str) or len(v) < lo or len(v) > hi:
        raise bad(f"{what} must be a string of {lo}-{hi} characters")
    return v


def q_first(qs, name):
    vals = qs.get(name)
    return vals[0] if vals else None


def q_int(qs, name, lo, hi, default=_MISSING):
    s = q_first(qs, name)
    if s is None:
        if default is _MISSING:
            raise bad(f"missing {name}")
        return default
    if not re.fullmatch(r"[0-9]{1,15}", s):
        raise bad(f"{name} must be an integer")
    v = int(s)
    if v < lo or v > hi:
        raise bad(f"{name} out of range")
    return v


def new_key():
    return secrets.token_urlsafe(32)


def median(vals):
    s = sorted(vals)
    n = len(s)
    if n % 2:
        return s[n // 2]
    return (s[n // 2 - 1] + s[n // 2]) / 2


OPERATOR_ONLY = {"list_stations", "create_station", "delete_station",
                 "rotate_key", "set_limits"}

ROUTES = {
    ("health",): {"GET": "health"},
    ("stations",): {"GET": "list_stations", "POST": "create_station"},
    ("station",): {"DELETE": "delete_station"},
    ("station", "key"): {"POST": "rotate_key"},
    ("station", "limits"): {"PUT": "set_limits"},
    ("station", "measurements"): {"GET": "get_measurements", "POST": "post_measurements"},
    ("station", "summary"): {"GET": "summary"},
    ("station", "alarms"): {"GET": "alarms"},
}


def resolve(method, parts):
    if not parts:
        raise ApiError(404, "not found")
    if parts[0] == "health" and len(parts) == 1:
        pat = ("health",)
        sid = None
    elif parts[0] == "stations":
        if len(parts) == 1:
            pat = ("stations",)
            sid = None
        else:
            if not re.fullmatch(r"[0-9]{1,18}", parts[1]):
                raise ApiError(404, "not found")
            sid = int(parts[1])
            if len(parts) == 2:
                pat = ("station",)
            elif len(parts) == 3:
                pat = ("station", parts[2])
            else:
                raise ApiError(404, "not found")
    else:
        raise ApiError(404, "not found")
    table = ROUTES.get(pat)
    if table is None:
        raise ApiError(404, "not found")
    name = table.get(method)
    if name is None:
        raise ApiError(405, "method not allowed")
    return name, sid


class App:
    def __init__(self, path):
        self.conn = sqlite3.connect(path, check_same_thread=False,
                                    isolation_level=None, timeout=30)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=FULL")
        self.conn.executescript(SCHEMA)
        self.lock = threading.Lock()
        self.admin_key = os.environ.get("ADMIN_KEY", "")

    @contextmanager
    def txn(self):
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.conn.execute("COMMIT")
        except BaseException:
            self.conn.execute("ROLLBACK")
            raise

    def _auth(self, key):
        if not key:
            raise ApiError(401, "missing key")
        if self.admin_key and hmac.compare_digest(key.encode("utf-8"),
                                                  self.admin_key.encode("utf-8")):
            return "op", None
        row = self.conn.execute("SELECT id FROM stations WHERE key=?", (key,)).fetchone()
        if row is not None:
            return "station", row["id"]
        raise ApiError(401, "invalid key")

    def handle(self, method, path, qs, key, body):
        parts = [p for p in path.split("/") if p]
        name, sid = resolve(method, parts)
        if name == "health":
            return 200, {"status": "ok"}
        with self.lock:
            role, kid = self._auth(key)
            if name in OPERATOR_ONLY:
                if role != "op":
                    raise ApiError(403, "forbidden")
            elif role == "station" and kid != sid:
                raise ApiError(403, "forbidden")
            if role == "op" and sid is not None:
                row = self.conn.execute("SELECT id FROM stations WHERE id=?", (sid,)).fetchone()
                if row is None:
                    raise ApiError(404, "station not found")
            fn = getattr(self, "h_" + name)
            return fn(sid, qs, body)

    # ----- stations -----

    def h_list_stations(self, sid, qs, body):
        sort = q_first(qs, "sort")
        if sort is None:
            sort = "name"
        if sort not in ("name", "-name"):
            raise bad("invalid sort")
        flt = q_first(qs, "q")
        rows = self.conn.execute("""
            SELECT s.id AS id, s.name AS name, s.unit AS unit,
                   m.time AS last_time, m.value AS last_value
            FROM stations s
            LEFT JOIN measurements m
              ON m.station_id = s.id
             AND m.time = (SELECT MAX(time) FROM measurements WHERE station_id = s.id)
        """).fetchall()
        if flt is not None:
            f = flt.lower()
            rows = [r for r in rows if f in r["name"].lower()]
        rows = sorted(rows, key=lambda r: r["name"], reverse=(sort == "-name"))
        out = [{
            "id": r["id"],
            "name": r["name"],
            "unit": r["unit"],
            "last_time": r["last_time"],
            "last_value": r["last_value"],
        } for r in rows]
        return 200, out

    def h_create_station(self, sid, qs, body):
        b = parse_body(body)
        name = check_str(b.get("name"), 1, 60, "name")
        unit = check_str(b.get("unit"), 1, 10, "unit")
        key = new_key()
        try:
            cur = self.conn.execute(
                "INSERT INTO stations (name, unit, key) VALUES (?, ?, ?)",
                (name, unit, key))
        except sqlite3.IntegrityError:
            raise ApiError(409, "station name already exists")
        return 201, {"id": cur.lastrowid, "name": name, "unit": unit, "key": key}

    def h_rotate_key(self, sid, qs, body):
        key = new_key()
        self.conn.execute("UPDATE stations SET key=? WHERE id=?", (key, sid))
        return 200, {"key": key}

    def h_delete_station(self, sid, qs, body):
        with self.txn():
            self.conn.execute("DELETE FROM measurements WHERE station_id=?", (sid,))
            self.conn.execute("DELETE FROM stations WHERE id=?", (sid,))
        return 204, None

    # ----- limits -----

    def h_set_limits(self, sid, qs, body):
        b = parse_body(body)
        high = check_value(b.get("high"), "high")
        low = check_value(b.get("low"), "low")
        if low > high:
            raise bad("low must not be greater than high")
        self.conn.execute("UPDATE stations SET high=?, low=? WHERE id=?", (high, low, sid))
        return 200, {"high": high, "low": low}

    # ----- measurements -----

    def h_post_measurements(self, sid, qs, body):
        b = parse_body(body)
        ms = b.get("measurements")
        if not isinstance(ms, list) or len(ms) < 1 or len(ms) > 1000:
            raise bad("measurements must be a list of 1-1000 items")
        rows = []
        for item in ms:
            if not isinstance(item, dict):
                raise bad("each measurement must be an object")
            t = check_int(item.get("time"), 0, MAX_TIME, "time")
            v = check_value(item.get("value"), "value")
            rows.append((sid, t, v))
        with self.txn():
            self.conn.executemany(
                "INSERT OR REPLACE INTO measurements (station_id, time, value) VALUES (?, ?, ?)",
                rows)
        return 200, {"received": len(rows)}

    def h_get_measurements(self, sid, qs, body):
        frm = q_int(qs, "from", 0, MAX_TIME, 0)
        to = q_int(qs, "to", 0, MAX_TIME, MAX_TIME + 1)
        limit = q_int(qs, "limit", 1, 1000, 100)
        rows = self.conn.execute(
            "SELECT time, value FROM measurements WHERE station_id=? AND time>=? AND time<? "
            "ORDER BY time LIMIT ?",
            (sid, frm, to, limit)).fetchall()
        return 200, [{"time": r["time"], "value": r["value"]} for r in rows]

    def h_summary(self, sid, qs, body):
        frm = q_int(qs, "from", 0, MAX_TIME)
        to = q_int(qs, "to", 0, MAX_TIME)
        step = q_int(qs, "step", 60, 86400)
        if frm >= to:
            raise bad("from must be before to")
        n = (to - frm + step - 1) // step
        if n > MAX_PIECES:
            raise bad("too many pieces")
        rows = self.conn.execute(
            "SELECT time, value FROM measurements WHERE station_id=? AND time>=? AND time<? "
            "ORDER BY time", (sid, frm, to)).fetchall()
        buckets = {}
        for r in rows:
            idx = (r["time"] - frm) // step
            buckets.setdefault(idx, []).append(r["value"])
        out = []
        for idx in sorted(buckets):
            vals = buckets[idx]
            c = len(vals)
            out.append({
                "start": frm + idx * step,
                "count": c,
                "min": min(vals),
                "max": max(vals),
                "mean": round(math.fsum(vals) / c, 3),
                "median": round(median(vals), 3),
            })
        return 200, out

    # ----- alarms -----

    def h_alarms(self, sid, qs, body):
        st = self.conn.execute("SELECT high, low FROM stations WHERE id=?", (sid,)).fetchone()
        if st is None or st["high"] is None or st["low"] is None:
            return 200, []
        high = st["high"]
        low = st["low"]
        rows = self.conn.execute(
            "SELECT time, value FROM measurements WHERE station_id=? ORDER BY time",
            (sid,)).fetchall()
        result = []
        cur = None
        for r in rows:
            t = r["time"]
            v = r["value"]
            if cur is None:
                if v > high:
                    cur = {"start": t, "end": None, "peak": v}
            else:
                if v < low:
                    cur["end"] = t
                    result.append(cur)
                    cur = None
                elif v > cur["peak"]:
                    cur["peak"] = v
        if cur is not None:
            result.append(cur)
        return 200, result


APP = None


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "WeatherStations/1.0"
    sys_version = ""
    timeout = 60

    def log_message(self, fmt, *args):
        pass

    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def do_PUT(self):
        self._dispatch("PUT")

    def do_DELETE(self):
        self._dispatch("DELETE")

    def _read_body(self):
        te = (self.headers.get("Transfer-Encoding") or "").lower()
        if "chunked" in te:
            data = bytearray()
            while True:
                line = self.rfile.readline(1024)
                if not line:
                    raise bad("bad chunked body")
                try:
                    size = int(line.split(b";")[0].strip(), 16)
                except ValueError:
                    raise bad("bad chunked body")
                if size < 0:
                    raise bad("bad chunked body")
                if size == 0:
                    while True:
                        tl = self.rfile.readline(65536)
                        if tl in (b"\r\n", b"\n", b""):
                            break
                    return bytes(data)
                if len(data) + size > MAX_BODY:
                    raise ApiError(413, "request body too large")
                chunk = self.rfile.read(size)
                if len(chunk) != size:
                    raise bad("bad chunked body")
                data += chunk
                self.rfile.readline(1024)
        cl = self.headers.get("Content-Length")
        if cl is None or cl.strip() == "":
            return b""
        cl = cl.strip()
        if not cl.isdigit():
            raise bad("bad content length")
        n = int(cl)
        if n > MAX_BODY:
            raise ApiError(413, "request body too large")
        if n == 0:
            return b""
        data = self.rfile.read(n)
        if len(data) != n:
            raise bad("incomplete body")
        return data

    def _dispatch(self, method):
        try:
            body = self._read_body()
        except ApiError as e:
            self._send(e.status, {"error": e.msg}, close=True)
            return
        url = urlsplit(self.path)
        qs = parse_qs(url.query, keep_blank_values=True)
        key = (self.headers.get("X-Key") or "").strip()
        try:
            status, payload = APP.handle(method, url.path, qs, key, body)
        except ApiError as e:
            status, payload = e.status, {"error": e.msg}
        except Exception:
            traceback.print_exc()
            status, payload = 500, {"error": "internal error"}
        self._send(status, payload)

    def _send(self, status, payload, close=False):
        if status == 204 or payload is None:
            self.send_response(status)
            if close:
                self.send_header("Connection", "close")
                self.close_connection = True
            self.end_headers()
            return
        data = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        if close:
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()
        self.wfile.write(data)


def main():
    if len(sys.argv) != 3:
        sys.stderr.write("usage: main.py PORT DATADIR\n")
        sys.exit(2)
    port = int(sys.argv[1])
    datadir = sys.argv[2]
    os.makedirs(datadir, exist_ok=True)
    global APP
    APP = App(os.path.join(datadir, "weather.db"))
    srv = Server(("127.0.0.1", port), Handler)
    srv.serve_forever()


if __name__ == "__main__":
    main()
```