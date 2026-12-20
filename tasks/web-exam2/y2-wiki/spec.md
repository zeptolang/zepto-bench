# Team wiki

Our team collects its knowledge in this small wiki, with old versions and links between pages.

## General

- Started with two arguments, `PORT` and `DATADIR`, the program listens on `127.0.0.1:PORT`. `GET /health` answers 200 when it is ready. Everything is stored in `DATADIR` and survives a restart.
- Requests and answers are JSON, except for the HTML pages. Errors have a fitting status and `{"error": "some text"}`. Invalid JSON, missing required fields, `null`, wrong types and values outside the limits, also in the query, give 400. Unknown fields are ignored. Unknown pages and versions give 404.
- Nobody has to log in, but endpoints marked (editor) need the header `X-Editor-Key` with the value of the environment variable `EDITOR_KEY`, otherwise they give 403.

## Pages

- A page has a name of 1-60 lower-case letters, digits and hyphens, for example `first-steps`. Other names give 400 when a page is written.
- `PUT /api/pages/{name}` `{title, text, author, tags, version}` writes a page: 201 if it is new, otherwise 200, with the page `{name, title, text, author, tags, version, updated, locked}`. Title: 1-100 characters. Text: 0-50,000 characters. Author: 1-50 characters. Tags: optional list of up to 10 names like those of pages, but with at most 30 characters, default `[]`; answers contain every tag once, in alphabetical order.
- A new page has version 1, every change adds 1. When an existing page is changed, `version` is the version that the author has read. If it is missing or not the current one: 409, nothing changes. New pages do not need it. `updated` is the time of the change in UTC, like `2031-05-20T09:30:00Z`.
- `GET /api/pages/{name}` → 200 with the page. `GET /api/pages` → 200 `{total, pages}` with all fields of a page except `text`. `?tag=` keeps pages with this tag, `?q=` pages whose title or text contains this text, ignoring case. `?sort=` is `name` (default), `title` or `-version`; pages that are equal are sorted by name. `limit` (1-100, default 20) and `offset` (default 0) select a part; `total` counts all matching pages.
- `GET /api/tags` → 200 `[{tag, pages}]` with the number of pages, highest first, then alphabetical.
- `DELETE /api/pages/{name}` (editor) → 204, with all versions. A new page may get the same name later.
- `PUT /api/pages/{name}/lock` (editor) `{locked}` → 200 with the page. New pages are not locked. A locked page can only be written or restored with the header `X-Editor-Key`, otherwise: 403. Locking does not change the version.

## Versions

- `GET /api/pages/{name}/versions` → 200 `[{version, title, author, updated}]`, newest first. `GET /api/pages/{name}/versions/{version}` → 200 `{version, title, text, author, tags, updated}`.
- `POST /api/pages/{name}/restore` `{version, author}` → 200 with the page. This is a new version with the title, text and tags of the old one.

## Links

- In a text, `[[first-steps]]` is a link to this page, `[[first-steps|Start here]]` the same with another text. The page does not have to exist.
- `GET /api/pages/{name}/backlinks` → 200 `[{name, title}]`, the pages whose current text links to this one, sorted by name, even if it does not exist.
- `GET /api/wanted` → 200 `[{name, pages}]`: names that are linked but do not exist, with the number of pages that link there, the highest first, then alphabetical.

## HTML

- `GET /wiki/{name}` shows title, author, tags and text of a page. An empty line starts a new paragraph, a line that starts with `# ` is a heading, `**important**` is bold. Links to pages lead to `/wiki/{name}` and show the name or the other text. `[our shop](https://example.com)` is a link to another site. Unknown pages: 404, also as HTML.
- `GET /wiki?q=` shows a search field with the text of `q` and the titles of the pages found, as links; without `q` all pages.
