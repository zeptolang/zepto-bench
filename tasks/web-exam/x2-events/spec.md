# Event sign-up

For clubs and private parties: somebody creates an event and shares its address, guests sign up. Nobody needs an account. The host and every guest get a secret key instead.

## General

- The program is started with two arguments, `PORT` and `DATADIR`. It listens on `127.0.0.1:PORT`. `GET /health` answers 200 as soon as the service is ready.
- Everything is stored in `DATADIR` (we suggest SQLite) and survives a restart.
- Requests and answers are JSON unless stated otherwise. Errors are answered with a fitting status and `{"error": "some text"}`. Invalid JSON, missing required fields, wrong types and values outside the limits, also in the query, give 400, and so does `null`, except for `website`. Unknown fields are ignored. Unknown events and guests give 404.
- Many people use the service at the same time.

## Keys

Creating an event gives a `host_key`, signing up gives a `guest_key`. They appear in this one answer only. A key is sent as `Authorization: Bearer <key>`. Endpoints marked (host) need the host key of the event. Endpoints marked (guest) need the key of this guest or the host key of the event. Without the right key: 403.

## Events

An event is `{id, title, description, website, starts_at, seats, listed, seats_left, waiting}`. `id` is a text. `seats_left` counts the seats not taken by confirmed guests, `waiting` the guests on the waiting list.

- `POST /events` → 201 with the event and `host_key`. `title`: 1-100 characters. `description`: up to 2000, default `""`. `website`: `http://` or `https://` address, up to 300, default `null`. `starts_at`: local time like `2031-05-20T19:30`. `seats`: integer, 1-1000. `listed`: boolean, default true.
- `GET /events` → 200 with a list of events. `?sort=` is `starts_at` (default) or `title`. `?q=` keeps events whose title contains the text, ignoring case. An event with `listed` false never appears here: only people who were given its address can find it.
- `GET /events/{id}` → 200 with the event.
- `PATCH /events/{id}` (host) with any of the six fields → 200 with the event. Fewer seats than are confirmed: 409.
- `DELETE /events/{id}` (host) → 204, with all guests.

## Guests

A guest is `{id, name, email, seats, note, status}`; `id` is an integer, `status` is `confirmed` or `waiting`.

- `POST /events/{id}/guests` → 201 with the guest and `guest_key`. `name`: 1-60 characters. `email`: up to 100, with text before and after an `@`; if it has already signed up for this event, ignoring case: 409. `seats`: integer, 1-5, default 1. `note`: up to 300, default `""`.
- `GET /events/{id}/guests` (host) → 200 with the list in the order of sign-up.
- `GET`, `PATCH` (`name`, `seats`, `note`) and `DELETE` (204) `/events/{id}/guests/{guest_id}` (guest).
- `GET /events/{id}/guests.csv` (host) → CSV file (`text/csv`, UTF-8) for Excel with the first line `name,email,seats,note,status`, in the order of sign-up.

## Waiting list

A new guest is confirmed if enough seats are left, otherwise waiting. When seats become free, also because the event gets more seats, the waiting guests are checked in the order of sign-up: whoever fits into the seats left is confirmed, the others are skipped and keep their place. A waiting guest who changes `seats` keeps the place and is confirmed if there is room now. A confirmed guest who wants more additional seats than are left gets 409, and nothing changes.

## Page

`GET /e/{id}` → HTML page for everybody: title, description, website as a link, start, seats left and the names of the confirmed guests. E-mail addresses, notes and waiting guests are for the host only.
