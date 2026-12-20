# Short links

We need a service that turns long addresses into short links, like bit.ly. Registered users create links, everybody can follow them, and the owner sees how often that happened.

## General

- The program is started with two arguments, `PORT` and `DATADIR`. It listens on `127.0.0.1:PORT`. `GET /health` answers 200 as soon as the service is ready.
- Everything is stored in `DATADIR` (we suggest SQLite) and survives a restart. Users may have to log in again after a restart.
- Requests and answers are JSON unless stated otherwise. Errors are answered with a fitting status and `{"error": "some text"}`. Invalid JSON, missing fields, wrong types and values outside the limits give 400.
- Many people use the service at the same time.

## Users

- `POST /register` `{username, password}` → 201 `{id, username}`. Username: 3-30 letters, digits, `_` or `-`. Password: 8-100 characters. Username taken: 409.
- `POST /login` `{username, password}` → 200 `{token}`; wrong data: 401.
- Users send `Authorization: Bearer <token>`. All endpoints under `/links` need a valid token, otherwise 401.

## Links

A link is `{slug, url, title, clicks, max_clicks, created_at, expires_at}`.

- `POST /links` `{url, slug, title, max_clicks, expires_in}` → 201 with the link. Only `url` is required.
  - `url`: a complete web address with `http://` or `https://`, up to 2000 characters.
  - `slug`: the short name, 3-30 letters, digits, `_` or `-`. If it is taken: 409. Without it the service chooses a random one with 8 letters and digits.
  - `title`: up to 100 characters, default `""`.
  - `max_clicks`: integer 1 to 1000000. The link works for this many clicks. Default: null, no limit.
  - `expires_in`: integer 1 to 31536000, the number of seconds until the link expires. Default: never. The answer contains the moment as `expires_at` (like `2026-05-01T12:00:00Z`) or null.
- `GET /links` → 200 with a list of the user's own links. `?sort=` is `created` (default, newest first), `clicks` (most clicks first) or `slug` (alphabetical); other values: 400. `?q=` keeps links whose title contains the text, ignoring case.
- `GET /links/{slug}` → 200 with the link.
- `PATCH /links/{slug}` with any of `url`, `title`, `max_clicks`, `expires_in` → 200 with the link. Null removes the click limit or the expiry. The slug cannot be changed.
- `DELETE /links/{slug}` → 204. The link stops working, its statistics are deleted, and the slug is free again.
- `GET /links/{slug}/stats` → 200 `{clicks, referrers: [{referrer, clicks}]}`, the most frequent referrer first.
- `GET /links/{slug}/page` → the statistics as an HTML page: the title as heading, the target address as a clickable link, the number of clicks, and a table of the referrers with their clicks. Referrers that are web addresses are clickable.

A link belongs to the user who created it. For everybody else, and for unknown slugs, all endpoints with `/links/{slug}` answer 404.

## Following a link

- `GET /s/{slug}` (no login) → 302 with the `Location` header set to the address of the link. This counts as one click. The `Referer` header of the request is stored for the statistics, cut to 500 characters; without one it is counted as `""`.
- Unknown slug: 404. Expired link, or `max_clicks` reached: 410. These do not count as clicks.
