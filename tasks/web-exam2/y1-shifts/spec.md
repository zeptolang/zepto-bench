# Shift plan

Our café plans its shifts here. Managers create shifts, employees take them or pass them on.

## General

- Started with two arguments, `PORT` and `DATADIR`, the program listens on `127.0.0.1:PORT`. `GET /health` answers 200 when it is ready. Everything is stored in `DATADIR` and survives a restart.
- Requests and answers are JSON, ids are integers. Errors have a fitting status and `{"error": "some text"}`. Invalid JSON, missing required fields, `null`, wrong types and values outside the limits, also in the query, give 400. Unknown fields are ignored. Unknown ids give 404.
- Times look like `2031-05-20T09:30`, days like `2031-05-20`. Every day has 24 hours, without time zones.

## People

- `POST /login` `{username, password}` → 200 `{token, role}`; wrong data: 401. `POST /logout` → 204; the token is no longer valid.
- All other endpoints need `Authorization: Bearer <token>`, otherwise 401. Endpoints marked with a role, `manager` or `employee`, give 403 to the other one.
- The first start creates the manager `admin` with the password in the environment variable `ADMIN_PASSWORD`.
- `POST /people` (manager) `{username, password, role, skills}` → 201 `{id, username, role, skills, active}`. Username: 3-30 letters or digits; taken: 409. Password: 8-100 characters. `skills`: optional list with any of `bar`, `kitchen`, `till`, default `[]`; answers contain every skill once, in alphabetical order. `active` is true at first.
- `GET /people` (manager) → 200, list sorted by username.
- `PATCH /people/{id}` (manager) `{active}` → 200 with the person. Inactive people cannot log in (401), their tokens stop working, and they are removed from all shifts. Deactivating the last active manager: 409.

## Shifts

- `POST /shifts` (manager) `{start, end, skill, places}` → 201 with the shift `{id, start, end, skill, places, published, people}`. Start and end are at full quarters of an hour; a shift lasts 1 to 12 hours and may pass midnight. `places`: 1-20. `people`: sorted usernames of the employees in it.
- New shifts are not published; for employees they do not exist (404). `POST /shifts/{id}/publish` (manager) → 200 with the shift. `DELETE /shifts/{id}` (manager) → 204.
- `GET /shifts/{id}` → 200. `GET /shifts` → 200, list sorted by start, then id; `?sort=-start` reverses it. Filters can be combined: `from` and `to` (first and last day on which the shift starts), `skill`, `free=true` (has free places), `mine=true` (the caller works in it).
- `POST /shifts/{id}/take` (employee) → 200 with the shift. 403 without the skill. 409 if no place is free, the employee is already in it, two of their shifts would have less than 8 hours in between, or they would work more than 40 hours in a week. Weeks are Monday to Sunday; a shift belongs completely to the week in which it starts.
- `GET /hours?week=2031-05-20` (manager) → 200 `[{username, shifts, hours}]` for the week with this day: number of shifts and hours (like `7.5`) of every active employee, even 0, sorted by username. `week` is required.

## Passing a shift on

- `POST /shifts/{id}/offer` (employee) `{to}` → 201 with the offer `{id, shift_id, from, to, status}`. `to`: username of another active employee; missing or `null` means everybody, other values give 400. Status: `open`, later `accepted`. 409 if the caller is not in this shift or already has an open offer for it.
- `GET /offers` (employee) → 200, list of open offers: the caller's own, those to the caller and those to everybody, sorted by id. Other offers do not exist for the caller (404).
- `POST /offers/{id}/accept` (employee) → 200 with the offer. The caller gets the place of its maker, under the same rules as for taking a shift. Own offers and offers that are not open: 409.
- `DELETE /offers/{id}` (employee) → 204, removes an open offer; only for its maker, otherwise 403.
