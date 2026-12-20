# Meeting rooms

Our office has several meeting rooms. The office manager maintains the rooms, employees book them, and a screen beside every door shows the bookings of the day.

## General

- The program is started with two arguments, `PORT` and `DATADIR`. It listens on `127.0.0.1:PORT`. `GET /health` answers 200 as soon as the service is ready.
- Everything is stored in `DATADIR` (we suggest SQLite) and survives a restart.
- Requests and answers are JSON unless stated otherwise. Ids are integers. Errors are answered with a fitting status and `{"error": "some text"}`. Invalid JSON, missing required fields, `null`, wrong types and values outside the limits, also in the query, give 400. Unknown fields are ignored. Unknown ids give 404.
- Many people use the service at the same time.

## Access

- `POST /register` `{username, password}` → 201 `{id, username}`. Username: 3-30 letters, digits, `_` or `-`. Password: 8-100 characters. Username taken: 409.
- `POST /login` `{username, password}` → 200 `{token}`; wrong data: 401. `POST /logout` (user) → 204; the token is no longer valid.
- Endpoints marked (user) need `Authorization: Bearer <token>`, otherwise 401.
- The office manager sends the header `X-Admin-Key` with the value of the environment variable `ADMIN_KEY`. Endpoints marked (manager) answer 403 without the right key; they need no login.

## Rooms

- `POST /rooms` (manager) `{name, capacity}` → 201 with the room `{id, name, capacity}`. Name: 1-60 characters; existing name: 409. Capacity: integer, 1-500.
- `GET /rooms` (user) → 200 with a list of rooms, sorted by name. `?people=8` keeps rooms with at least this capacity (1-500). `?free_from=2031-05-20T09:30&free_to=2031-05-20T11:00` keeps rooms without a booking in this time; both are needed together, and `free_from` must be before `free_to`.
- `DELETE /rooms/{id}` (manager) → 204, with all its bookings.

## Bookings

A booking is `{id, room_id, start, end, title, private, booked_by}`. `start` and `end` are local times like `2031-05-20T09:30`; `booked_by` is the username.

- `POST /rooms/{id}/bookings` (user) `{start, end, title, private, weeks}` → 201 with a list of the new bookings. Title: 1-100 characters. `private`: optional boolean, default false. `weeks`: optional integer, 1-12, default 1; with 3, the same booking is also made for the two following weeks, on the same weekday at the same time. If one of them is not possible, none is made.
- A booking starts and ends on the same day, at a full quarter of an hour, not before 07:00 and not after 20:00. It lasts 15 minutes to 4 hours. Otherwise: 400.
- 409 if the room is already booked in this time (a booking may start when another one ends), or if the user would have more than 6 hours of bookings on one day, all rooms together.
- `GET /rooms/{id}/bookings?date=2031-05-20` (user) → 200 with the list of bookings of this day, sorted by start. `date` is required.
- `GET /bookings` (user) → 200 with the user's own bookings. `?sort=` is `start` (default), `-start` or `title`. `?q=` keeps bookings whose title contains the text, ignoring case.
- `PATCH /bookings/{id}` (user) with any of `{start, end, title, private}` → 200 with the booking. The same rules apply. `DELETE /bookings/{id}` (user) → 204. Only the user who booked can do both, others get 403.
- If a booking is private, everybody except the user who booked it sees the title `Private` instead of the real one.
- `GET /rooms/{id}/screen?date=2031-05-20` → HTML page for the screen, without login: the name of the room, and for every booking of this day the start and end (like `09:30`), the title and who booked. `date` is required.
