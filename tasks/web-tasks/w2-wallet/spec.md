# Wallet service

An HTTP service in which users put money into their account and send it to each other.

## Running

The program is started with two arguments, `PORT` and `DATADIR`. It listens on `127.0.0.1:PORT` and answers `GET /health` with 200 as soon as it is ready. All data is stored in the directory `DATADIR` (SQLite is a good choice) and survives a restart, including the logins.

## General rules

- Request and answer bodies are JSON. Every error answer is a JSON object `{"error": "..."}`.
- A body that is not a JSON object, a missing required field, `null`, a wrong type or a value outside the limits gives 400. Unknown fields, and fields that the client cannot set, are ignored.
- Money is counted in cents. An `amount` is a JSON integer from 1 to 100,000,000. Nothing else is an amount: no fraction, no string, no `true`.
- The server sets times, as Unix times in milliseconds.

## Accounts

- `POST /register` `{"username", "password"}`: 201 with `{"username", "balance": 0}`. A username has 3 to 30 characters, only `A-Z a-z 0-9 _`; a password has 8 to 200 characters. 409 if the username is taken.
- `POST /login` `{"username", "password"}`: 200 with `{"token"}`; 401 if the username or the password is wrong.

Everything except `/health`, `/register` and `/login` needs the header `Authorization: Bearer TOKEN`; without a valid token the answer is 401.

- `GET /account`: 200 with `{"username", "balance"}` of the user. Nobody sees the balance of another user.
- `POST /deposits` `{"amount"}`: adds money to the user's own account, 201 with `{"amount", "balance"}`, where `balance` is the new balance.

A balance is never negative and never above 1,000,000,000. No money appears or disappears in a transfer.

## Transfers

A transfer is `{"id", "from", "to", "amount", "note", "created_at"}`; `from` and `to` are usernames, `id` is a number given by the server.

- `POST /transfers` `{"to", "amount", "note"}`: sends money from the logged-in user to the user `to`, 201 with the transfer. `note` is optional, at most 200 characters, default `""`. Errors (no money moves):
  - 400 for an invalid amount or note, or if `to` is the sender;
  - 404 if there is no user `to`;
  - 409 if the sender has too little money, or if the receiver's balance would exceed the maximum. (A deposit that would exceed it also gives 409.)
- `GET /transfers/ID`: 200 with the transfer. Only its sender and receiver can see it; for others it is 404, like an unknown ID.
- `GET /transfers`: the user's history, 200 with `{"transfers": [...]}`: all transfers that the user sent or received. Optional parameters, also combined:
  - `direction`: `in`, `out` or `all` (default);
  - `with`: only transfers with this other user; an unknown name gives an empty list;
  - `sort`: `created_at` (default) or `amount`; `order`: `desc` (default) or `asc`. Equal values are ordered by `id` in the same direction;
  - `limit`: 1 to 100, default 50; `offset`: 0 or more, default 0.
  - Any other value of `direction`, `sort`, `order`, `limit` or `offset` gives 400.

## Repeating a transfer safely

Clients on bad networks repeat requests. So `POST /transfers` accepts the optional header `Idempotency-Key` with 1 to 100 characters (longer: 400).

- After a successful transfer with this key and the same `to`, `amount` and `note`, no money moves: the answer is 201 with the original transfer.
- After a successful transfer with different values: 422, and no money moves.
- A failed transfer does not use up its key.
- Keys belong to the user; two users can use the same key.
