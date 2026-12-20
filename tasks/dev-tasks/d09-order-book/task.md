---
title: Order book
tags: hard, priority-queue, simulation, hashing, sorting, integers
time_limit: 5
---
Simulate the matching engine of an exchange where one product is traded.

## Orders

Every order has an id (1 to 12 characters from `A-Z a-z 0-9`, case-sensitive), a side (buy or sell) and a quantity. A *limit* order also has a price: a buy order trades only at this price or lower, a sell order only at this price or higher. A *market* order trades at any price.

The *book* contains the open limit orders with their remaining quantities. An order keeps its place in time from the moment it was put in the book.

## Executing an order

An *incoming* order trades with the orders in the book on the opposite side, as long as it has quantity left and there is an order there whose price is acceptable to it. It always trades with the order with the best price: the lowest price if the incoming order is a buy, the highest if it is a sell; among orders with equal prices, with the one that was put in the book first. The traded quantity is the smaller of the two remaining quantities, and the trade price is the price of the order **in the book**. Every trade prints

`trade BUYID SELLID QTY PRICE`

An order in the book whose remaining quantity becomes 0 leaves the book and is *filled*. If some of its quantity is left, it stays and keeps its place.

## Commands

Quantities are integers from 1 to 10^9, prices and triggers are integers from 1 to 10^12. The input has at most 20 000 commands, one per line, with tokens separated by single spaces. All commands are well-formed.

`buy ID QTY PRICE [FLAG]` and `sell ID QTY PRICE [FLAG]` enter a limit order; `FLAG` is `ioc`, `fok` or `post`. `buy ID QTY market` and `sell ID QTY market` enter a market order (never with a flag).

- If any order with this id was accepted before (in any state, including stop orders), print `reject ID duplicate`.
- With `post`: if the order could trade immediately, that is if the book has an order on the opposite side with an acceptable price, print `reject ID would trade`.
- A rejected order is not accepted: it changes nothing and its id stays unused. All other orders are accepted.
- With `fok`: if the total quantity in the book that is available at acceptable prices is less than QTY, print `killed ID`; the order trades nothing and is *cancelled*.
- Otherwise the order is executed as described above. If it has quantity left afterwards: a limit order without a flag or with `post` is put in the book and `open ID REMAINING` is printed; a market order or an `ioc` order is *cancelled* and `expired ID REMAINING` is printed. If nothing is left, the order is filled and nothing more is printed.

`stopbuy ID QTY TRIGGER` and `stopsell ID QTY TRIGGER` enter a stop order. A duplicate id is rejected as above. Otherwise print `pending ID`. The order waits outside the book until it is triggered (see below).

`cancel ID`: if the order is open (in the book) or pending, remove it and print `cancelled ID REMAINING`, where REMAINING is the quantity it still had. Otherwise (also if there never was such an order) print `reject ID not active`.

`reduce ID QTY`: if the order is neither open nor pending, print `reject ID not active`. If QTY is at least the remaining quantity, do exactly the same as `cancel ID`. Otherwise lower the remaining quantity by QTY and print `reduced ID REMAINING` with the new remaining quantity; the order keeps its place.

`reprice ID PRICE`: if the order is neither open nor pending, print `reject ID not active`; if it is pending, print `reject ID is a stop`. Otherwise take the order out of the book, and execute it as an incoming limit order without a flag, with its remaining quantity and the new price (so it can trade, and whatever is left is put in the book as the newest order, with `open ID REMAINING` printed). This happens even if the price is the same as before.

`order ID`: print `order ID STATE filled F remaining R`. STATE is `open`, `pending`, `filled` or `cancelled`; F is the total quantity this order has traded; R is the remaining quantity if the order is open or pending, otherwise 0. If no order with this id was accepted, print `reject ID unknown`.

`book N` (1 ≤ N ≤ 100): print the price levels of the book. All orders of one side with the same price form one level, printed as `SIDE PRICE QTY COUNT` with the total remaining quantity and the number of orders. First print the N lowest sell levels (or all, if there are fewer), with the **highest** of them first, with `S` as SIDE; then the N highest buy levels, highest first, with `B` as SIDE. If a side has no orders, print `S -` or `B -` for it.

`stats`: print `trades T volume V notional X last L vwap P`. T is the number of trades so far, V the sum of their quantities, X the sum of quantity times price over all trades, L the price of the latest trade, and P is X / V rounded to exactly four decimals (exactly half a unit of the last decimal is rounded up). If there were no trades, L and P are `-`. X is always less than 2^63, but 10000 times X may be more than that.

## Stop orders

A pending `stopbuy` is *triggerable* while the price of the latest trade is greater than or equal to its trigger, a pending `stopsell` while it is less than or equal to its trigger. Before the first trade no stop is triggerable.

After every command, and after everything printed by it, do the following: as long as there are triggerable stops, take the one that was entered first, print `triggered ID`, and execute it as a market order with its remaining quantity (so it may print trades and `expired`). Its trades may change the latest price, and so which stops are triggerable next. This applies also to a stop that is triggerable at the moment when it is entered.

### Example input
```text
sell a1 10 105
sell a2 5 103
sell a3 5 103
buy b1 7 104
stopbuy s1 8 105
book 5
buy b2 9 105 post
buy b3 30 105 fok
buy b4 5 106 ioc
order a1
order s1
sell a1 1 1
buy b5 4 99
reprice b5 110
stats
book 1
```

### Example output
```text
open a1 10
open a2 5
open a3 5
trade b1 a2 5 103
trade b1 a3 2 103
pending s1
S 105 10 1
S 103 3 1
B -
reject b2 would trade
killed b3
trade b4 a3 3 103
trade b4 a1 2 105
triggered s1
trade s1 a1 8 105
order a1 filled filled 10 remaining 0
order s1 filled filled 8 remaining 0
reject a1 duplicate
open b5 4
open b5 4
trades 5 volume 20 notional 2080 last 105 vwap 104.0000
S -
B 110 4 1
```
