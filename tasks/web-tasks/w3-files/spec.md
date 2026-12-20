# File store

An HTTP service in which every user has a small private folder of files.

## Running

The program is started with two arguments, `PORT` and `DATADIR`. It listens on `127.0.0.1:PORT` and answers `GET /health` with 200 as soon as it is ready. All data is stored in the directory `DATADIR` and survives a restart, including the logins.

The files themselves are kept as ordinary files, unchanged, at `DATADIR/files/USERNAME/NAME`, because our backup tool copies single files from there. Everything else (users, logins, details of the files) can be stored as you like in `DATADIR`; SQLite is a good choice.

## General rules

- Except for the content of files, bodies are JSON. Every error answer is a JSON object `{"error": "..."}`.
- A JSON body that is not an object, a missing required field, `null`, a wrong type or a value outside the limits gives 400. Unknown fields, and fields that the client cannot set, are ignored.
- Times are Unix times in milliseconds, set by the server.

## Accounts

- `POST /register` `{"username", "password"}`: 201 with `{"username"}`. A username has 3 to 30 characters, only `A-Z a-z 0-9 _`; a password has 8 to 200 characters. 409 if the username is taken.
- `POST /login` `{"username", "password"}`: 200 with `{"token"}`; 401 if the username or the password is wrong. Each login has its own token.
- `POST /logout`: 204. The token of this request is no longer valid; other logins stay.

Everything except `/health`, `/register` and `/login` needs the header `Authorization: Bearer TOKEN`; without a valid token the answer is 401.

## Files

Users see and change only their own files. Two users can have files with the same name, which are independent of each other.

A name has 1 to 100 characters. It must not contain `/`, `\`, `"` or control characters, and must not be `.` or `..`. Everything else is allowed, such as spaces, `%` and `ü`. In addresses the name is percent-encoded as UTF-8. An invalid name gives 400, a name that the user has no file for gives 404.

- `PUT /files/NAME`: the body is the content of the file, any bytes, also none. 201 if the file is new, 200 if it replaced an existing one, both with `{"name", "size", "modified_at"}`; `size` is in bytes.
- `GET /files/NAME`: 200 with exactly the bytes that were uploaded. `Content-Type` is the one sent with the upload (`application/octet-stream` if there was none), and `Content-Disposition` is `attachment` with the name as `filename`, so that browsers save the file under its name.
- `DELETE /files/NAME`: 204.
- `POST /files/NAME/rename` `{"new_name"}`: 200 with `{"name", "size", "modified_at"}` of the renamed file. 400 if the new name is invalid, 409 if the user already has a file with the new name; nothing changes then.
- `GET /files`: 200 with `{"files": [{"name", "size", "modified_at"}, ...], "used", "limit"}`: all files of the user, the sum of their sizes, and the limit. Optional parameters: `sort`: `name` (default), `size` or `modified_at`; `order`: `asc` (default) or `desc`. Equal values are ordered by name, ascending. Any other value gives 400.

## Space limit

The files of one user have at most 1,000,000 bytes in total, at any moment. An upload that would exceed this gives 413 and changes nothing: a file that it would have replaced keeps its old content. When a file is replaced, only the new size counts. Deleting files frees their space.
