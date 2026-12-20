# Town library

Software for our small library. The staff lend books and take them back, readers look at their loans and reserve books from home.

## General

- The program is started with two arguments, `PORT` and `DATADIR`. It listens on `127.0.0.1:PORT`. `GET /health` answers 200 as soon as the service is ready.
- Everything is stored in `DATADIR` (we suggest SQLite) and survives a restart.
- Requests and answers are JSON. Ids are integers, dates are like `2031-05-20`, money is in cents. Errors are answered with a fitting status and `{"error": "some text"}`. Invalid JSON, missing fields, `null`, wrong types and values outside the limits, also in the query, give 400. Unknown fields are ignored. Unknown ids give 404.
- Many people use the service at the same time.

## Access

- The staff send the header `X-Admin-Key` with the value of the environment variable `ADMIN_KEY`. Endpoints marked (staff) answer 403 without the right key.
- `POST /readers` (staff) `{name, email, password}` → 201 `{id, name, email}`. Name: 1-80 characters. E-mail: up to 100, with an `@`; existing one, ignoring case: 409. Password: 8-100.
- `POST /login` `{email, password}` → 200 `{token}`; wrong data: 401. Endpoints marked (reader) need `Authorization: Bearer <token>`, otherwise 401.

## Books

A book is `{id, isbn, title, author, copies, available}`. `available` counts the copies that are neither lent nor set aside.

- `POST /books` (staff) `{isbn, title, author, copies}` → 201 with the book. Title, author: 1-200 characters. Copies: 1-100. ISBN: 13 digits, also with hyphens between them, answered without hyphens; existing one: 409. Multiply the digits alternately by 1 and 3, beginning with 1: if the sum is not divisible by 10, the ISBN is wrong (400).
- `GET /books` (everybody) → 200 with a list. `?sort=` is `title` (default) or `author`. `?q=` keeps books whose title or author contains the text, ignoring case. `?available=true` keeps books with available copies.

## Loans

A loan is `{id, book_id, reader_id, date, due, returned, fine}`. `due` is 21 days after `date`. `returned` is `null` and `fine` 0 until the book is back.

- `POST /loans` (staff) `{book_id, reader_id, date}` → 201 with the loan. 409 if no copy is available or set aside for this reader, or if the reader already has this book, has 5 books, or owes more than 500 cents.
- `POST /loans/{id}/return` (staff) `{date}` → 200 with the loan, `returned` set to `date`. The fine is 20 cents for every day after `due`, at most 1000. Earlier than the date of the loan: 400. Already returned: 409.
- `POST /loans/{id}/renew` (reader) → 200 with the loan, `due` 21 days later than before. 409 if it is returned, was already renewed twice, or somebody is waiting for the book. Loans of others: 404.
- `POST /readers/{id}/payments` (staff) `{amount}`, an integer from 1 → 200 `{owed}`: unpaid fines after the payment. More than owed: 409.

## Reservations

A reservation is `{id, book_id, status}`; `status` is `waiting` or `ready`.

- `POST /reservations` (reader) `{book_id}` → 201 with the reservation, `waiting`. 409 if a copy is available, or if the reader has the book or has already reserved it.
- When a copy comes back, it is set aside for the reader who has waited longest, whose reservation becomes `ready`. Lending the book to this reader ends the reservation.
- `DELETE /reservations/{id}` (reader) → 204. A copy that was set aside goes to the next waiting reader. Reservations of others: 404.
- `GET /me` (reader) → 200 `{id, name, email, owed, loans, reservations}` with the books not yet returned and the reservations, both oldest first.
