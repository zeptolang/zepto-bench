# Expense reports

Our employees collect their business expenses here: by hand or by importing a CSV file. At the end of the month they export them, and the accounting department opens the file in Excel.

## General

- The program is started with two arguments, `PORT` and `DATADIR`. It listens on `127.0.0.1:PORT`. `GET /health` answers 200 as soon as the service is ready.
- Everything is stored in `DATADIR` (we suggest SQLite) and survives a restart. Users may have to log in again after a restart.
- Requests and answers are JSON unless stated otherwise. Ids are integers. Errors are answered with a fitting status and `{"error": "some text"}`. Invalid JSON, missing fields, wrong types and values outside the limits, also in the query, give 400. Request bodies over 1 MB give 413.
- Many people use the service at the same time.

## Users

- `POST /register` `{username, password}` → 201 `{id, username}`. Username: 3-30 letters, digits, `_` or `-`. Password: 8-100 characters. Username taken: 409.
- `POST /login` `{username, password}` → 200 `{token}`; wrong data: 401.
- All other endpoints need `Authorization: Bearer <token>`, otherwise 401. Users only see and change their own expenses; those of others give 404.

## Expenses

An expense is `{id, amount, category, date, comment}`. `amount` is an integer in cents, 1 to 100000000. `category`: 1-50 characters. `date`: an existing day like `2026-03-31`, from 2000 to 2099. `comment`: up to 500 characters, optional, default `""`.

- `POST /expenses` → 201 with the expense.
- `GET /expenses/{id}` → 200. `PUT /expenses/{id}` replaces all fields → 200 with the expense. `DELETE /expenses/{id}` → 204.
- `GET /expenses` → 200 `{total, items}`. `total` is the number of all matching expenses, `items` is one page of them. Query parameters, all optional:
  - `category` (exact), `from` and `to` (dates, inclusive), `min` and `max` (cents, inclusive)
  - `sort`: `date` (default), `amount` or `category`; `order`: `asc` or `desc` (default)
  - `limit`: 1 to 200, default 50; `offset`: default 0
- `GET /reports/monthly?year=2026` → 200 `[{month, count, total}]`, for example `{"month": "2026-03", "count": 2, "total": 4650}`, in the order of the months. Months without expenses are left out. `year` is required.

## Budget

- `PUT /budget` `{monthly}` sets the user's own budget per month in cents (1 to 1000000000), or null for none (default) → 200 `{monthly}`. `GET /budget` → 200 `{monthly}`.
- A new or changed expense, or an import, is refused with 409 if the total of a month would then be above the budget. Nothing is stored in this case.

## Import and export

- `POST /expenses/import` with a CSV file as the body (`text/csv`, UTF-8) → 201 `{imported}` with the number of new expenses. The first line is `date,amount,category,comment`. The amount is written in euros like `12.50` or `12`, with at most two decimals. Fields may be quoted with `"` as usual in CSV. At most 1000 expenses per file. If a line is wrong, nothing is imported and the answer is 400 with `{"error": "...", "line": 3}`; the first line of the file is line 1.
- `GET /expenses/export` → 200 with a CSV file (`text/csv`, UTF-8) with the same columns and the amount like `12.50`, oldest expense first. It accepts the filters `category`, `from`, `to`, `min` and `max`. The browser saves it as `expenses.csv`, or with `?name=march` (up to 50 characters) as `march.csv` (header `Content-Disposition: attachment`).
