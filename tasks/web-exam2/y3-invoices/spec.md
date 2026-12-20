# Invoices

Small companies write their invoices with this service, and their customers see each invoice as a web page.

## General

- Started with two arguments, `PORT` and `DATADIR`, the program listens on `127.0.0.1:PORT`. `GET /health` answers 200 when it is ready. Everything is stored in `DATADIR` and survives a restart.
- Requests and answers are JSON unless stated otherwise, ids are integers. Errors have a fitting status and `{"error": "text"}`. Invalid JSON, missing required fields, `null`, wrong types and values outside the limits, also in the query, give 400. Unknown fields are ignored. Unknown ids in the address give 404.
- Amounts of money are integers in cents. Days look like `2031-05-20`.
- `POST /companies` `{name}` → 201 `{id, name, api_key}`, without a key. Name: 1-100 characters, not unique.
- All other endpoints, except the web page, need the header `X-Api-Key` with a company's key, otherwise: 401. A company works only with its own data; ids of other companies are unknown ids.

## Customers

- `POST /customers` `{name, email}` → 201 `{id, name, email, open}`. Name: 1-100 characters. E-mail: 3-100 characters with an `@`. `open` is what is still to be paid for all `sent` invoices of this customer.
- `GET /customers/{id}` → 200. `GET /customers` → 200 with a list, sorted by name; `?q=` keeps customers whose name or e-mail contains the text, ignoring case.

## Invoices

- `POST /invoices` `{customer_id, lines}` → 201 with the invoice `{id, customer_id, status, lines, net, tax, total, paid, number, date, due, page}`. At first the status is `draft`, `paid` is 0, and `number`, `date`, `due` and `page` are `null`. An unknown customer gives 400.
- `lines`: 1-50 objects `{text, quantity, price, tax_rate}`. Text: 1-200 characters. Quantity: integer, 1-10,000. Price of one piece: 1-10,000,000 cents. Tax rate: integer, 0-30 percent.
- `net` is the sum of quantity × price. `tax`: lines with the same rate are added up, then the tax of each rate is rounded to full cents (half a cent up). `total` is net plus tax.
- `PUT /invoices/{id}` with the same fields replaces a draft → 200. `DELETE /invoices/{id}` deletes a draft → 204. Other invoices: 409.
- `POST /invoices/{id}/send` `{date, days}` → 200 with the invoice, status `sent`. Only drafts, otherwise 409. `date`: from 2000 to 2099. `days`: optional integer, 0-90, default 14; `due` is so many days after `date`. The number looks like `2031-0001`: the year of `date` and a counter for each company and year, in the order of sending, without gaps.
- `POST /invoices/{id}/payments` `{amount}` → 201 with the invoice. Amount: integer, at least 1. It is added to `paid`; when nothing is open, the status becomes `paid`. 409 if the status is not `sent` or the amount is more than what is open.
- `POST /invoices/{id}/cancel` → 200, status `cancelled`. Only sent invoices without payments, otherwise 409.
- `GET /invoices/{id}` → 200. `GET /invoices` → 200 with a list. `?sort=` is `id` (default), `-id` or `-total` (equal ones by id). Filters can be combined: `status`, `customer_id`, `overdue_on=2031-06-30` (status `sent` and due before this day).

## Evaluation

- `GET /report?year=2031` → 200 `{invoices, net, tax, total, paid, customers}` for the `sent` and `paid` invoices with a date in this year: their number, sums, and a list of `{customer_id, name, total}`, highest total first, then by name. `year` is required, 2000-2099.
- `GET /export?year=2031` → CSV file for Excel (`text/csv`, UTF-8, commas) with the header `number,date,customer,net,tax,total,paid,status` and a line for each invoice of the year, also cancelled ones, sorted by number. `customer` is the name; amounts look like `1234.50`.

## Web page

- `page` is an address like `/view/...` on this server, sent to the customer. It shows, without a key, an HTML page with the names of company and customer, number, date, due day, text and quantity of every line, and the total like `1234.50`.
