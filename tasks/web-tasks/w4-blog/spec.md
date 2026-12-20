# Blog with guestbook

A small public blog. Everybody may write posts and comments without an account. There are HTML pages for readers and a JSON API for our app. Only the administrator can delete.

## Running

The program is started with two arguments, `PORT` and `DATADIR`. It listens on `127.0.0.1:PORT` and answers `GET /health` with 200 as soon as it is ready. All data is stored in the directory `DATADIR` (SQLite is a good choice) and survives a restart. The administrator's password is in the environment variable `ADMIN_PASSWORD`. If it is missing or empty, there is no administrator.

## API

Bodies are JSON. Every error answer of the API is a JSON object `{"error": "..."}`. A body that is not a JSON object, a missing required field, `null`, a wrong type or a value outside the limits gives 400. Unknown fields, and fields that the client cannot set, are ignored. A request body over 1,000,000 bytes is refused with 413. Times are Unix times in milliseconds, set by the server.

- `POST /api/posts` with `title` (1 to 200 characters), `author` (1 to 50), `text` (1 to 10,000) and optionally `website` and `email`: 201 with the new post.
- `POST /api/posts/ID/comments` with `author` (1 to 50), `text` (1 to 2,000) and optionally `website` and `email`: 201 with the new comment; 404 if there is no such post.
- `GET /api/posts`: 200 with `{"posts": [...]}`. Optional parameters, also combined: `author`: only posts with exactly this author; `q`: only posts whose title or text contains this text, ignoring case; `sort`: `created_at` (default), `title` or `author`; `order`: `desc` (default) or `asc`, where equal values are ordered by `id` in the same direction; `limit`: 1 to 100, default 20; `offset`: default 0. Any other value of the last four gives 400.
- `GET /api/posts/ID`: 200 with the post and `"comments": [...]`, oldest first; else 404.
- `DELETE /api/posts/ID` deletes a post with its comments, `DELETE /api/comments/ID` deletes one comment: 204; 404 if there is none. Both need the administrator's password in the header `X-Admin-Password`, otherwise 401.

A post is `{"id", "title", "author", "text", "website", "created_at"}`, a comment `{"id", "post_id", "author", "text", "website", "created_at"}`; ids are numbers given by the server.

`website` is an address that begins with `http://` or `https://`, at most 300 characters; anything else gives 400. It is `null` in answers if it was not given.

`email` (at most 100 characters) is only for the administrator: when a `GET` request of the API has the right `X-Admin-Password`, posts and comments also have the field `email` (`null` if not given). Nobody else ever sees it.

## Pages

All pages are HTML in UTF-8. Titles, names and texts appear exactly as they were typed, whatever characters they contain.

- `GET /`: the 20 newest posts, the newest first. Each title links to `/posts/ID`, next to it is the author. There is a search form with the input field `q`. `GET /?q=WORD` shows only posts that contain the word as in the API, says `Results for: WORD` and keeps the word in the field.
- `GET /posts/ID`: the post with title, author and text, and all its comments with author and text. Line breaks in texts are shown as `<br>`. If a post or comment has a website, the author's name is a link to it. The page also contains:
  - `<meta name="description" content="...">` with the first 150 characters of the text of the post;
  - `<script type="application/json" id="post-data">` with the same JSON as `GET /api/posts/ID` without the administrator's password, for our statistics.
- An unknown post gives a page with status 404.
