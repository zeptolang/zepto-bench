# Team tasks

We need a small task planner for teams. Users form teams, invite others with a code, and work on the tasks of the team.

## General

- The program is started with two arguments, `PORT` and `DATADIR`. It listens on `127.0.0.1:PORT`. `GET /health` answers 200 as soon as the service is ready.
- Everything is stored in `DATADIR` (we suggest SQLite) and survives a restart. Users may have to log in again after a restart.
- Requests and answers are JSON unless stated otherwise. Ids are integers. Errors are answered with a fitting status and `{"error": "some text"}`. Invalid JSON, missing fields, wrong types and values outside the limits give 400.
- Many people use the service at the same time.

## Users

- `POST /register` `{username, password}` → 201 `{id, username}`. Username: 3-30 letters, digits, `_` or `-`. Password: 8-100 characters. Username taken: 409.
- `POST /login` `{username, password}` → 200 `{token}`; wrong data: 401.
- All other endpoints need `Authorization: Bearer <token>`, otherwise 401.

## Teams and roles

Every member of a team has one role. A `viewer` sees the team and its tasks. An `editor` can also create, change and delete tasks. An `owner` can do everything. Who is not a member gets 404 for everything in the team; a member whose role does not allow something gets 403.

- `POST /teams` `{name}` (1-80 characters) → 201 `{id, name, role}`. The creator becomes owner.
- `GET /teams` → 200 with the user's teams as `{id, name, role}`, where `role` is the user's own.
- `GET /teams/{id}` → 200 `{id, name, role, members: [{user_id, username, role}]}`.
- `PATCH /teams/{id}` `{name}` (owner) → 200 `{id, name, role}`. `DELETE /teams/{id}` (owner) → 204, with all tasks.
- `PATCH /teams/{id}/members/{user_id}` `{role}` (owner) → 200 `{user_id, username, role}`.
- `DELETE /teams/{id}/members/{user_id}` → 204. Owners can remove anybody, others only themselves. Tasks assigned to the removed member become unassigned.
- Unknown members: 404. A team always has at least one owner: if the last owner would be removed or get another role, the answer is 409.

## Invitations

- `POST /teams/{id}/invitations` `{role}` (owner) → 201 `{code, role}`. The role is `editor` or `viewer`.
- `GET /teams/{id}/invitations` (owner) → 200 with the unused invitations `[{code, role}]`.
- `DELETE /teams/{id}/invitations/{code}` (owner) → 204. The code is no longer valid.
- `POST /invitations/accept` `{code}` → 200 `{id, name, role}` of the team. The user becomes a member with the role of the invitation. Every code works once; unknown, used or deleted codes give 404. Who is already a member gets 409; the own role and the code stay as they are.

## Tasks

A task is `{id, team_id, title, description, link, assignee_id, done, created_by}`; `created_by` is the id of the user who created it.

- `POST /teams/{id}/tasks` → 201 with the task. `title`: 1-200 characters, required. `description`: up to 2000, default `""`. `link`: a web address with `http://` or `https://`, up to 500, default null. `assignee_id`: a member of the team, default null. `done`: boolean, default false.
- `GET /teams/{id}/tasks` → 200 with a list. `?sort=` is `created` (default, oldest first), `-created` or `title`; `?done=` is `true` or `false`; other values: 400. `?q=` keeps tasks whose title contains the text, ignoring case.
- `GET`, `PATCH` (any of the five fields) and `DELETE` (204) `/teams/{id}/tasks/{task_id}`. If the task is not in this team: 404.
- `GET /teams/{id}/board` → HTML page with the team name, the members, and all tasks. The title of a task leads to its link, if it has one. The description appears when the mouse is over the title.
