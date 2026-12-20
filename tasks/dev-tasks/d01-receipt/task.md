---
title: Receipt printer
tags: easy, strings, formatting, integers
time_limit: 5
---
Print a shop receipt with aligned columns.

## Input

The input is ASCII. The first line contains the integer `n` (0 ≤ n ≤ 1000). Then `n` lines follow, one per item:

```
qty price name
```

`qty` is an integer from -999 to 999 (a negative quantity is a return; 0 is allowed), `price` is the unit price in cents, an integer from 0 to 99999999, and `name` is the rest of the line: 1 to 60 printable characters, starting and ending with a non-space character, possibly with spaces (also several in a row) inside. Exactly one space separates `qty` from `price` and `price` from `name`.

The last line contains two integers `D A`: the discount in percent (0 ≤ D ≤ 100) and the adjustment in cents (-10^12 ≤ A ≤ 10^12).

## Money format

An amount in cents is printed as units with exactly two decimals, with a comma between every group of three digits of the integer part, and with a leading `-` if it is negative: `0.05`, `12.30`, `-1,234.00`, `1,000,000.99`. Zero is `0.00`, never `-0.00`.

## Output

Every line is exactly 50 characters wide.

1. For every item, in input order, one line made of four columns with nothing between them:
   - the name, left-aligned in 18 columns. A name longer than 18 characters is replaced by its first 17 characters followed by `~`;
   - the quantity, right-aligned in 5 columns;
   - the unit price in the money format, right-aligned in 11 columns;
   - the line total (quantity times unit price) in the money format, right-aligned in 16 columns.
2. A line of 50 `-` characters (also when there are no items).
3. Summary lines. Each has a label at the left edge and an amount in the money format at the right edge, with spaces between them:
   - `Subtotal`: the sum of the line totals.
   - `Discount D%` (for example `Discount 15%`): minus the discount. The discount is `D` percent of the subtotal, rounded to a whole cent; exactly half a cent is rounded away from zero. This line is left out if `D` is 0. If the subtotal is negative, the discount is negative too, so the amount printed here is positive (and has no `+`).
   - `Adjustment`: the amount `A`, always with an explicit sign: `+` if it is zero or positive, `-` if it is negative.
   - `TOTAL`: subtotal minus discount plus adjustment.

### Example input
```text
3
2 1999 Coffee beans, dark roast
-1 450 Mug
12 100005 Espresso cup
15 -250
```

### Example output
```text
Coffee beans, dar~    2      19.99           39.98
Mug                  -1       4.50           -4.50
Espresso cup         12   1,000.05       12,000.60
--------------------------------------------------
Subtotal                                 12,036.08
Discount 15%                             -1,805.41
Adjustment                                   -2.50
TOTAL                                    10,228.17
```
