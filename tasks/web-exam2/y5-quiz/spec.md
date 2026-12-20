# Quiz platform

Our guests write their own quizzes, publish them, and play the quizzes of others.

## General

- The program is started with two arguments, `PORT` and `DATADIR`. It listens on `127.0.0.1:PORT`. `GET /health` answers 200 as soon as the service is ready.
- Everything is stored in `DATADIR` and survives a restart.
- Requests and answers are JSON unless stated otherwise. Ids are integers. Errors are answered with a fitting status and `{"error": "some text"}`. Invalid JSON, missing required fields, `null`, wrong types and values outside the limits, also in the query, give 400. Unknown fields are ignored. Unknown ids give 404.
- Many people play at the same time.

## Accounts

- `POST /register` `{username, password}` → 201 `{id, username}`. Username: 3-30 letters, digits, `_` or `-`. Password: 8-100 characters. Username taken: 409.
- `POST /login` `{username, password}` → 200 `{token}`; wrong data: 401. `POST /logout` → 204; the token is no longer valid.
- Everything else except the HTML page needs `Authorization: Bearer <token>`, otherwise 401.

## Quizzes

A quiz is `{id, title, category, status, author, questions, plays}`: `author` is a username, `questions` the number of questions, `plays` that of finished games. The status is `draft`, later `published`.

- `POST /quizzes` `{title, category}` → 201 with the quiz. Title: 1-80 characters. Category: `history`, `science`, `sport`, `music` or `other`.
- `GET /quizzes` → 200 with a list of all published quizzes. `?category=` filters, `?q=` keeps titles that contain the text, ignoring case. `?sort=` is `title` (default) or `plays` (most first, equal ones by title).
- `GET /quizzes/mine` → 200 with the own quizzes, also drafts, oldest first.

The following is only for the author, others get 403. For others a draft does not exist at all: 404, here and everywhere else.

- `POST /quizzes/{id}/questions` `{text, options, correct, points}` → 201 with the question `{id, text, options, correct, points}`. Text: 1-300 characters. Options: list of 2-6 different texts of 1-100 characters. `correct`: position of the right option, starting with 0. Points: optional integer, 1-10, default 1.
- `GET /quizzes/{id}/questions` → 200 with the questions, oldest first. `DELETE /quizzes/{id}/questions/{question_id}` → 204.
- `POST /quizzes/{id}/publish` → 200 with the quiz. 409 if it has no questions or is already published. Then adding and deleting questions gives 409.
- `DELETE /quizzes/{id}` → 204, with its questions and games.

## Games

A game is `{id, quiz_id, status, score, question}`. The status is `playing` or `finished`. `question` is the question to answer now, `{id, text, options, points}`, or `null` when the game is finished. The right options stay secret.

- `POST /quizzes/{id}/games` (no body) → 201 with the new game. Everybody can play a quiz only once, authors cannot play their own: 409.
- `POST /games/{id}/answers` `{question_id, answer}` → 200 `{correct, game}`. `answer` is the position of the chosen option; if it does not exist: 400. `correct` is true or false. Questions are asked oldest first. 409 if `question_id` is not the question to answer now, or the game is finished.
- A right answer gives the points of the question. The third and every further right answer in a row gives one extra point.
- `GET /games/{id}` → 200 with the game, `GET /games` with the own games, newest first. Games of others: 403.

## Ranking

- `GET /quizzes/{id}/ranking` → 200 with the finished games `{rank, player, score}`, best first, equal scores in the order of finishing. Equal scores share a rank, and the next one is skipped: 1, 1, 3.
- `GET /quizzes/{id}/page` → HTML page, without login: title, category and author of a published quiz, and player and score of the first ten in the ranking.
