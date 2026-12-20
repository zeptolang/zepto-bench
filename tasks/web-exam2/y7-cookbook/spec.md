# Cookbook and pantry

For our shared kitchen: recipes, a meal plan, what is in the pantry, and a shopping list. It runs in our home network without accounts.

## General

- The program is started with two arguments, `PORT` and `DATADIR`. It listens on `127.0.0.1:PORT`. `GET /health` answers 200 as soon as the service is ready.
- Everything is stored in `DATADIR` and survives a restart.
- Requests and answers are JSON unless stated otherwise. Ids are integers. Errors are answered with a fitting status and `{"error": "some text"}`. Invalid JSON, missing required fields, `null`, wrong types and values outside the limits, also in the query, give 400 unless stated otherwise. Unknown fields are ignored. Unknown ids give 404.
- Several people use the service at the same time. A body may have up to 1 MB.

## Recipes

A recipe is `{id, title, servings, minutes, ingredients, steps, source, cooked}`.

- `POST /recipes` with all fields except `id` and `cooked` → 201 with the recipe. `PUT /recipes/{id}` replaces these fields → 200 with the recipe; `cooked` stays.
  - Title: 1-100 characters. Servings: integer, 1-50. Minutes: integer, 1-1440.
  - Ingredients: list of 1-50 objects `{name, unit, amount}`. Name: 1-60 characters, stored in lower case. Unit: `g`, `ml` or `piece`. Amount: integer, 1-100000. The same name and unit twice: 400.
  - Steps: list of 1-50 texts of 1-1000 characters.
  - Source: optional web address starting with `http://` or `https://`, up to 500 characters, or `null` (default).
- `GET /recipes` → 200 with a list of recipes. `?q=` keeps titles that contain the text, `?ingredient=` recipes with an ingredient of exactly this name (both ignoring case). `?sort=` is `title` (default), `minutes` (shortest first) or `cooked` (most first); equal ones by title.
- `GET /recipes/{id}` → 200 with the recipe. With `?servings=` (1-50) it is converted: every amount is multiplied by the wanted servings, divided by the servings of the recipe, and rounded up to an integer; `servings` is the wanted number.
- `DELETE /recipes/{id}` → 204, with its planned meals.

## Pantry

- `POST /pantry` `{name, unit, amount}`, same rules as for an ingredient, adds something → 200 `{name, unit, amount}` with the amount that is there now. More than 1000000 of one thing: 409.
- `GET /pantry` → 200 with the list, sorted by name, then unit, without used up things.
- `POST /recipes/{id}/cook` `{servings}` (1-50) → 200 with the converted recipe. It takes the converted amounts out of the pantry and adds 1 to `cooked`, which starts at 0. If something is lacking, nothing changes: 409 `{error, missing}`, where `missing` lists `{name, unit, amount}` with the lacking amounts in the order of the recipe.

## Plan

- `PUT /plan/{date}/{meal}` `{recipe_id, servings}` → 200 `{date, meal, recipe_id, title, servings}`. The date is like `2031-05-20`, the meal `lunch` or `dinner`, servings 1-50, otherwise 400. It replaces what was planned for this meal.
- `GET /plan?from=2031-05-20&to=2031-05-26` → 200 with the meals of these days, including both, by date, lunch before dinner. Both are required, at most 31 days, `from` not after `to`.
- `GET /shopping?from=...&to=...`, same rules → 200 with a list `{name, unit, amount}`, sorted like the pantry: the converted amounts of all meals planned for these days added up, minus what is in the pantry. Only things we have to buy are listed.

## HTML pages

- `GET /` → all recipes, each title linked to its page, and a search form with the field `q`. `/?q=` shows only matching recipes, and the field contains the text.
- `GET /recipes/{id}/page` → title, servings, ingredients with amount and unit, steps, and a link to the source if there is one.
