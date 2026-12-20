# Small shop

We need the backend of a small online shop. Customers order products. The shop manager maintains products and coupons.

## General

- The program is started with two arguments, `PORT` and `DATADIR`. It listens on `127.0.0.1:PORT`. `GET /health` answers 200 as soon as the service is ready.
- Everything is stored in `DATADIR` (we suggest SQLite) and survives a restart. Customers may have to log in again after a restart.
- Requests and answers are JSON unless stated otherwise. Errors are answered with a fitting status and `{"error": "some text"}`. Invalid JSON, missing fields, wrong types and values outside the limits give 400.
- Many customers use the shop at the same time.
- Money is an integer in cents. Ids are integers.

## Customers

- `POST /register` `{username, password}` → 201 `{id, username}`. Username: 3-30 letters, digits, `_` or `-`. Password: 8-100 characters. Username taken: 409.
- `POST /login` `{username, password}` → 200 `{token}`; wrong data: 401.
- Customers send `Authorization: Bearer <token>`. Without a valid token, the endpoints marked (customer) answer 401.

## Products

The manager sends the header `X-Admin-Key` with the value of the environment variable `ADMIN_KEY`. Endpoints marked (admin) answer 403 without the right key.

- `POST /products` (admin) `{name, description, price, stock}` → 201 with the product `{id, name, description, price, stock}`. Name: 1-100 characters. Description: optional, up to 2000, default `""`. Price: 1 to 10000000. Stock: 0 to 1000000.
- `PATCH /products/{id}` (admin) with any of these fields → 200 with the product.
- `GET /products/{id}` → 200 with the product. Unknown ids: 404.
- `GET /products` → 200 with a list of products in the order they were created. `?q=` keeps products whose name contains the text, ignoring case. `?sort=` is `name`, `price` or `-price` (most expensive first); other values: 400.
- `GET /shop?q=` → HTML page with a search field that still contains the search text, and the matching products with name, description and price (like `12.50`).

## Coupons

- `POST /coupons` (admin) `{code, percent, single_use}` → 201 with these fields. Code: 3-30 letters, digits or `-`; existing code: 409. Percent: integer 1 to 100. `single_use`: optional boolean, default false. A single-use coupon is good for one order in total; other coupons can be used any number of times.

## Orders

- `POST /orders` (customer) `{items: [{product_id, quantity}], coupon, note}` → 201 with the order. 1-50 items, quantity 1 to 1000 each. `coupon` and `note` (up to 500 characters) are optional. Unknown product or coupon: 400. If the stock is too small for the order, or the single-use coupon was already used: 409, and nothing is changed. A product may appear in several items.
- An order is `{id, items: [{product_id, name, quantity, price}], subtotal, discount, total, coupon, note, status, created_at}`. Prices are those of the products at the time of the order and do not change later. The discount is the percentage of the subtotal, rounded down. `coupon` is null and `note` is `""` if not given. `status` is `"placed"`. An order reduces the stock.
- `GET /orders` (customer) → 200 with the customer's own orders, newest first.
- `GET /orders/{id}` (customer) → 200 with the order; 404 if it does not exist or belongs to somebody else.
- `POST /orders/{id}/cancel` (customer) → 200 with the order, now with status `"cancelled"`. The goods go back into stock. An order can be cancelled once, then 409. A used coupon stays used. Orders of others: 404.
- `GET /admin/orders` (admin) → HTML page for the warehouse with all orders: id, username, product names, quantities, total, coupon, note, status.
