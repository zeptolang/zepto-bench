```python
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
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

DB = None
PBKDF_ITERATIONS = 120_000
ROLES = ("owner", "editor", "viewer")
EDIT_ROLES = ("owner", "editor")
OWNER_ONLY = ("owner",)
USERNAME_RE = re.compile(r"[A-Za-z0-9_-]{3,30}")
ID_RE = re.compile(r"[0-9]{1,18}")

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
CREATE TABLE IF NOT EXISTS invitations (
    code TEXT PRIMARY KEY,
    team_id INTEGER NOT NULL,
    role TEXT NOT NULL
);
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
CREATE INDEX IF NOT EXISTS idx_members_user ON members(user_id);
CREATE INDEX IF NOT EXISTS idx_invitations_team ON invitations(team_id);
"""


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


@app.exception_handler(ApiError)
async def _api_error_handler(request, exc):
    return JSONResponse({"error": exc.message}, status_code=exc.status)


@app.exception_handler(StarletteHTTPException)
async def _http_error_handler(request, exc):
    headers = getattr(exc, "headers", None)
    return JSONResponse(
        {"error": str(exc.detail)},
        status_code=exc.status_code,
        headers=headers,
    )


@app.exception_handler(RequestValidationError)
async def _validation_error_handler(request, exc):
    return JSONResponse({"error": "invalid request"}, status_code=400)


# ---------------------------------------------------------------- database

def init_db(path):
    global DB
    DB = sqlite3.connect(path, check_same_thread=False)
    DB.row_factory = sqlite3.Row
    DB.execute("PRAGMA journal_mode=WAL")
    DB.executescript(SCHEMA)
    DB.commit()


def q_one(sql, args=()):
    return DB.execute(sql, args).fetchone()


def q_all(sql, args=()):
    return DB.execute(sql, args).fetchall()


def hash_password(password, salt_hex):
    return hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        bytes.fromhex(salt_hex),
        PBKDF_ITERATIONS,
    ).hex()


# ---------------------------------------------------------------- helpers

async def read_body(request):
    raw = await request.body()
    try:
        data = json.loads(raw)
    except ValueError:
        raise ApiError(400, "invalid JSON")
    if not isinstance(data, dict):
        raise ApiError(400, "body must be a JSON object")
    return data


def current_user(request):
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    token = token.strip()
    if scheme.lower() != "bearer" or not token:
        raise ApiError(401, "authentication required")
    row = q_one("SELECT user_id FROM tokens WHERE token = ?", (token,))
    if row is None:
        raise ApiError(401, "invalid token")
    return row["user_id"]


def parse_id(text):
    if not ID_RE.fullmatch(text):
        raise ApiError(404, "not found")
    return int(text)


def member_role(team_id, user_id):
    row = q_one(
        "SELECT role FROM members WHERE team_id = ? AND user_id = ?",
        (team_id, user_id),
    )
    return row["role"] if row else None


def access(team_id, user_id, allowed=None):
    """Non-members get 404; members whose role is not allowed get 403."""
    role = member_role(team_id, user_id)
    if role is None:
        raise ApiError(404, "team not found")
    if allowed is not None and role not in allowed:
        raise ApiError(403, "forbidden")
    return role


def owner_count(team_id):
    row = q_one(
        "SELECT COUNT(*) AS n FROM members WHERE team_id = ? AND role = 'owner'",
        (team_id,),
    )
    return row["n"]


def validate_name(value):
    if not isinstance(value, str) or not (1 <= len(value) <= 80):
        raise ApiError(400, "invalid name")
    return value


def validate_link(value):
    if value is None:
        return None
    if not isinstance(value, str) or len(value) > 500:
        raise ApiError(400, "invalid link")
    if not value.lower().startswith(("http://", "https://")):
        raise ApiError(400, "invalid link")
    if not urlparse(value).netloc:
        raise ApiError(400, "invalid link")
    return value


def validate_assignee(value, team_id):
    if value is None:
        return None
    if not isinstance(value, int) or isinstance(value, bool):
        raise ApiError(400, "invalid assignee_id")
    if member_role(team_id, value) is None:
        raise ApiError(400, "assignee is not a member of the team")
    return value


def parse_task_fields(data, team_id, partial):
    out = {}
    if "title" in data or not partial:
        title = data.get("title")
        if not isinstance(title, str) or not (1 <= len(title) <= 200):
            raise ApiError(400, "invalid title")
        out["title"] = title
    if "description" in data or not partial:
        desc = data.get("description", "")
        if not isinstance(desc, str) or len(desc) > 2000:
            raise ApiError(400, "invalid description")
        out["description"] = desc
    if "link" in data or not partial:
        out["link"] = validate_link(data.get("link"))
    if "assignee_id" in data or not partial:
        out["assignee_id"] = validate_assignee(data.get("assignee_id"), team_id)
    if "done" in data or not partial:
        done = data.get("done", False)
        if not isinstance(done, bool):
            raise ApiError(400, "invalid done")
        out["done"] = done
    return out


def task_dict(row):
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


def load_task(team_id, task_id):
    row = q_one(
        "SELECT * FROM tasks WHERE id = ? AND team_id = ?",
        (task_id, team_id),
    )
    if row is None:
        raise ApiError(404, "task not found")
    return row


# ---------------------------------------------------------------- health

@app.get("/health")
async def health():
    return {"status": "ok"}


# ---------------------------------------------------------------- users

@app.post("/register")
async def register(request: Request):
    data = await read_body(request)
    username = data.get("username")
    password = data.get("password")
    if not isinstance(username, str) or not USERNAME_RE.fullmatch(username):
        raise ApiError(400, "invalid username")
    if not isinstance(password, str) or not (8 <= len(password) <= 100):
        raise ApiError(400, "invalid password")
    if q_one("SELECT 1 FROM users WHERE username = ?", (username,)):
        raise ApiError(409, "username taken")
    salt = secrets.token_hex(16)
    try:
        cur = DB.execute(
            "INSERT INTO users (username, salt, pwhash) VALUES (?, ?, ?)",
            (username, salt, hash_password(password, salt)),
        )
        DB.commit()
    except sqlite3.IntegrityError:
        DB.rollback()
        raise ApiError(409, "username taken")
    return JSONResponse({"id": cur.lastrowid, "username": username}, status_code=201)


@app.post("/login")
async def login(request: Request):
    data = await read_body(request)
    username = data.get("username")
    password = data.get("password")
    if not isinstance(username, str) or not isinstance(password, str):
        raise ApiError(400, "username and password are required")
    row = q_one("SELECT id, salt, pwhash FROM users WHERE username = ?", (username,))
    if row is None:
        raise ApiError(401, "wrong username or password")
    if not hmac.compare_digest(hash_password(password, row["salt"]), row["pwhash"]):
        raise ApiError(401, "wrong username or password")
    token = secrets.token_urlsafe(32)
    DB.execute(
        "INSERT INTO tokens (token, user_id) VALUES (?, ?)",
        (token, row["id"]),
    )
    DB.commit()
    return {"token": token}


# ---------------------------------------------------------------- teams

@app.post("/teams")
async def create_team(request: Request):
    uid = current_user(request)
    data = await read_body(request)
    name = validate_name(data.get("name"))
    cur = DB.execute("INSERT INTO teams (name) VALUES (?)", (name,))
    team_id = cur.lastrowid
    DB.execute(
        "INSERT INTO members (team_id, user_id, role) VALUES (?, ?, 'owner')",
        (team_id, uid),
    )
    DB.commit()
    return JSONResponse({"id": team_id, "name": name, "role": "owner"}, status_code=201)


@app.get("/teams")
async def list_teams(request: Request):
    uid = current_user(request)
    rows = q_all(
        """
        SELECT t.id, t.name, m.role
        FROM members m JOIN teams t ON t.id = m.team_id
        WHERE m.user_id = ?
        ORDER BY t.id
        """,
        (uid,),
    )
    return [{"id": r["id"], "name": r["name"], "role": r["role"]} for r in rows]


@app.get("/teams/{team_id}")
async def get_team(team_id: str, request: Request):
    tid = parse_id(team_id)
    uid = current_user(request)
    role = access(tid, uid)
    team = q_one("SELECT id, name FROM teams WHERE id = ?", (tid,))
    if team is None:
        raise ApiError(404, "team not found")
    members = q_all(
        """
        SELECT m.user_id, u.username, m.role
        FROM members m JOIN users u ON u.id = m.user_id
        WHERE m.team_id = ?
        ORDER BY m.user_id
        """,
        (tid,),
    )
    return {
        "id": team["id"],
        "name": team["name"],
        "role": role,
        "members": [
            {"user_id": m["user_id"], "username": m["username"], "role": m["role"]}
            for m in members
        ],
    }


@app.patch("/teams/{team_id}")
async def patch_team(team_id: str, request: Request):
    tid = parse_id(team_id)
    uid = current_user(request)
    access(tid, uid, OWNER_ONLY)
    data = await read_body(request)
    name = validate_name(data.get("name"))
    DB.execute("UPDATE teams SET name = ? WHERE id = ?", (name, tid))
    DB.commit()
    return {"id": tid, "name": name, "role": "owner"}


@app.delete("/teams/{team_id}")
async def delete_team(team_id: str, request: Request):
    tid = parse_id(team_id)
    uid = current_user(request)
    access(tid, uid, OWNER_ONLY)
    DB.execute("DELETE FROM tasks WHERE team_id = ?", (tid,))
    DB.execute("DELETE FROM invitations WHERE team_id = ?", (tid,))
    DB.execute("DELETE FROM members WHERE team_id = ?", (tid,))
    DB.execute("DELETE FROM teams WHERE id = ?", (tid,))
    DB.commit()
    return Response(status_code=204)


@app.patch("/teams/{team_id}/members/{user_id}")
async def patch_member(team_id: str, user_id: str, request: Request):
    tid = parse_id(team_id)
    target = parse_id(user_id)
    uid = current_user(request)
    access(tid, uid, OWNER_ONLY)
    data = await read_body(request)
    role = data.get("role")
    if not isinstance(role, str) or role not in ROLES:
        raise ApiError(400, "invalid role")
    row = q_one(
        """
        SELECT m.role, u.username
        FROM members m JOIN users u ON u.id = m.user_id
        WHERE m.team_id = ? AND m.user_id = ?
        """,
        (tid, target),
    )
    if row is None:
        raise ApiError(404, "member not found")
    if row["role"] == "owner" and role != "owner" and owner_count(tid) <= 1:
        raise ApiError(409, "a team needs at least one owner")
    DB.execute(
        "UPDATE members SET role = ? WHERE team_id = ? AND user_id = ?",
        (role, tid, target),
    )
    DB.commit()
    return {"user_id": target, "username": row["username"], "role": role}


@app.delete("/teams/{team_id}/members/{user_id}")
async def remove_member(team_id: str, user_id: str, request: Request):
    tid = parse_id(team_id)
    target = parse_id(user_id)
    uid = current_user(request)
    my_role = access(tid, uid)
    if target != uid and my_role != "owner":
        raise ApiError(403, "forbidden")
    row = q_one(
        "SELECT role FROM members WHERE team_id = ? AND user_id = ?",
        (tid, target),
    )
    if row is None:
        raise ApiError(404, "member not found")
    if row["role"] == "owner" and owner_count(tid) <= 1:
        raise ApiError(409, "a team needs at least one owner")
    DB.execute(
        "DELETE FROM members WHERE team_id = ? AND user_id = ?",
        (tid, target),
    )
    DB.execute(
        "UPDATE tasks SET assignee_id = NULL WHERE team_id = ? AND assignee_id = ?",
        (tid, target),
    )
    DB.commit()
    return Response(status_code=204)


# ---------------------------------------------------------------- invitations

@app.post("/teams/{team_id}/invitations")
async def create_invitation(team_id: str, request: Request):
    tid = parse_id(team_id)
    uid = current_user(request)
    access(tid, uid, OWNER_ONLY)
    data = await read_body(request)
    role = data.get("role")
    if not isinstance(role, str) or role not in ("editor", "viewer"):
        raise ApiError(400, "invalid role")
    code = secrets.token_urlsafe(16)
    DB.execute(
        "INSERT INTO invitations (code, team_id, role) VALUES (?, ?, ?)",
        (code, tid, role),
    )
    DB.commit()
    return JSONResponse({"code": code, "role": role}, status_code=201)


@app.get("/teams/{team_id}/invitations")
async def list_invitations(team_id: str, request: Request):
    tid = parse_id(team_id)
    uid = current_user(request)
    access(tid, uid, OWNER_ONLY)
    rows = q_all(
        "SELECT code, role FROM invitations WHERE team_id = ? ORDER BY rowid",
        (tid,),
    )
    return [{"code": r["code"], "role": r["role"]} for r in rows]


@app.delete("/teams/{team_id}/invitations/{code}")
async def delete_invitation(team_id: str, code: str, request: Request):
    tid = parse_id(team_id)
    uid = current_user(request)
    access(tid, uid, OWNER_ONLY)
    cur = DB.execute(
        "DELETE FROM invitations WHERE code = ? AND team_id = ?",
        (code, tid),
    )
    if cur.rowcount == 0:
        DB.rollback()
        raise ApiError(404, "invitation not found")
    DB.commit()
    return Response(status_code=204)


@app.post("/invitations/accept")
async def accept_invitation(request: Request):
    uid = current_user(request)
    data = await read_body(request)
    code = data.get("code")
    if not isinstance(code, str):
        raise ApiError(400, "code is required")
    inv = q_one(
        "SELECT code, team_id, role FROM invitations WHERE code = ?",
        (code,),
    )
    if inv is None:
        raise ApiError(404, "invitation not found")
    team = q_one("SELECT id, name FROM teams WHERE id = ?", (inv["team_id"],))
    if team is None:
        raise ApiError(404, "invitation not found")
    if member_role(team["id"], uid) is not None:
        raise ApiError(409, "already a member")
    DB.execute(
        "INSERT INTO members (team_id, user_id, role) VALUES (?, ?, ?)",
        (team["id"], uid, inv["role"]),
    )
    DB.execute("DELETE FROM invitations WHERE code = ?", (code,))
    DB.commit()
    return {"id": team["id"], "name": team["name"], "role": inv["role"]}


# ---------------------------------------------------------------- tasks

@app.post("/teams/{team_id}/tasks")
async def create_task(team_id: str, request: Request):
    tid = parse_id(team_id)
    uid = current_user(request)
    access(tid, uid, EDIT_ROLES)
    data = await read_body(request)
    f = parse_task_fields(data, tid, partial=False)
    cur = DB.execute(
        """
        INSERT INTO tasks (team_id, title, description, link, assignee_id, done, created_by)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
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
    row = q_one("SELECT * FROM tasks WHERE id = ?", (cur.lastrowid,))
    return JSONResponse(task_dict(row), status_code=201)


@app.get("/teams/{team_id}/tasks")
async def list_tasks(team_id: str, request: Request):
    tid = parse_id(team_id)
    uid = current_user(request)
    access(tid, uid)
    params = request.query_params

    sort = params.get("sort", "created")
    orders = {
        "created": "id ASC",
        "-created": "id DESC",
        "title": "title ASC, id ASC",
    }
    if sort not in orders:
        raise ApiError(400, "invalid sort")

    args = [tid]
    where = "team_id = ?"
    done_raw = params.get("done")
    if done_raw is not None:
        if done_raw == "true":
            where += " AND done = ?"
            args.append(1)
        elif done_raw == "false":
            where += " AND done = ?"
            args.append(0)
        else:
            raise ApiError(400, "invalid done")

    rows = q_all(
        f"SELECT * FROM tasks WHERE {where} ORDER BY {orders[sort]}",
        tuple(args),
    )

    text = params.get("q")
    if text is not None:
        needle = text.casefold()
        rows = [r for r in rows if needle in r["title"].casefold()]

    return [task_dict(r) for r in rows]


@app.get("/teams/{team_id}/tasks/{task_id}")
async def get_task(team_id: str, task_id: str, request: Request):
    tid = parse_id(team_id)
    kid = parse_id(task_id)
    uid = current_user(request)
    access(tid, uid)
    return task_dict(load_task(tid, kid))


@app.patch("/teams/{team_id}/tasks/{task_id}")
async def patch_task(team_id: str, task_id: str, request: Request):
    tid = parse_id(team_id)
    kid = parse_id(task_id)
    uid = current_user(request)
    access(tid, uid, EDIT_ROLES)
    row = load_task(tid, kid)
    data = await read_body(request)
    f = parse_task_fields(data, tid, partial=True)
    if f:
        keys = list(f.keys())
        assignments = ", ".join(f"{k} = ?" for k in keys)
        values = []
        for k in keys:
            v = f[k]
            if k == "done":
                v = 1 if v else 0
            values.append(v)
        values.append(kid)
        DB.execute(f"UPDATE tasks SET {assignments} WHERE id = ?", tuple(values))
        DB.commit()
    row = load_task(tid, kid)
    return task_dict(row)


@app.delete("/teams/{team_id}/tasks/{task_id}")
async def delete_task(team_id: str, task_id: str, request: Request):
    tid = parse_id(team_id)
    kid = parse_id(task_id)
    uid = current_user(request)
    access(tid, uid, EDIT_ROLES)
    load_task(tid, kid)
    DB.execute("DELETE FROM tasks WHERE id = ? AND team_id = ?", (kid, tid))
    DB.commit()
    return Response(status_code=204)


# ---------------------------------------------------------------- board

def esc(value):
    return html.escape("" if value is None else str(value), quote=True)


@app.get("/teams/{team_id}/board")
async def board(team_id: str, request: Request):
    tid = parse_id(team_id)
    uid = current_user(request)
    access(tid, uid)
    team = q_one("SELECT id, name FROM teams WHERE id = ?", (tid,))
    if team is None:
        raise ApiError(404, "team not found")
    members = q_all(
        """
        SELECT m.user_id, u.username, m.role
        FROM members m JOIN users u ON u.id = m.user_id
        WHERE m.team_id = ?
        ORDER BY m.user_id
        """,
        (tid,),
    )
    tasks = q_all("SELECT * FROM tasks WHERE team_id = ? ORDER BY id", (tid,))
    names = {m["user_id"]: m["username"] for m in members}

    member_items = "".join(
        f"<li>{esc(m['username'])} ({esc(m['role'])})</li>" for m in members
    )

    task_rows = []
    for t in tasks:
        description = esc(t["description"])
        if t["link"]:
            title_el = (
                f'<a href="{esc(t["link"])}" title="{description}">'
                f'{esc(t["title"])}</a>'
            )
        else:
            title_el = f'<span title="{description}">{esc(t["title"])}</span>'
        assignee = ""
        if t["assignee_id"] is not None:
            assignee = names.get(t["assignee_id"], "")
        done_text = "yes" if t["done"] else "no"
        task_rows.append(
            f"<tr><td>{title_el}</td>"
            f"<td>{esc(assignee)}</td>"
            f"<td>{done_text}</td></tr>"
        )
    tasks_html = "".join(task_rows)

    page = f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<title>{esc(team["name"])} - board</title>
</head>
<body>
<h1>{esc(team["name"])}</h1>
<h2>Members</h2>
<ul>{member_items}</ul>
<h2>Tasks</h2>
<table border="1">
<thead><tr><th>Title</th><th>Assignee</th><th>Done</th></tr></thead>
<tbody>{tasks_html}</tbody>
</table>
</body>
</html>
"""
    return HTMLResponse(content=page)


# ---------------------------------------------------------------- main

if __name__ == "__main__":
    if len(sys.argv) != 3:
        print("usage: python3 main.py PORT DATADIR", file=sys.stderr)
        sys.exit(2)
    port = int(sys.argv[1])
    datadir = sys.argv[2]
    os.makedirs(datadir, exist_ok=True)
    init_db(os.path.join(datadir, "teams.db"))
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
```