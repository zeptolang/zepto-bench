# Weather stations

Our weather stations send their measurements to this service. It keeps them, calculates summaries, and finds the times when a value was too high.

## General

- The program is started with two arguments, `PORT` and `DATADIR`. It listens on `127.0.0.1:PORT`. `GET /health` answers 200 as soon as the service is ready.
- Everything is stored in `DATADIR` (we suggest SQLite) and survives a restart.
- Requests and answers are JSON. Ids are integers. Errors are answered with a fitting status and `{"error": "some text"}`. Invalid JSON, missing required fields, `null`, wrong types and values outside the limits, also in the query, give 400. Unknown fields are ignored. Request bodies over 1 MB give 413.
- Many stations send at the same time.

## Keys

There are no users. Every request except `GET /health` has the header `X-Key`. The operator's key is the value of the environment variable `ADMIN_KEY`; it is good for everything. Every station has its own key, which is only good for the endpoints marked (station) of this station. No key or an unknown key: 401. A station key for anything else: 403. The operator gets 404 for unknown stations.

## Stations

- `POST /stations` `{name, unit}` → 201 `{id, name, unit, key}`. Name: 1-60 characters; existing name: 409. Unit: 1-10 characters.
- `GET /stations` → 200 with a list of `{id, name, unit, last_time, last_value}`: the latest measurement, or `null` for both if there is none. `?sort=` is `name` (default) or `-name`. `?q=` keeps stations whose name contains the text, ignoring case.
- `POST /stations/{id}/key` → 200 `{key}` with a new key. The old one is no longer valid.
- `DELETE /stations/{id}` → 204, with all its data.

## Measurements

`time`, `from` and `to` are Unix times in seconds, integers from 0 to 4102444800. `value` is a number from -1000000 to 1000000.

- `POST /stations/{id}/measurements` (station) `{measurements: [{time, value}, ...]}` with 1-1000 measurements, in any order → 200 `{received}` with their number. If one is wrong, nothing is stored. Stations sometimes repeat requests: there is only one measurement for every time, a new one replaces the old one. Within a request the last one counts.
- `GET /stations/{id}/measurements` (station) → 200 with a list of `{time, value}`, oldest first. Optional: `from` (inclusive), `to` (exclusive), `limit` (1-1000, default 100).
- `GET /stations/{id}/summary?from=&to=&step=` (station) → 200 with a list of `{start, count, min, max, mean, median}`. The time from `from` (inclusive) to `to` (exclusive) is divided into pieces of `step` seconds, the first one starting at `from`; the last one may be shorter. `start` is the beginning of the piece. Pieces without measurements are left out. `mean` and `median` are rounded to 3 decimals; the median of an even number of values is the mean of the two in the middle. All three parameters are required; `from` must be before `to`, `step` is 60 to 86400. More than 1000 pieces: 400.

## Alarms

- `PUT /stations/{id}/limits` `{high, low}` → 200 `{high, low}`. Both are numbers with the same limits as `value`; `low` must not be greater than `high`.
- `GET /stations/{id}/alarms` (station) → 200 with a list of `{start, end, peak}`, oldest first; `[]` if the station has no limits. They always follow from all stored measurements in order of time and the current limits. An alarm starts at the time of a measurement above `high` and ends at the time of the next measurement below `low`; everything between belongs to the same alarm. `end` is `null` if there is no such measurement yet. `peak` is the highest value of the alarm.
