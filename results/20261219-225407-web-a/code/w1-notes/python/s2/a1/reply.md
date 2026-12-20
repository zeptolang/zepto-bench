```python
#!/usr/bin/env python3
"""Notes service: accounts, personal notes and read-only sharing.

Usage: python3 main.py PORT DATADIR
"""

import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import sys
import threading
import time
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MAX_BODY = 1_000_000
MAX_INT = 2 ** 63 - 1
PBKDF2_ITERATIONS = 100_000

ANY = object()  # path placeholder for an arbitrary segment

USERNAME_RE = re.compile(r"[A-Za-z0-9_]{3,30}")
DIGITS_RE = re.compile(r"[0-9]+")
BEARER_RE = re.compile(r"Bearer +(\S+)", re.IGNORECASE)

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    salt TEXT NOT NULL,
    pwhash TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tokens (
    token TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL,
    created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    text TEXT NOT NULL,
    tag TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS shares (
    note_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    PRIMARY KEY (note_id, user_id)
);
"""

NOTE_SELECT = (
    "SELECT n.id AS id, n.owner_id AS owner_id, n.title AS title, n.text AS text, "
    "n.tag AS tag, n.created_at AS created_at, n.updated_at AS updated_at, "
    "u.username AS owner_name FROM notes n JOIN users u ON u.id = n.owner_id"
)


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


def now_ms():
    return int(time.time() * 1000)


def hash_password(password, salt=None):
    if salt is None:
        salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8", "surrogatepass"), salt, PBKDF2_ITERATIONS
    )
    return salt.hex(), dk.hex()


def verify_password(password, salt_hex, hash_hex):
    _, h = hash_password(password, bytes.fromhex(salt_hex))
    return hmac.compare_digest(h, hash_hex)


def parse_uint(s):
    """Return the non-negative integer for a plain digit string, else None."""
    if s is None or not DIGITS_RE.fullmatch(s):
        return None
    if len(s) > 18:
        return 10 ** 18
    return int(s)


def parse_id(s):
    v = parse_uint(s)
    if v is None or v > MAX_INT:
        return None
    return v


def parse_body(raw):
    """The body must be a JSON object."""
    try:
        obj = json.loads(raw.decode("utf-8"))
    except Exception:
        raise ApiError(400, "body must be valid JSON")
    if not isinstance(obj, dict):
        raise ApiError(400, "body must be a JSON object")
    return obj


def get_str(body, key, lo=0, hi=None, required=False, default=None):
    if key not in body:
        if required:
            raise ApiError(400, "missing field: " + key)
        return default
    v = body[key]
    if not isinstance(v, str):
        raise ApiError(400, "field must be a string: " + key)
    try:
        v.encode("utf-8")
    except UnicodeEncodeError:
        raise ApiError(400, "invalid characters in field: " + key)
    if len(v) < lo or (hi is not None and len(v) > hi):
        raise ApiError(400, "field out of range: " + key)
    return v


def note_out(row):
    return {
        "id": row["id"],
        "title": row["title"],
        "text": row["text"],
        "tag": row["tag"],
        "owner": row["owner_name"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


# (pattern, {method: handler name}, public)
ROUTES = [
    (("health",), {"GET": "h_health"}, True),
    (("register",), {"POST": "h_register"}, True),
    (("login",), {"POST": "h_login"}, True),
    (("logout",), {"POST": "h_logout"}, False),
    (("me",), {"GET": "h_me"}, False),
    (("notes",), {"GET": "h_list_notes", "POST": "h_create_note"}, False),
    (("notes", ANY), {"GET": "h_get_note", "PUT": "h_update_note",
                      "DELETE": "h_delete_note"}, False),
    (("notes", ANY, "shares"), {"GET": "h_list_shares", "POST": "h_add_share"}, False),
    (("notes", ANY, "shares", ANY), {"DELETE": "h_remove_share"}, False),
    (("shared",), {"GET": "h_shared"}, False),
]


class App:
    def __init__(self, db_path):
        self.lock = threading.RLock()
        self.db = sqlite3.connect(db_path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self.db.commit()

    # ----- database helpers (always called with self.lock held) -----

    def _one(self, sql, args=()):
        return self.db.execute(sql, args).fetchone()

    def _all(self, sql, args=()):
        return self.db.execute(sql, args).fetchall()

    def _write(self, sql, args=()):
        cur = self.db.execute(sql, args)
        self.db.commit()
        return cur

    def _note_row(self, note_id):
        return self._one(NOTE_SELECT + " WHERE n.id = ?", (note_id,))

    def _access(self, user, note_id_str, need_owner=False):
        nid = parse_id(note_id_str)
        row = self._note_row(nid) if nid is not None else None
        if row is None:
            raise ApiError(404, "note not found")
        if row["owner_id"] == user["id"]:
            return row
        shared = self._one(
            "SELECT 1 FROM shares WHERE note_id = ? AND user_id = ?",
            (row["id"], user["id"]),
        )
        if shared is None:
            raise ApiError(404, "note not found")
        if need_owner:
            raise ApiError(403, "forbidden")
        return row

    def _authenticate(self, header):
        m = BEARER_RE.fullmatch((header or "").strip())
        if not m:
            raise ApiError(401, "unauthorized")
        token = m.group(1)
        user = self._one(
            "SELECT u.id AS id, u.username AS username FROM tokens t "
            "JOIN users u ON u.id = t.user_id WHERE t.token = ?",
            (token,),
        )
        if user is None:
            raise ApiError(401, "unauthorized")
        return user, token

    # ----- dispatch -----

    @staticmethod
    def _match(parts):
        for pattern, methods, public in ROUTES:
            if len(pattern) != len(parts):
                continue
            args = []
            for p, s in zip(pattern, parts):
                if p is ANY:
                    args.append(s)
                elif p != s:
                    break
            else:
                return methods, args, public
        return None

    def handle(self, method, raw_path, auth_header, raw_body, too_large):
        path, _, query = raw_path.partition("?")
        parts = [urllib.parse.unquote(p) for p in path.split("/")]
        if len(parts) < 2 or parts[0] != "":
            raise ApiError(404, "not found")
        parts = parts[1:]
        match = self._match(parts)
        if match is None:
            raise ApiError(404, "not found")
        methods, args, public = match
        with self.lock:
            user = token = None
            if not public:
                user, token = self._authenticate(auth_header)
            if too_large:
                raise ApiError(413, "request body too large")
            if method not in methods:
                raise ApiError(405, "method not allowed")
            handler = getattr(self, methods[method])
            return handler(user, token, args, query, raw_body)

    # ----- accounts -----

    def h_health(self, user, token, args, query, raw):
        return 200, {"status": "ok"}

    def h_register(self, user, token, args, query, raw):
        body = parse_body(raw)
        username = get_str(body, "username", required=True)
        password = get_str(body, "password", 8, 200, required=True)
        if not USERNAME_RE.fullmatch(username):
            raise ApiError(400, "invalid username")
        if self._one("SELECT 1 FROM users WHERE username = ?", (username,)) is not None:
            raise ApiError(409, "username taken")
        salt, pwhash = hash_password(password)
        try:
            cur = self._write(
                "INSERT INTO users(username, salt, pwhash) VALUES(?, ?, ?)",
                (username, salt, pwhash),
            )
        except sqlite3.IntegrityError:
            raise ApiError(409, "username taken")
        return 201, {"id": cur.lastrowid, "username": username}

    def h_login(self, user, token, args, query, raw):
        body = parse_body(raw)
        username = get_str(body, "username", required=True)
        password = get_str(body, "password", required=True)
        row = self._one("SELECT * FROM users WHERE username = ?", (username,))
        if row is None or not verify_password(password, row["salt"], row["pwhash"]):
            raise ApiError(401, "invalid username or password")
        new_token = secrets.token_urlsafe(32)
        self._write(
            "INSERT INTO tokens(token, user_id, created_at) VALUES(?, ?, ?)",
            (new_token, row["id"], now_ms()),
        )
        return 200, {"token": new_token}

    def h_logout(self, user, token, args, query, raw):
        self._write("DELETE FROM tokens WHERE token = ?", (token,))
        return 204, None

    def h_me(self, user, token, args, query, raw):
        return 200, {"id": user["id"], "username": user["username"]}

    # ----- notes -----

    def h_list_notes(self, user, token, args, query, raw):
        params = urllib.parse.parse_qs(query, keep_blank_values=True)

        def param(name):
            vals = params.get(name)
            return vals[0] if vals else None

        q = param("q")
        tag = param("tag")

        sort = param("sort")
        if sort is None:
            sort = "created_at"
        if sort not in ("created_at", "updated_at", "title"):
            raise ApiError(400, "invalid sort")

        order = param("order")
        if order is None:
            order = "asc"
        if order not in ("asc", "desc"):
            raise ApiError(400, "invalid order")

        limit_s = param("limit")
        if limit_s is None:
            limit = 50
        else:
            limit = parse_uint(limit_s)
            if limit is None or limit < 1 or limit > 100:
                raise ApiError(400, "invalid limit")

        offset_s = param("offset")
        if offset_s is None:
            offset = 0
        else:
            offset = parse_uint(offset_s)
            if offset is None:
                raise ApiError(400, "invalid offset")

        rows = self._all(NOTE_SELECT + " WHERE n.owner_id = ?", (user["id"],))
        if q is not None:
            needle = q.casefold()
            rows = [
                r for r in rows
                if needle in r["title"].casefold() or needle in r["text"].casefold()
            ]
        if tag is not None:
            rows = [r for r in rows if r["tag"] == tag]
        rows.sort(key=lambda r: (r[sort], r["id"]), reverse=(order == "desc"))
        page = rows[offset:offset + limit]
        return 200, {"notes": [note_out(r) for r in page]}

    def h_create_note(self, user, token, args, query, raw):
        body = parse_body(raw)
        title = get_str(body, "title", 1, 200, required=True)
        text = get_str(body, "text", 0, 10000, default="")
        tag = get_str(body, "tag", 0, 30, default="")
        ts = now_ms()
        cur = self._write(
            "INSERT INTO notes(owner_id, title, text, tag, created_at, updated_at) "
            "VALUES(?, ?, ?, ?, ?, ?)",
            (user["id"], title, text, tag, ts, ts),
        )
        return 201, note_out(self._note_row(cur.lastrowid))

    def h_get_note(self, user, token, args, query, raw):
        row = self._access(user, args[0])
        return 200, note_out(row)

    def h_update_note(self, user, token, args, query, raw):
        row = self._access(user, args[0], need_owner=True)
        body = parse_body(raw)
        title = get_str(body, "title", 1, 200, default=row["title"])
        text = get_str(body, "text", 0, 10000, default=row["text"])
        tag = get_str(body, "tag", 0, 30, default=row["tag"])
        self._write(
            "UPDATE notes SET title = ?, text = ?, tag = ?, updated_at = ? WHERE id = ?",
            (title, text, tag, now_ms(), row["id"]),
        )
        return 200, note_out(self._note_row(row["id"]))

    def h_delete_note(self, user, token, args, query, raw):
        row = self._access(user, args[0], need_owner=True)
        self._write("DELETE FROM shares WHERE note_id = ?", (row["id"],))
        self._write("DELETE FROM notes WHERE id = ?", (row["id"],))
        return 204, None

    # ----- sharing -----

    def h_list_shares(self, user, token, args, query, raw):
        row = self._access(user, args[0], need_owner=True)
        rows = self._all(
            "SELECT u.username AS username FROM shares s JOIN users u ON u.id = s.user_id "
            "WHERE s.note_id = ? ORDER BY s.rowid",
            (row["id"],),
        )
        return 200, {"usernames": [r["username"] for r in rows]}

    def h_add_share(self, user, token, args, query, raw):
        row = self._access(user, args[0], need_owner=True)
        body = parse_body(raw)
        username = get_str(body, "username", required=True)
        if username == user["username"]:
            raise ApiError(400, "cannot share a note with its owner")
        target = self._one("SELECT id, username FROM users WHERE username = ?", (username,))
        if target is None:
            raise ApiError(404, "user not found")
        self._write(
            "INSERT OR IGNORE INTO shares(note_id, user_id) VALUES(?, ?)",
            (row["id"], target["id"]),
        )
        return 201, {"username": target["username"]}

    def h_remove_share(self, user, token, args, query, raw):
        row = self._access(user, args[0], need_owner=True)
        target = self._one("SELECT id FROM users WHERE username = ?", (args[1],))
        if target is None:
            raise ApiError(404, "share not found")
        cur = self._write(
            "DELETE FROM shares WHERE note_id = ? AND user_id = ?",
            (row["id"], target["id"]),
        )
        if cur.rowcount == 0:
            raise ApiError(404, "share not found")
        return 204, None

    def h_shared(self, user, token, args, query, raw):
        rows = self._all(
            "SELECT n.id AS id, n.owner_id AS owner_id, n.title AS title, n.text AS text, "
            "n.tag AS tag, n.created_at AS created_at, n.updated_at AS updated_at, "
            "u.username AS owner_name FROM shares s "
            "JOIN notes n ON n.id = s.note_id "
            "JOIN users u ON u.id = n.owner_id "
            "WHERE s.user_id = ? ORDER BY n.id",
            (user["id"],),
        )
        return 200, {"notes": [note_out(r) for r in rows]}


class Handler(BaseHTTPRequestHandler):
    server_version = "NotesService/1.0"
    sys_version = ""

    def log_message(self, format, *args):
        pass

    def _read_body(self):
        """Read (and drain) the whole body. Returns (raw_bytes, too_large)."""
        limit = MAX_BODY
        te = (self.headers.get("Transfer-Encoding") or "").lower()
        if "chunked" in te:
            parts = []
            total = 0
            too_large = False
            while True:
                line = self.rfile.readline(65537)
                if not line:
                    break
                size = int(line.split(b";")[0].strip() or b"0", 16)
                if size == 0:
                    while True:
                        trailer = self.rfile.readline(65537)
                        if not trailer or trailer in (b"\r\n", b"\n"):
                            break
                    break
                chunk = self.rfile.read(size)
                self.rfile.readline(65537)
                total += len(chunk)
                if total <= limit:
                    parts.append(chunk)
                else:
                    too_large = True
            if too_large:
                return b"", True
            return b"".join(parts), False

        cl = self.headers.get("Content-Length")
        if not cl:
            return b"", False
        try:
            n = int(cl)
        except ValueError:
            return b"", False
        if n <= 0:
            return b"", False
        if n > limit:
            remaining = n
            while remaining > 0:
                chunk = self.rfile.read(min(65536, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
            return b"", True
        return self.rfile.read(n), False

    def _respond(self, status, payload):
        if status == 204 or payload is None:
            self.send_response(status)
            self.end_headers()
            return
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _process(self, method):
        try:
            raw, too_large = self._read_body()
        except Exception:
            self.close_connection = True
            return
        try:
            status, payload = self.server.app.handle(
                method, self.path, self.headers.get("Authorization"), raw, too_large
            )
        except ApiError as e:
            status, payload = e.status, {"error": e.message}
        except Exception:
            traceback.print_exc()
            status, payload = 500, {"error": "internal server error"}
        self._respond(status, payload)

    def do_GET(self):
        self._process("GET")

    def do_POST(self):
        self._process("POST")

    def do_PUT(self):
        self._process("PUT")

    def do_DELETE(self):
        self._process("DELETE")

    def do_PATCH(self):
        self._process("PATCH")

    def do_OPTIONS(self):
        self._process("OPTIONS")


def main():
    if len(sys.argv) != 3:
        sys.stderr.write("usage: python3 main.py PORT DATADIR\n")
        sys.exit(2)
    port = int(sys.argv[1])
    datadir = sys.argv[2]
    os.makedirs(datadir, exist_ok=True)
    app = App(os.path.join(datadir, "notes.db"))
    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    httpd.daemon_threads = True
    httpd.app = app
    httpd.serve_forever()


if __name__ == "__main__":
    main()
```