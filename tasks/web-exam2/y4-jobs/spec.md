# Job queue

Our programs hand over slow work to this service: producers put jobs into queues, workers fetch them and report the results.

## General

- Started with two arguments, `PORT` and `DATADIR`, the program listens on `127.0.0.1:PORT`. `GET /health` answers 200 when it is ready. Everything is stored in `DATADIR` and survives a restart, also running jobs.
- Requests and answers are JSON, ids are integers. Errors have a fitting status and `{"error": "text"}`. Invalid JSON, missing required fields, `null`, wrong types and values outside the limits, also in the query, give 400. Unknown fields are ignored. Unknown ids give 404. Bodies over 100,000 bytes give 413.
- Many producers and workers use the service at the same time.

## Keys

- Every request, except `/health`, has the header `Authorization: Bearer <key>`; without a valid key: 401. The administrator uses the value of the environment variable `ADMIN_KEY`. Endpoints are marked with the roles that may use them, others get 403.
- `POST /keys` (admin) `{name, role, queues}` → 201 `{id, name, role, queues, key}`. Name: 1-50 characters. Role: `producer` or `worker`. `queues`: list of 1-20 names of queues, each with 1-40 lower-case letters, digits or hyphens.
- `GET /keys` (admin) → 200 with a list sorted by id, without the field `key`. `DELETE /keys/{id}` (admin) → 204; the key stops working.
- Producers and workers can only use the queues of their key. Another queue in a body or in the query gives 403, and jobs in other queues do not exist for them (404).

## Jobs

- `POST /jobs` (producer) `{queue, payload, priority, delay, max_attempts, unique}` → 201 with the job `{id, queue, payload, priority, max_attempts, unique, state, attempts, result, error}`. Payload: a JSON object. Optional integers: `priority` 0-9, default 5; `delay` 0-3600 seconds, default 0; `max_attempts` 1-10, default 3.
- `unique`: optional text, 1-100 characters; without it, the job shows `null`. If the queue already has a waiting or running job with the same `unique`, no job is added and the answer is 200 with the existing one.
- New jobs have the state `waiting`, 0 `attempts`, and `result` and `error` are `null`.
- `GET /jobs/{id}` (producer, worker) → 200. `GET /jobs` (producer, worker) → 200 with the jobs in all queues of the key. Filters: `queue`, `state`. `?sort=` is `id` (default), `-id` or `-priority` (highest first, equal ones by id). `limit`: 1-100, default 50.
- `POST /jobs/{id}/cancel` (producer) → 200, state `cancelled`; only waiting jobs, otherwise 409.
- `GET /stats` (producer, worker) → 200 `[{queue, waiting, running, done, failed, cancelled}]`, the number of jobs in each state for every queue of the key, sorted by queue.

## Work

- `POST /claim` (worker) `{queue, seconds}` → 200 with the next job and the additional field `lease`, a text that only this answer contains. The job is now `running` and `attempts` is one higher. The next job is the waiting one with the highest priority, then the lowest id; jobs whose delay is not over are left out. No job: 204. `seconds`: optional integer, 1-3600, default 60.
- After these seconds the attempt has failed with the error `timeout`.
- `POST /jobs/{id}/extend` (worker) `{lease, seconds}` → 200 with the job; the worker has `seconds` (as above) from now.
- `POST /jobs/{id}/done` (worker) `{lease, result}` → 200 with the job, state `done`. `result`: optional, any JSON value, also `null`.
- `POST /jobs/{id}/fail` (worker) `{lease, error, retry_in}` → 200 with the job. `error`: 1-500 characters. `retry_in`: optional integer, 0-3600 seconds, default 0.
- After a failed attempt the job shows the `error`. If it had `max_attempts` attempts, its state is `failed`. Otherwise it is `waiting` again, after a `timeout` at once, else with a delay of `retry_in`.
- If `lease` does not belong to the present attempt of a running job, these three give 409.
