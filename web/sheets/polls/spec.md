# Polls

A service in which users vote in polls. Started with two arguments, PORT and DATADIR; listens on 127.0.0.1:PORT; all data is kept in DATADIR and survives a restart. Bodies are JSON. Every error is `{"error": "..."}`. Invalid JSON, missing fields, wrong types and values outside the limits give 400, a body over 1 MB gives 413.

- `GET /health`: 200.
- `POST /register` `{username, password}`: 201 `{id}`. Username: 3 to 20 of `a-z 0-9`, password: 8 to 100 characters. 409 if the name is taken.
- `POST /login` `{username, password}`: 200 `{token}`, 401 if wrong. Other endpoints marked (user) need `Authorization: Bearer TOKEN`, otherwise 401.
- `POST /polls` (user) `{question, options}`: 201 with the poll `{id, question, options, open, votes}`. Question: 1 to 200 characters; 2 to 10 options of 1 to 80 characters each. `votes` is a list with one number per option.
- `GET /polls?q=&sort=new|question&limit=1..100` (default `new`, 20): 200 with a list of polls whose question contains `q`, ignoring case.
- `POST /polls/{id}/votes` (user) `{option}`: 204. 404 for an unknown poll, 409 if the user has voted before, 400 if there is no such option.
- `DELETE /polls/{id}` (user): 204, with its votes. 403 if it belongs to somebody else, 404 if unknown.
- `GET /polls/{id}/page`: an HTML page with the question and the options with their votes.
