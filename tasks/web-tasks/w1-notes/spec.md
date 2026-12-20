# Notes service

A small HTTP service in which people keep personal notes and let others read single notes.

## Running

The program is started with two arguments, `PORT` and `DATADIR`. It listens on `127.0.0.1:PORT` and answers `GET /health` with 200 as soon as it is ready. All data is stored in the directory `DATADIR` (SQLite is a good choice) and survives a restart, including the logins.

## General rules

- Request and answer bodies are JSON. Every error answer is a JSON object `{"error": "..."}`.
- A body that is not a JSON object, a missing required field, `null`, a wrong type or a value outside the limits gives 400. Unknown fields, and fields that the client cannot set, are ignored.
- A request body over 1,000,000 bytes is refused with 413.
- Lengths are counted in characters. Times are Unix times in milliseconds and are set by the server.

## Accounts

- `POST /register` `{"username", "password"}`: 201 with `{"id", "username"}`. A username has 3 to 30 characters, only `A-Z a-z 0-9 _`. A password has 8 to 200 characters. 409 if the username is taken; each username exists only once.
- `POST /login` `{"username", "password"}`: 200 with `{"token"}`; 401 if the username or the password is wrong. Each login has its own token.
- `POST /logout`: 204. The token of this request is no longer valid; other logins stay.
- `GET /me`: 200 with `{"id", "username"}`.

Everything except `/health`, `/register` and `/login` needs the header `Authorization: Bearer TOKEN`. Without a valid token the answer is 401, whatever else is wrong with the request.

## Notes

A note is `{"id", "title", "text", "tag", "owner", "created_at", "updated_at"}`. `id` is a number given by the server, `owner` is the username of the user who created it. `title` (required) has 1 to 200 characters, `text` at most 10,000, `tag` at most 30; the last two are optional and default to `""`.

- `POST /notes`: 201 with the new note.
- `GET /notes`: 200 with `{"notes": [...]}`, only the user's own notes. Optional parameters, also combined:
  - `q`: only notes whose title or text contains this text, upper and lower case being equal. `%` is an ordinary character.
  - `tag`: only notes with exactly this tag.
  - `sort`: `created_at` (default), `updated_at` or `title`; `order`: `asc` (default) or `desc`. Equal values are ordered by `id` in the same direction.
  - `limit`: 1 to 100, default 50; `offset`: 0 or more, default 0.
  - Any other value of `sort`, `order`, `limit` or `offset` gives 400.
- `GET /notes/ID`: 200 with the note.
- `PUT /notes/ID` with any of `title`, `text`, `tag`: 200 with the changed note. Fields that are left out keep their value. `updated_at` is renewed.
- `DELETE /notes/ID`: 204.

## Sharing

The owner can share a note with other users, who can then read it but not change it.

- `POST /notes/ID/shares` `{"username"}`: 201 with `{"username"}`, also if it was shared with that user before. 404 if there is no such user, 400 for the owner's own name.
- `GET /notes/ID/shares`: 200 with `{"usernames": [...]}`.
- `DELETE /notes/ID/shares/USERNAME`: 204; 404 if the note is not shared with that user.
- `GET /shared`: 200 with `{"notes": [...]}`, all notes that others share with the user, ordered by `id`.

Only the owner and the users it is shared with can read a note. Only the owner can change, delete or share it and see with whom it is shared: a user who may only read the note gets 403 for that. For everybody else the note does not exist: 404, as for an unknown ID.
