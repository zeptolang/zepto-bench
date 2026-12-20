```python
#!/usr/bin/env python3
"""Team tasks: a small task planner for teams.

Started as: python3 main.py PORT DATADIR
"""
import hashlib
import hmac
import html
import json
import os
import re
import secrets
import sqlite3
import sys
from urllib.parse import urlparse

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

ROLES = ("viewer", "editor", "owner")
INVITE_ROLES = ("editor", "viewer")
SORTS = ("created", "-created", "title")
USERNAME_RE = re.compile(r"[A-Za-z0-9_\-]{3,30}")
PBKDF2_ITERATIONS = 100_000

DB = None  # sqlite3 connection, set in main()


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


@app.exception_handler(ApiError)
async def _api_error_handler(request, exc):
    return JSONResponse(status_code=exc.status, content={"error": exc.message})


@app.exception_handler(StarletteHTTPException)
async def _http_error_handler(request, exc):
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": str(exc.detail)},
        headers=getattr(exc, "headers", None),
    )


# ---------------------------------------------------------------- helpers

def ok(data, status=200):
    return JSONResponse(content=data, status_code=status)


def no_content():
    return Response(status_code=204)


def esc(value):
    return html.escape(str(value), quote=True)


def parse_id(value):
    if value.isascii() and value.isdigit():
        return int(value)
    raise ApiError(404, "not found")


def parse_body(raw):
    try:
        data = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        raise ApiError(400, "invalid JSON")
    if not isinstance(data, dict):
        raise ApiError(400, "JSON object expected")
    return data


def hash_password(password):
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return salt.hex() + "$" + dk.hex()


def verify_password(password, stored):
    try:
        salt_hex, dk_hex = stored.split("$", 1)
        salt = bytes.fromhex(salt_hex)
    except ValueError:
        return False
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return hmac.compare_digest(dk.hex(), dk_hex)


def current_user(request):
    header = request.headers.get("authorization", "")
    parts = header.split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise ApiError(401, "authentication required")
    token = parts[1].strip()
    row = DB.execute("SELECT user_id FROM tokens WHERE token = ?", (token,)).fetchone()
    if row is None:
        raise ApiError(401, "invalid token")
    return row["user_id"]


def membership(uid, tid):
    """Return the caller's role in the team; 404 if not a member."""
    row = DB.execute(
        "SELECT role FROM members WHERE team_id = ? AND user_id = ?", (tid, uid)
    ).fetchone()
    if row is None:
        raise ApiError(404, "team not found")
    return row["role"]


def require(role, allowed):
    if role not in allowed:
        raise ApiError(403, "forbidden")


def owner_count(tid):
    return DB.execute(
        "SELECT COUNT(*) AS c FROM members WHERE team_id = ? AND role = 'owner'", (tid,)
    ).fetchone()["c"]


def check_str_len(value, lo, hi, field):
    if not isinstance(value, str) or not (lo <= len(value) <= hi):
        raise ApiError(400, f"{field} must be a string of {lo}-{hi} characters")
    return value


def validate_link(value):
    if value is None:
        return None
    if not isinstance(value, str) or len(value) > 500:
        raise ApiError(400, "link must be a string of at most 500 characters")
    if not value.lower().startswith(("http://", "https://")):
        raise ApiError(400, "link must start with http:// or https://")
    parsed = urlparse(value)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ApiError(400, "invalid link")
    return value


def check_assignee(tid, value):
    if value is None:
        return None
    if not isinstance(value, int) or isinstance(value, bool):
        raise ApiError(400, "assignee_id must be an integer or null")
    row = DB.execute(
        "SELECT 1 FROM members WHERE team_id = ? AND user_id = ?", (tid, value)
    ).fetchone()
    if row is None:
        raise ApiError(400, "assignee must be a member of the team")
    return value


def parse_task_fields(tid, data, partial):
    out = {}
    if "title" in data:
        out["title"] = check_str_len(data["title"], 1, 200, "title")
    elif not partial:
        raise ApiError(400, "title is required")

    if "description" in data:
        out["description"] = check_str_len(data["description"], 0, 2000, "description")
    elif not partial:
        out["description"] = ""

    if "link" in data:
        out["link"] = validate_link(data["link"])
    elif not partial:
        out["link"] = None

    if "assignee_id" in data:
        out["assignee_id"] = check_assignee(tid, data["assignee_id"])
    elif not partial:
        out["assignee_id"] = None

    if "done" in data:
        if not isinstance(data["done"], bool):
            raise ApiError(400, "done must be a boolean")
        out["done"] = data["done"]
    elif not partial:
        out["done"] = False
    return out


def task_json(r):
    return {
        "id": r["id"],
        "team_id": r["team_id"],
        "title": r["title"],
        "description": r["description"],
        "link": r["link"],
        "assignee_id": r["assignee_id"],
        "done": bool(r["done"]),
        "created_by": r["created_by"],
    }


def get_task_in_team(tid, task_id):
    k = parse_id(task_id)
    row = DB.execute(
        "SELECT * FROM tasks WHERE id = ? AND team_id = ?", (k, tid)
    ).fetchone()
    if row is None:
        raise ApiError(404, "task not found")
    return row


# ---------------------------------------------------------------- health

@app.get("/health")
async def health():
    return ok({"status": "ok"})


# ---------------------------------------------------------------- users

@app.post("/register")
async def register(request: Request):
    data = parse_body(await request.body())
    username = data.get("username")
    password = data.get("password")
    if not isinstance(username, str) or not USERNAME_RE.fullmatch(username):
        raise ApiError(400, "invalid username")
    if not isinstance(password, str) or not (8 <= len(password) <= 100):
        raise ApiError(400, "password must be 8-100 characters")
    if DB.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone():
        raise ApiError(409, "username already taken")
    cur = DB.execute(
        "INSERT INTO users(username, pw_hash) VALUES (?, ?)",
        (username, hash_password(password)),
    )
    DB.commit()
    return ok({"id": cur.lastrowid, "username": username}, 201)


@app.post("/login")
async def login(request: Request):
    data = parse_body(await request.body())
    username = data.get("username")
    password = data.get("password")
    if not isinstance(username, str) or not isinstance(password, str):
        raise ApiError(400, "username and password are required")
    row = DB.execute(
        "SELECT id, pw_hash FROM users WHERE username = ?", (username,)
    ).fetchone()
    if row is None or not verify_password(password, row["pw_hash"]):
        raise ApiError(401, "wrong username or password")
    token = secrets.token_urlsafe(32)
    DB.execute(
        "INSERT INTO tokens(token, user_id) VALUES (?, ?)", (token, row["id"])
    )
    DB.commit()
    return ok({"token": token})


# ---------------------------------------------------------------- teams

@app.post("/teams")
async def create_team(request: Request):
    raw = await request.body()
    uid = current_user(request)
    data = parse_body(raw)
    name = check_str_len(data.get("name"), 1, 80, "name")
    cur = DB.execute("INSERT INTO teams(name) VALUES (?)", (name,))
    tid = cur.lastrowid
    DB.execute(
        "INSERT INTO members(team_id, user_id, role) VALUES (?, ?, 'owner')", (tid, uid)
    )
    DB.commit()
    return ok({"id": tid, "name": name, "role": "owner"}, 201)


@app.get("/teams")
async def list_teams(request: Request):
    uid = current_user(request)
    rows = DB.execute(
        """SELECT t.id, t.name, m.role FROM members m
           JOIN teams t ON t.id = m.team_id
           WHERE m.user_id = ? ORDER BY t.id""",
        (uid,),
    ).fetchall()
    return ok([{"id": r["id"], "name": r["name"], "role": r["role"]} for r in rows])


@app.get("/teams/{team_id}")
async def get_team(team_id: str, request: Request):
    uid = current_user(request)
    tid = parse_id(team_id)
    role = membership(uid, tid)
    team = DB.execute("SELECT id, name FROM teams WHERE id = ?", (tid,)).fetchone()
    if team is None:
        raise ApiError(404, "team not found")
    members = DB.execute(
        """SELECT m.user_id, u.username, m.role FROM members m
           JOIN users u ON u.id = m.user_id
           WHERE m.team_id = ? ORDER BY m.user_id""",
        (tid,),
    ).fetchall()
    return ok({
        "id": team["id"],
        "name": team["name"],
        "role": role,
        "members": [
            {"user_id": m["user_id"], "username": m["username"], "role": m["role"]}
            for m in members
        ],
    })


@app.patch("/teams/{team_id}")
async def update_team(team_id: str, request: Request):
    raw = await request.body()
    uid = current_user(request)
    tid = parse_id(team_id)
    role = membership(uid, tid)
    require(role, ("owner",))
    data = parse_body(raw)
    name = check_str_len(data.get("name"), 1, 80, "name")
    DB.execute("UPDATE teams SET name = ? WHERE id = ?", (name, tid))
    DB.commit()
    return ok({"id": tid, "name": name, "role": role})


@app.delete("/teams/{team_id}")
async def delete_team(team_id: str, request: Request):
    uid = current_user(request)
    tid = parse_id(team_id)
    role = membership(uid, tid)
    require(role, ("owner",))
    DB.execute("DELETE FROM tasks WHERE team_id = ?", (tid,))
    DB.execute("DELETE FROM invitations WHERE team_id = ?", (tid,))
    DB.execute("DELETE FROM members WHERE team_id = ?", (tid,))
    DB.execute("DELETE FROM teams WHERE id = ?", (tid,))
    DB.commit()
    return no_content()


@app.patch("/teams/{team_id}/members/{user_id}")
async def update_member(team_id: str, user_id: str, request: Request):
    raw = await request.body()
    uid = current_user(request)
    tid = parse_id(team_id)
    my_role = membership(uid, tid)
    require(my_role, ("owner",))
    data = parse_body(raw)
    role = data.get("role")
    if not isinstance(role, str) or role not in ROLES:
        raise ApiError(400, "role must be viewer, editor or owner")
    target = parse_id(user_id)
    row = DB.execute(
        """SELECT m.role, u.username FROM members m
           JOIN users u ON u.id = m.user_id
           WHERE m.team_id = ? AND m.user_id = ?""",
        (tid, target),
    ).fetchone()
    if row is None:
        raise ApiError(404, "member not found")
    if row["role"] == "owner" and role != "owner" and owner_count(tid) <= 1:
        raise ApiError(409, "a team must keep at least one owner")
    DB.execute(
        "UPDATE members SET role = ? WHERE team_id = ? AND user_id = ?",
        (role, tid, target),
    )
    DB.commit()
    return ok({"user_id": target, "username": row["username"], "role": role})


@app.delete("/teams/{team_id}/members/{user_id}")
async def remove_member(team_id: str, user_id: str, request: Request):
    uid = current_user(request)
    tid = parse_id(team_id)
    my_role = membership(uid, tid)
    target = parse_id(user_id)
    if target != uid and my_role != "owner":
        raise ApiError(403, "forbidden")
    row = DB.execute(
        "SELECT role FROM members WHERE team_id = ? AND user_id = ?", (tid, target)
    ).fetchone()
    if row is None:
        raise ApiError(404, "member not found")
    if row["role"] == "owner" and owner_count(tid) <= 1:
        raise ApiError(409, "a team must keep at least one owner")
    DB.execute(
        "DELETE FROM members WHERE team_id = ? AND user_id = ?", (tid, target)
    )
    DB.execute(
        "UPDATE tasks SET assignee_id = NULL WHERE team_id = ? AND assignee_id = ?",
        (tid, target),
    )
    DB.commit()
    return no_content()


# ---------------------------------------------------------------- invitations

@app.post("/teams/{team_id}/invitations")
async def create_invitation(team_id: str, request: Request):
    raw = await request.body()
    uid = current_user(request)
    tid = parse_id(team_id)
    role = membership(uid, tid)
    require(role, ("owner",))
    data = parse_body(raw)
    inv_role = data.get("role")
    if not isinstance(inv_role, str) or inv_role not in INVITE_ROLES:
        raise ApiError(400, "role must be editor or viewer")
    code = secrets.token_urlsafe(16)
    DB.execute(
        "INSERT INTO invitations(code, team_id, role) VALUES (?, ?, ?)",
        (code, tid, inv_role),
    )
    DB.commit()
    return ok({"code": code, "role": inv_role}, 201)


@app.get("/teams/{team_id}/invitations")
async def list_invitations(team_id: str, request: Request):
    uid = current_user(request)
    tid = parse_id(team_id)
    role = membership(uid, tid)
    require(role, ("owner",))
    rows = DB.execute(
        "SELECT code, role FROM invitations WHERE team_id = ? ORDER BY rowid", (tid,)
    ).fetchall()
    return ok([{"code": r["code"], "role": r["role"]} for r in rows])


@app.delete("/teams/{team_id}/invitations/{code}")
async def delete_invitation(team_id: str, code: str, request: Request):
    uid = current_user(request)
    tid = parse_id(team_id)
    role = membership(uid, tid)
    require(role, ("owner",))
    cur = DB.execute(
        "DELETE FROM invitations WHERE team_id = ? AND code = ?", (tid, code)
    )
    if cur.rowcount == 0:
        DB.rollback()
        raise ApiError(404, "invitation not found")
    DB.commit()
    return no_content()


@app.post("/invitations/accept")
async def accept_invitation(request: Request):
    raw = await request.body()
    uid = current_user(request)
    data = parse_body(raw)
    code = data.get("code")
    if not isinstance(code, str):
        raise ApiError(400, "code is required")
    inv = DB.execute(
        "SELECT team_id, role FROM invitations WHERE code = ?", (code,)
    ).fetchone()
    if inv is None:
        raise ApiError(404, "invitation not found")
    tid = inv["team_id"]
    team = DB.execute("SELECT id, name FROM teams WHERE id = ?", (tid,)).fetchone()
    if team is None:
        raise ApiError(404, "invitation not found")
    existing = DB.execute(
        "SELECT 1 FROM members WHERE team_id = ? AND user_id = ?", (tid, uid)
    ).fetchone()
    if existing is not None:
        raise ApiError(409, "already a member")
    DB.execute(
        "INSERT INTO members(team_id, user_id, role) VALUES (?, ?, ?)",
        (tid, uid, inv["role"]),
    )
    DB.execute("DELETE FROM invitations WHERE code = ?", (code,))
    DB.commit()
    return ok({"id": team["id"], "name": team["name"], "role": inv["role"]})


# ---------------------------------------------------------------- tasks

@app.post("/teams/{team_id}/tasks")
async def create_task(team_id: str, request: Request):
    raw = await request.body()
    uid = current_user(request)
    tid = parse_id(team_id)
    role = membership(uid, tid)
    require(role, ("owner", "editor"))
    data = parse_body(raw)
    f = parse_task_fields(tid, data, partial=False)
    cur = DB.execute(
        """INSERT INTO tasks(team_id, title, description, link, assignee_id, done, created_by)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (
            tid,
            f["title"],
            f["description"],
            f["link"],
            f["assignee_id"],
            1 if f["done"] else 0,
            uid,
        ),
    )
    DB.commit()
    row = DB.execute("SELECT * FROM tasks WHERE id = ?", (cur.lastrowid,)).fetchone()
    return ok(task_json(row), 201)


@app.get("/teams/{team_id}/tasks")
async def list_tasks(team_id: str, request: Request):
    uid = current_user(request)
    tid = parse_id(team_id)
    membership(uid, tid)
    qp = request.query_params

    sort = qp.get("sort", "created")
    if sort not in SORTS:
        raise ApiError(400, "sort must be created, -created or title")

    done_filter = None
    if "done" in qp:
        raw_done = qp.get("done")
        if raw_done == "true":
            done_filter = True
        elif raw_done == "false":
            done_filter = False
        else:
            raise ApiError(400, "done must be true or false")

    q = qp.get("q")

    rows = DB.execute(
        "SELECT * FROM tasks WHERE team_id = ? ORDER BY id", (tid,)
    ).fetchall()

    result = []
    needle = q.casefold() if q is not None else None
    for r in rows:
        if done_filter is not None and bool(r["done"]) != done_filter:
            continue
        if needle is not None and needle not in r["title"].casefold():
            continue
        result.append(r)

    if sort == "created":
        result.sort(key=lambda r: r["id"])
    elif sort == "-created":
        result.sort(key=lambda r: r["id"], reverse=True)
    else:
        result.sort(key=lambda r: (r["title"], r["id"]))

    return ok([task_json(r) for r in result])


@app.get("/teams/{team_id}/tasks/{task_id}")
async def get_task(team_id: str, task_id: str, request: Request):
    uid = current_user(request)
    tid = parse_id(team_id)
    membership(uid, tid)
    row = get_task_in_team(tid, task_id)
    return ok(task_json(row))


@app.patch("/teams/{team_id}/tasks/{task_id}")
async def update_task(team_id: str, task_id: str, request: Request):
    raw = await request.body()
    uid = current_user(request)
    tid = parse_id(team_id)
    role = membership(uid, tid)
    require(role, ("owner", "editor"))
    row = get_task_in_team(tid, task_id)
    data = parse_body(raw)
    f = parse_task_fields(tid, data, partial=True)
    if f:
        sets = ", ".join(f"{k} = ?" for k in f)
        vals = [((1 if v else 0) if k == "done" else v) for k, v in f.items()]
        vals.append(row["id"])
        DB.execute(f"UPDATE tasks SET {sets} WHERE id = ?", vals)
        DB.commit()
    row = DB.execute("SELECT * FROM tasks WHERE id = ?", (row["id"],)).fetchone()
    return ok(task_json(row))


@app.delete("/teams/{team_id}/tasks/{task_id}")
async def delete_task(team_id: str, task_id: str, request: Request):
    uid = current_user(request)
    tid = parse_id(team_id)
    role = membership(uid, tid)
    require(role, ("owner", "editor"))
    row = get_task_in_team(tid, task_id)
    DB.execute("DELETE FROM tasks WHERE id = ?", (row["id"],))
    DB.commit()
    return no_content()


# ---------------------------------------------------------------- board

@app.get("/teams/{team_id}/board")
async def board(team_id: str, request: Request):
    uid = current_user(request)
    tid = parse_id(team_id)
    membership(uid, tid)
    team = DB.execute("SELECT id, name FROM teams WHERE id = ?", (tid,)).fetchone()
    if team is None:
        raise ApiError(404, "team not found")
    members = DB.execute(
        """SELECT u.username, m.role FROM members m
           JOIN users u ON u.id = m.user_id
           WHERE m.team_id = ? ORDER BY m.user_id""",
        (tid,),
    ).fetchall()
    tasks = DB.execute(
        """SELECT t.*, u.username AS assignee_name FROM tasks t
           LEFT JOIN users u ON u.id = t.assignee_id
           WHERE t.team_id = ? ORDER BY t.id""",
        (tid,),
    ).fetchall()

    parts = [
        "<!DOCTYPE html>",
        '<html lang="en"><head><meta charset="utf-8">',
        f"<title>{esc(team['name'])} - Board</title>",
        "</head><body>",
        f"<h1>{esc(team['name'])}</h1>",
        "<h2>Members</h2>",
        '<ul id="members">',
    ]
    for m in members:
        parts.append(f"<li>{esc(m['username'])} ({esc(m['role'])})</li>")
    parts.append("</ul>")
    parts.append("<h2>Tasks</h2>")
    parts.append('<ul id="tasks">')
    for t in tasks:
        desc = esc(t["description"] or "")
        title = esc(t["title"])
        if t["link"]:
            title_html = f'<a href="{esc(t["link"])}" title="{desc}">{title}</a>'
        else:
            title_html = f'<span title="{desc}">{title}</span>'
        status = "done" if t["done"] else "open"
        assignee = esc(t["assignee_name"]) if t["assignee_name"] else "unassigned"
        parts.append(
            f'<li class="task">{title_html} [{status}] - {assignee}</li>'
        )
    parts.append("</ul>")
    parts.append("</body></html>")
    return HTMLResponse(content="".join(parts))


# ---------------------------------------------------------------- startup

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT UNIQUE NOT NULL,
    pw_hash TEXT NOT NULL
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
CREATE INDEX IF NOT EXISTS idx_members_user ON members(user_id);
CREATE TABLE IF NOT EXISTS invitations (
    code TEXT PRIMARY KEY,
    team_id INTEGER NOT NULL,
    role TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_invitations_team ON invitations(team_id);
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
CREATE INDEX IF NOT EXISTS idx_tasks_team ON tasks(team_id);
"""


def main():
    global DB
    if len(sys.argv) != 3:
        print("usage: python3 main.py PORT DATADIR", file=sys.stderr)
        sys.exit(2)
    port = int(sys.argv[1])
    datadir = sys.argv[2]
    os.makedirs(datadir, exist_ok=True)
    DB = sqlite3.connect(os.path.join(datadir, "teams.db"), check_same_thread=False)
    DB.row_factory = sqlite3.Row
    DB.execute("PRAGMA journal_mode=WAL")
    DB.executescript(SCHEMA)
    DB.commit()
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning", access_log=False)


if __name__ == "__main__":
    main()
```