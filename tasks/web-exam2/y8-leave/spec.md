# Leave requests

Employees ask for days off, their manager decides, human resources (HR) keeps the overview.

## General

- The program is started with two arguments, `PORT` and `DATADIR`. It listens on `127.0.0.1:PORT`. `GET /health` answers 200 as soon as the service is ready.
- Everything is stored in `DATADIR` and survives a restart.
- Requests and answers are JSON unless stated otherwise. Ids are integers, dates are like `2031-05-20`. Errors are answered with a fitting status and `{"error": "some text"}`. Invalid JSON, missing required fields, `null`, wrong types and values outside the limits, also in path and query, give 400 unless stated otherwise. Unknown fields are ignored. Unknown ids give 404.
- Many people use the service at the same time.

## Access

- HR sends the header `X-Admin-Key` with the value of the environment variable `ADMIN_KEY`. Endpoints marked (HR) answer 403 without the right key.
- Every employee has an API key, sent as `X-Api-Key`. Endpoints marked (employee) answer 401 without a valid one.

## Employees

An employee is `{id, name, email, manager_id, days}`. `days` are the vacation days per year.

- `POST /employees` (HR) `{name, email, manager_id, days}` → 201 with the employee and also `api_key`. Name: 1-80 characters. E-mail: 3-100 characters with an `@`; already used: 409. `manager_id`: id of another employee, optional, `null` (default) means no manager; unknown: 400. Days: integer, 0-60.
- `GET /employees` (HR) → 200 with a list, sorted by name. `?q=` keeps names that contain the text, ignoring case.
- `PATCH /employees/{id}` (HR) with `manager_id`, `days` or both, same limits → 200 with the employee. Nobody may be their own manager, neither directly nor through other managers: 409.
- `POST /employees/{id}/key` (HR) → 200 `{api_key}`, a new key; the old one is no longer valid. No other answer contains a key.
- `PUT /holidays/{date}` (HR, no body) → 200 `{date}`, sets a public holiday.

## Requests

A request is `{id, employee, type, from, to, days, comment, status, decided_by}`. `employee` is the name. `days` counts the days from `from` to `to` (both included) without Saturdays, Sundays and the holidays known when the request is made.

- `POST /requests` (employee) `{type, from, to, comment}` → 201 with the request. Type: `vacation`, `unpaid` or `sick`. Comment: optional, up to 500 characters, default empty. `from` must not be after `to`, both are in the same year, and `days` must be at least 1, otherwise 400.
- The status is first `pending`, for `sick` immediately `approved`; `decided_by` is `null`. 409 if it overlaps with another pending or approved request of this employee. 409 for `vacation` if the pending and approved vacation days in this year would be more than the `days` of the employee.
- `GET /requests` (employee) → 200 with the own requests, `GET /team/requests` (employee) with those of all employees whose manager is the caller. Both are sorted by `from` and can be filtered with `?status=` and `?type=`.
- Why somebody is sick is private: the manager always sees `null` as comment of a `sick` request.
- `POST /requests/{id}/decision` `{approve}` (true or false) → 200 with the request, `approved` or `rejected`. Only for the manager of this employee (`decided_by` is then the manager's name) and HR (`HR`). Other employees: 403; no valid key at all: 401. Not pending: 409.
- `POST /requests/{id}/cancel` (employee) → 200 with the request, `cancelled`. Only for the employee who made it, otherwise 403. Neither pending nor approved: 409.

## Overview

- `GET /me?year=2031` (employee) → 200 with the own employee data and `taken` (approved vacation days of this year), `pending` (pending ones) and `remaining` (`days` minus both).
- `GET /report.csv?year=2031` (HR) → 200, a CSV file (`text/csv`, commas) with the header `name,email,days,taken,pending,remaining` and one line per employee, sorted by name. Accounting opens it in Excel. `year` is required for both.
