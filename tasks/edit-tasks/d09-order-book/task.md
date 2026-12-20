---
title: Order book, change request
tags: edit
time_limit: 5
---
# Change request: iceberg orders

A limit order can now have `show N` in the place of the flag, for example `buy ID QTY PRICE show N` (N from 1 to 10^9). Such an *iceberg* order never shows more than N of its quantity in the book; the rest is *hidden*.

- As an incoming order it is executed like a limit order without a flag, with its whole quantity. If it is put in the book, its *visible* quantity is N, or the remaining quantity if that is smaller.
- In the book, an incoming order trades at most the visible quantity of an iceberg order at once. A trade lowers the visible and the remaining quantity. If the visible quantity becomes 0 but some quantity remains, the visible quantity is set again in the same way, and the order becomes the newest one in the book. The incoming order goes on, and can meet the same order again.
- `book` adds up only the visible quantities. COUNT does not change.
- `fok` counts the whole remaining quantities, also the hidden parts. `open`, `cancel`, `reduce` and `order` print the whole remaining quantity, too.
- `reduce` takes QTY from the hidden part first, and only what is left from the visible quantity. The order keeps its place.
- `reprice` keeps N; back in the book, the order gets its visible quantity like a new one.

Everything not mentioned here stays as it is.

### Example input
```text
sell a 10 50 show 4
sell b 3 50
book 1
buy c 9 50
book 1
reduce a 1
book 1
order a
buy d 4 50 fok
buy e 1 50 fok
```

### Example output
```text
open a 10
open b 3
S 50 7 2
B -
trade c a 4 50
trade c b 3 50
trade c a 2 50
S 50 2 1
B -
reduced a 3
S 50 2 1
B -
order a open filled 6 remaining 3
killed d
trade e a 1 50
```
