# Support desk

Our customers ask for help here, and our support agents answer.

## General

- The program is started with two arguments, `PORT` and `DATADIR`. It listens on `127.0.0.1:PORT`. `GET /health` answers 200 as soon as the service is ready.
- Everything is stored in `DATADIR` and survives a restart.
- Requests and answers are JSON. Ids are integers. Errors are answered with a fitting status and `{"error": "some text"}`. Invalid JSON, missing required fields, `null`, wrong types and values outside the limits, also in the query, give 400. Unknown fields are ignored. Unknown ids give 404.
- Many people use the service at the same time. A body may have up to 1 MB.

## Accounts

- `POST /register` `{username, password}` → 201 `{id, username, role}` with the role `customer`. Username: 3-30 letters, digits, `_` or `-`. Password: 8-100 characters. Username taken: 409.
- `POST /agents` with the same fields → 201, an account with the role `agent`. `DELETE /agents/{id}` → 204: account and tokens are no longer valid, the agent's tickets are unclaimed again, messages stay. Both need no login, but the header `X-Admin-Key` with the value of the environment variable `ADMIN_KEY`, otherwise 403.
- `POST /login` `{username, password}` → 200 `{token}`; wrong data: 401. `POST /logout` → 204, ends the token.
- Everything below needs `Authorization: Bearer <token>`, otherwise 401. Endpoints marked (agent) or (customer) give 403 to the other role.

## Tickets

A ticket is `{id, subject, priority, status, customer, agent, message_count}`. `customer` and `agent` are usernames; `agent` is `null` while nobody has claimed it. Agents see all tickets. For customers the tickets of others do not exist: 404.

- `POST /tickets` (customer) `{subject, text, priority}` → 201 with the ticket, status `open`. Subject: 1-120 characters. Text: 1-5000 characters, it becomes the first message. Priority: `low`, `normal` (default) or `high`.
- `GET /tickets` → 200 `{total, tickets}`. `?status=`, `?priority=` and `?agent=` (a username) filter; `?q=` keeps tickets whose subject or messages contain the text, ignoring case. `?sort=` is `newest` (default) or `priority` (high first, equal ones oldest first). `?limit=` 1-100, default 20; `?offset=` from 0, default 0. `total` counts all matches.
- `GET /tickets/{id}` → 200 with the ticket and additionally `messages`, oldest first. A message is `{id, author, text, internal}`.
- `POST /tickets/{id}/messages` `{text, internal}` → 201 with the message. `internal`: optional boolean, default false. Internal notes are for agents only: customers who send `internal: true` get 403, and they never notice that a note exists, neither in `messages` and `message_count` nor elsewhere.
- A message of an agent changes the status to `waiting`, a message of the customer to `open`. Internal notes change nothing.
- `POST /tickets/{id}/claim` (agent) → 200 with the ticket, which now belongs to this agent. 409 if it already has an agent, is solved or closed, or if the agent already has 5 open or waiting tickets.
- `POST /tickets/{id}/solve` (agent) → 200 with the ticket, status `solved`; 409 unless it is open or waiting.
- `POST /tickets/{id}/close` → 200 with the ticket, status `closed`. Afterwards messages, claim, solve and close give 409.
- `POST /tickets/{id}/rating` (customer) `{stars, comment}` → 201 `{stars, comment}`. Stars: integer, 1-5. Comment: optional, up to 500 characters, default empty. 409 unless the ticket is solved or closed, and for a second rating.

## Report

`GET /report` (agent) → 200 `{open, waiting, solved, closed, average_stars, agents}`: the number of tickets per status, the average of all ratings, and all agents sorted by name, `{agent, tickets, average_stars}`, with the number and average rating of the tickets that belong to them now. Averages are rounded to 2 decimals, `null` without ratings.
