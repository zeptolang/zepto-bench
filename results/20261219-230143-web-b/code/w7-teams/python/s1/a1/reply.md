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
import traceback
from urllib.parse import urlparse

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response

DB = None
LOCK = threading.RLock()

ROLES = ("owner", "editor", "viewer")
ANY_ROLE = frozenset(ROLES)
EDIT_ROLES = frozenset({"owner", "editor"})
OWNER_ROLE = frozenset({"owner"})
INVITE_ROLES = ("editor", "viewer")
USERNAME_RE = re.compile(r"[A-Za-z0-9_-]{3,30}")
PBKDF2_ITER = 100_000

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tokens (
    token TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS teams (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS members (
    team_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    role TEXT NOT NULL,
    PRIMARY KEY (team_id, user_id)
);
CREATE INDEX IF NOT EXISTS members_user ON members(user_id);
CREATE TABLE IF NOT EXISTS invitations (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE,
    team_id INTEGER NOT NULL,
    role TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS invitations_team ON invitations(team_id);
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    team_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    link TEXT,
    assignee_id INTEGER,
    done INTEGER NOT NULL,
    created_by INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS tasks_team ON tasks(team_id);
"""


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


def err(status, message):
    return JSONResponse({"error": message}, status_code=status)


def J(status, data=None):
    if data is None:
        return Response(status_code=status)
    return JSONResponse(data, status_code=status)


def pid(value):
    if not re.fullmatch(r"[0-9]{1,18}", value):
        raise ApiError(404, "not found")
    return int(value)


def is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


ROUTES = []


def route(method, pattern, public=False):
    rx = re.compile("^" + re.sub(r"\{(\w+)\}", r"(?P<\1>[^/]+)", pattern) + "$")

    def deco(fn):
        ROUTES.append((method, rx, fn, public))
        return fn

    return deco


class Req:
    def __init__(self, body, query, user):
        self.body_bytes = body
        self.query = query
        self.user = user

    def json_obj(self):
        try:
            data = json.loads(self.body_bytes.decode("utf-8"))
        except Exception:
            raise ApiError(400, "invalid JSON")
        if not isinstance(data, dict):
            raise ApiError(400, "body must be a JSON object")
        return data


# ---------- password hashing ----------

def hash_password(pw):
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8", "surrogatepass"), salt, PBKDF2_ITER)
    return f"pbkdf2_sha256${salt.hex()}${dk.hex()}"


def verify_password(pw, stored):
    try:
        _, salt_hex, dk_hex = stored.split("$")
        salt = bytes.fromhex(salt_hex)
    except Exception:
        return False
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8", "surrogatepass"), salt, PBKDF2_ITER)
    return hmac.compare_digest(dk.hex(), dk_hex)


# ---------- auth and membership helpers ----------

def authenticate(auth_header):
    if not auth_header:
        raise ApiError(401, "unauthorized")
    parts = auth_header.split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise ApiError(401, "unauthorized")
    row = DB.execute(
        "SELECT u.id, u.username FROM tokens t JOIN users u ON u.id = t.user_id WHERE t.token = ?",
        (parts[1].strip(),),
    ).fetchone()
    if row is None:
        raise ApiError(401, "unauthorized")
    return {"id": row["id"], "username": row["username"]}


def get_membership(team_id, user_id):
    team = DB.execute("SELECT id, name FROM teams WHERE id = ?", (team_id,)).fetchone()
    if team is None:
        raise ApiError(404, "team not found")
    row = DB.execute(
        "SELECT role FROM members WHERE team_id = ? AND user_id = ?", (team_id, user_id)
    ).fetchone()
    if row is None:
        raise ApiError(404, "team not found")
    return team, row["role"]


def require(team_id, user, allowed):
    team, role = get_membership(team_id, user["id"])
    if role not in allowed:
        raise ApiError(403, "forbidden")
    return team, role


def count_owners(team_id):
    return DB.execute(
        "SELECT COUNT(*) FROM members WHERE team_id = ? AND role = 'owner'", (team_id,)
    ).fetchone()[0]


# ---------- validators ----------

def check_name(v):
    if not isinstance(v, str) or not (1 <= len(v) <= 80):
        raise ApiError(400, "invalid name")
    return v


def check_title(v):
    if not isinstance(v, str) or not (1 <= len(v) <= 200):
        raise ApiError(400, "invalid title")
    return v


def check_description(v):
    if not isinstance(v, str) or len(v) > 2000:
        raise ApiError(400, "invalid description")
    return v


def check_link(v):
    if v is None:
        return None
    if not isinstance(v, str) or len(v) > 500:
        raise ApiError(400, "invalid link")
    p = urlparse(v)
    if p.scheme not in ("http", "https") or not p.netloc:
        raise ApiError(400, "invalid link")
    return v


def check_done(v):
    if not isinstance(v, bool):
        raise ApiError(400, "invalid done")
    return v


def check_assignee(team_id, v):
    if v is None:
        return None
    if not is_int(v):
        raise ApiError(400, "invalid assignee_id")
    row = DB.execute(
        "SELECT 1 FROM members WHERE team_id = ? AND user_id = ?", (team_id, v)
    ).fetchone()
    if row is None:
        raise ApiError(400, "assignee is not a team member")
    return v


def task_json(row):
    return {
        "id": row["id"],
        "team_id": row["team_id"],
        "title": row["title"],
        "description": row["description"],
        "link": row["link"],
        "assignee_id": row["assignee_id"],
        "done": bool(row["done"]),
        "created_by": row["created_by"],
    }


def find_task(team_id, task_id):
    row = DB.execute(
        "SELECT * FROM tasks WHERE id = ? AND team_id = ?", (task_id, team_id)
    ).fetchone()
    if row is None:
        raise ApiError(404, "task not found")
    return row


# ---------- public endpoints ----------

@route("GET", "/health", public=True)
def health(req):
    return J(200, {"status": "ok"})


@route("POST", "/register", public=True)
def register(req):
    data = req.json_obj()
    username = data.get("username")
    password = data.get("password")
    if not isinstance(username, str) or not USERNAME_RE.fullmatch(username):
        raise ApiError(400, "invalid username")
    if not isinstance(password, str) or not (8 <= len(password) <= 100):
        raise ApiError(400, "invalid password")
    if DB.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone():
        raise ApiError(409, "username taken")
    cur = DB.execute(
        "INSERT INTO users(username, password_hash) VALUES(?, ?)",
        (username, hash_password(password)),
    )
    return J(201, {"id": cur.lastrowid, "username": username})


@route("POST", "/login", public=True)
def login(req):
    data = req.json_obj()
    username = data.get("username")
    password = data.get("password")
    if not isinstance(username, str) or not isinstance(password, str):
        raise ApiError(400, "invalid credentials format")
    row = DB.execute(
        "SELECT id, password_hash FROM users WHERE username = ?", (username,)
    ).fetchone()
    if row is None or not verify_password(password, row["password_hash"]):
        raise ApiError(401, "wrong username or password")
    token = secrets.token_urlsafe(32)
    DB.execute("INSERT INTO tokens(token, user_id) VALUES(?, ?)", (token, row["id"]))
    return J(200, {"token": token})


# ---------- teams ----------

@route("POST", "/teams")
def create_team(req):
    data = req.json_obj()
    name = check_name(data.get("name"))
    cur = DB.execute("INSERT INTO teams(name) VALUES(?)", (name,))
    tid = cur.lastrowid
    DB.execute(
        "INSERT INTO members(team_id, user_id, role) VALUES(?, ?, 'owner')",
        (tid, req.user["id"]),
    )
    return J(201, {"id": tid, "name": name, "role": "owner"})


@route("GET", "/teams")
def list_teams(req):
    rows = DB.execute(
        "SELECT t.id, t.name, m.role FROM members m JOIN teams t ON t.id = m.team_id "
        "WHERE m.user_id = ? ORDER BY t.id",
        (req.user["id"],),
    ).fetchall()
    return J(200, [dict(r) for r in rows])


@route("GET", "/teams/{team_id}")
def get_team(req, team_id):
    tid = pid(team_id)
    team, role = get_membership(tid, req.user["id"])
    rows = DB.execute(
        "SELECT m.user_id, u.username, m.role FROM members m "
        "JOIN users u ON u.id = m.user_id WHERE m.team_id = ? ORDER BY m.user_id",
        (tid,),
    ).fetchall()
    members = [{"user_id": r["user_id"], "username": r["username"], "role": r["role"]} for r in rows]
    return J(200, {"id": team["id"], "name": team["name"], "role": role, "members": members})


@route("PATCH", "/teams/{team_id}")
def rename_team(req, team_id):
    tid = pid(team_id)
    require(tid, req.user, OWNER_ROLE)
    data = req.json_obj()
    name = check_name(data.get("name"))
    DB.execute("UPDATE teams SET name = ? WHERE id = ?", (name, tid))
    return J(200, {"id": tid, "name": name, "role": "owner"})


@route("DELETE", "/teams/{team_id}")
def delete_team(req, team_id):
    tid = pid(team_id)
    require(tid, req.user, OWNER_ROLE)
    DB.execute("DELETE FROM tasks WHERE team_id = ?", (tid,))
    DB.execute("DELETE FROM invitations WHERE team_id = ?", (tid,))
    DB.execute("DELETE FROM members WHERE team_id = ?", (tid,))
    DB.execute("DELETE FROM teams WHERE id = ?", (tid,))
    return J(204)


@route("PATCH", "/teams/{team_id}/members/{user_id}")
def change_member_role(req, team_id, user_id):
    tid = pid(team_id)
    uid = pid(user_id)
    require(tid, req.user, OWNER_ROLE)
    data = req.json_obj()
    role = data.get("role")
    if not isinstance(role, str) or role not in ROLES:
        raise ApiError(400, "invalid role")
    target = DB.execute(
        "SELECT m.role, u.username FROM members m JOIN users u ON u.id = m.user_id "
        "WHERE m.team_id = ? AND m.user_id = ?",
        (tid, uid),
    ).fetchone()
    if target is None:
        raise ApiError(404, "member not found")
    if target["role"] == "owner" and role != "owner" and count_owners(tid) <= 1:
        raise ApiError(409, "team needs at least one owner")
    DB.execute(
        "UPDATE members SET role = ? WHERE team_id = ? AND user_id = ?", (role, tid, uid)
    )
    return J(200, {"user_id": uid, "username": target["username"], "role": role})


@route("DELETE", "/teams/{team_id}/members/{user_id}")
def remove_member(req, team_id, user_id):
    tid = pid(team_id)
    uid = pid(user_id)
    _, my_role = get_membership(tid, req.user["id"])
    if my_role != "owner" and uid != req.user["id"]:
        raise ApiError(403, "forbidden")
    target = DB.execute(
        "SELECT role FROM members WHERE team_id = ? AND user_id = ?", (tid, uid)
    ).fetchone()
    if target is None:
        raise ApiError(404, "member not found")
    if target["role"] == "owner" and count_owners(tid) <= 1:
        raise ApiError(409, "team needs at least one owner")
    DB.execute("DELETE FROM members WHERE team_id = ? AND user_id = ?", (tid, uid))
    DB.execute(
        "UPDATE tasks SET assignee_id = NULL WHERE team_id = ? AND assignee_id = ?", (tid, uid)
    )
    return J(204)


# ---------- invitations ----------

@route("POST", "/teams/{team_id}/invitations")
def create_invitation(req, team_id):
    tid = pid(team_id)
    require(tid, req.user, OWNER_ROLE)
    data = req.json_obj()
    role = data.get("role")
    if not isinstance(role, str) or role not in INVITE_ROLES:
        raise ApiError(400, "invalid role")
    code = secrets.token_urlsafe(16)
    DB.execute(
        "INSERT INTO invitations(code, team_id, role) VALUES(?, ?, ?)", (code, tid, role)
    )
    return J(201, {"code": code, "role": role})


@route("GET", "/teams/{team_id}/invitations")
def list_invitations(req, team_id):
    tid = pid(team_id)
    require(tid, req.user, OWNER_ROLE)
    rows = DB.execute(
        "SELECT code, role FROM invitations WHERE team_id = ? ORDER BY seq", (tid,)
    ).fetchall()
    return J(200, [{"code": r["code"], "role": r["role"]} for r in rows])


@route("DELETE", "/teams/{team_id}/invitations/{code}")
def delete_invitation(req, team_id, code):
    tid = pid(team_id)
    require(tid, req.user, OWNER_ROLE)
    cur = DB.execute("DELETE FROM invitations WHERE team_id = ? AND code = ?", (tid, code))
    if cur.rowcount == 0:
        raise ApiError(404, "invitation not found")
    return J(204)


@route("POST", "/invitations/accept")
def accept_invitation(req):
    data = req.json_obj()
    code = data.get("code")
    if not isinstance(code, str) or not code:
        raise ApiError(400, "invalid code")
    inv = DB.execute("SELECT team_id, role FROM invitations WHERE code = ?", (code,)).fetchone()
    if inv is None:
        raise ApiError(404, "invitation not found")
    team = DB.execute("SELECT id, name FROM teams WHERE id = ?", (inv["team_id"],)).fetchone()
    if team is None:
        raise ApiError(404, "invitation not found")
    if DB.execute(
        "SELECT 1 FROM members WHERE team_id = ? AND user_id = ?", (team["id"], req.user["id"])
    ).fetchone():
        raise ApiError(409, "already a member")
    DB.execute(
        "INSERT INTO members(team_id, user_id, role) VALUES(?, ?, ?)",
        (team["id"], req.user["id"], inv["role"]),
    )
    DB.execute("DELETE FROM invitations WHERE code = ?", (code,))
    return J(200, {"id": team["id"], "name": team["name"], "role": inv["role"]})


# ---------- tasks ----------

@route("POST", "/teams/{team_id}/tasks")
def create_task(req, team_id):
    tid = pid(team_id)
    require(tid, req.user, EDIT_ROLES)
    data = req.json_obj()
    title = check_title(data.get("title"))
    desc_v = data.get("description")
    description = "" if desc_v is None else check_description(desc_v)
    link = check_link(data.get("link"))
    assignee = check_assignee(tid, data.get("assignee_id"))
    done = check_done(data.get("done", False))
    cur = DB.execute(
        "INSERT INTO tasks(team_id, title, description, link, assignee_id, done, created_by) "
        "VALUES(?, ?, ?, ?, ?, ?, ?)",
        (tid, title, description, link, assignee, 1 if done else 0, req.user["id"]),
    )
    row = DB.execute("SELECT * FROM tasks WHERE id = ?", (cur.lastrowid,)).fetchone()
    return J(201, task_json(row))


@route("GET", "/teams/{team_id}/tasks")
def list_tasks(req, team_id):
    tid = pid(team_id)
    require(tid, req.user, ANY_ROLE)
    sort = req.query.get("sort", "created")
    if sort not in ("created", "-created", "title"):
        raise ApiError(400, "invalid sort")
    done_q = req.query.get("done")
    done_filter = None
    if done_q is not None:
        if done_q == "true":
            done_filter = True
        elif done_q == "false":
            done_filter = False
        else:
            raise ApiError(400, "invalid done")
    q = req.query.get("q")

    rows = DB.execute("SELECT * FROM tasks WHERE team_id = ? ORDER BY id", (tid,)).fetchall()
    result = []
    for r in rows:
        if done_filter is not None and bool(r["done"]) != done_filter:
            continue
        if q is not None and q.casefold() not in r["title"].casefold():
            continue
        result.append(r)
    if sort == "created":
        pass
    elif sort == "-created":
        result.reverse()
    else:
        result.sort(key=lambda r: (r["title"], r["id"]))
    return J(200, [task_json(r) for r in result])


@route("GET", "/teams/{team_id}/tasks/{task_id}")
def get_task(req, team_id, task_id):
    tid = pid(team_id)
    tkid = pid(task_id)
    require(tid, req.user, ANY_ROLE)
    return J(200, task_json(find_task(tid, tkid)))


@route("PATCH", "/teams/{team_id}/tasks/{task_id}")
def update_task(req, team_id, task_id):
    tid = pid(team_id)
    tkid = pid(task_id)
    require(tid, req.user, EDIT_ROLES)
    find_task(tid, tkid)
    data = req.json_obj()
    updates = {}
    if "title" in data:
        updates["title"] = check_title(data["title"])
    if "description" in data:
        updates["description"] = check_description(data["description"])
    if "link" in data:
        updates["link"] = check_link(data["link"])
    if "assignee_id" in data:
        updates["assignee_id"] = check_assignee(tid, data["assignee_id"])
    if "done" in data:
        updates["done"] = 1 if check_done(data["done"]) else 0
    if updates:
        sets = ", ".join(f"{k} = ?" for k in updates)
        DB.execute(
            f"UPDATE tasks SET {sets} WHERE id = ? AND team_id = ?",
            (*updates.values(), tkid, tid),
        )
    row = DB.execute("SELECT * FROM tasks WHERE id = ?", (tkid,)).fetchone()
    return J(200, task_json(row))


@route("DELETE", "/teams/{team_id}/tasks/{task_id}")
def delete_task(req, team_id, task_id):
    tid = pid(team_id)
    tkid = pid(task_id)
    require(tid, req.user, EDIT_ROLES)
    find_task(tid, tkid)
    DB.execute("DELETE FROM tasks WHERE id = ? AND team_id = ?", (tkid, tid))
    return J(204)


@route("GET", "/teams/{team_id}/board")
def board(req, team_id):
    tid = pid(team_id)
    team, _ = require(tid, req.user, ANY_ROLE)
    members = DB.execute(
        "SELECT m.user_id, m.role, u.username FROM members m "
        "JOIN users u ON u.id = m.user_id WHERE m.team_id = ? ORDER BY u.username",
        (tid,),
    ).fetchall()
    names = {m["user_id"]: m["username"] for m in members}
    tasks = DB.execute("SELECT * FROM tasks WHERE team_id = ? ORDER BY id", (tid,)).fetchall()

    e = html.escape
    member_items = "".join(
        f"<li>{e(m['username'])} ({e(m['role'])})</li>" for m in members
    )
    task_items = []
    for t in tasks:
        title_text = e(t["title"])
        attr = ""
        if t["description"]:
            attr = f' title="{e(t["description"], quote=True)}"'
        if t["link"]:
            element = f'<a href="{e(t["link"], quote=True)}"{attr}>{title_text}</a>'
        else:
            element = f"<span{attr}>{title_text}</span>"
        assignee = names.get(t["assignee_id"], "unassigned") if t["assignee_id"] is not None else "unassigned"
        status = "done" if t["done"] else "open"
        task_items.append(
            f'<li class="task {status}">{element} '
            f'[{status}] assignee: {e(assignee)}</li>'
        )
    tasks_html = "".join(task_items) if task_items else "<li>No tasks yet.</li>"
    page = (
        "<!DOCTYPE html>\n<html><head><meta charset=\"utf-8\">"
        f"<title>{e(team['name'])}</title>"
        "<style>body{font-family:sans-serif}.done span,.done a{text-decoration:line-through}</style>"
        "</head><body>"
        f"<h1>{e(team['name'])}</h1>"
        f"<h2>Members</h2><ul>{member_items}</ul>"
        f"<h2>Tasks</h2><ul>{tasks_html}</ul>"
        "</body></html>"
    )
    return HTMLResponse(page, status_code=200)


# ---------- dispatch ----------

def process(method, path, auth_header, body, query):
    matched = None
    path_seen = False
    for m, rx, fn, public in ROUTES:
        mo = rx.match(path)
        if not mo:
            continue
        path_seen = True
        if m == method:
            matched = (fn, mo.groupdict(), public)
            break
    if matched is None:
        if path_seen:
            return err(405, "method not allowed")
        return err(404, "not found")

    fn, params, public = matched
    with LOCK:
        try:
            user = None if public else authenticate(auth_header)
            result = fn(Req(body, query, user), **params)
            DB.commit()
            return result
        except ApiError as e:
            DB.rollback()
            return err(e.status, e.message)
        except Exception:
            DB.rollback()
            traceback.print_exc()
            return err(500, "internal error")


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


@app.api_route("/{full_path:path}", methods=["GET", "POST", "PATCH", "DELETE", "PUT"])
async def dispatch(full_path: str, request: Request):
    body = await request.body()
    path = "/" + full_path
    query = {k: v for k, v in request.query_params.items()}
    auth = request.headers.get("authorization")
    return await asyncio.to_thread(process, request.method, path, auth, body, query)


def init_db(path):
    global DB
    DB = sqlite3.connect(path, check_same_thread=False, timeout=30)
    DB.row_factory = sqlite3.Row
    DB.execute("PRAGMA journal_mode=WAL")
    DB.executescript(SCHEMA)
    DB.commit()


def main():
    if len(sys.argv) != 3:
        print("usage: main.py PORT DATADIR", file=sys.stderr)
        sys.exit(2)
    port = int(sys.argv[1])
    datadir = sys.argv[2]
    os.makedirs(datadir, exist_ok=True)
    init_db(os.path.join(datadir, "teamtasks.sqlite3"))
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
```