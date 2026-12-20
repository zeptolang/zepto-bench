---
title: Spreadsheet
tags: hard, parsing, graphs, recursion, errors, strings
time_limit: 5
---
Write the core of a spreadsheet: cells with formulas that follow their references when rows are inserted or deleted and when cells are copied.

The sheet has the columns A to Z and the rows 1 to 999. A cell is named by its column letter and its row number without leading zeros, such as `B12`. Every cell is *empty* at the start. A cell that is not empty contains a number, a text or a formula.

All numbers are integers. In the tests no number, including all intermediate results, is outside the range from -2^63 to 2^63-1.

## Commands

The input is ASCII without tabs, with one command per line, at most 5000. Apart from formulas, which can be wrong, all commands are well-formed. Never more than 2000 cells are not empty.

- `set CELL CONTENT`: changes the content of the cell. CONTENT is the whole rest of the line, 1 to 200 characters, and neither begins nor ends with a space. If it begins with `=`, it is a formula; if the formula is wrong (see below), print `error: bad formula` and change nothing. Otherwise, if CONTENT consists of 1 to 15 decimal digits, optionally with a `-` before them, it is a number. Otherwise it is a text.
- `clear CELL`: makes the cell empty.
- `get CELL`: prints the value of the cell, or `(empty)`.
- `formula CELL`: prints the content of the cell: a formula in its normal form (see below), a number, a text, or `(empty)`.
- `show CELL1:CELL2`: prints the values of the rectangle with CELL1 at the top left and CELL2 at the bottom right, one line per row, the values separated by `|`. For an empty cell print nothing between the separators.
- `copy CELL1 CELL2`: CELL2 gets the content of CELL1 (if CELL1 is empty, CELL2 becomes empty). In a formula, every reference is adapted as described below.
- `insert N` (1 ≤ N ≤ 999): inserts an empty row before row N. The contents of row N and all rows below it move down by one row. If row 999 has a cell that is not empty, print `error: sheet full` and change nothing.
- `delete N` (1 ≤ N ≤ 999): deletes the contents of row N; the contents of all rows below it move up by one row.

Numbers are always printed in decimal without leading zeros and without `-0`.

## Formulas

```
formula    := "=" comparison
comparison := concat [ ("=" | "<>" | "<" | "<=" | ">" | ">=") concat ]
concat     := sum ("&" sum)*
sum        := product (("+" | "-") product)*
product    := unary (("*" | "/") unary)*
unary      := "-" unary | primary
primary    := NUMBER | STRING | REFERENCE | "#REF!" | "(" comparison ")"
            | "IF" "(" comparison "," comparison "," comparison ")"
            | ("SUM" | "MIN" | "MAX" | "COUNT") "(" argument ("," argument)* ")"
argument   := RANGE | comparison
RANGE      := REFERENCE ":" REFERENCE
```

- NUMBER is 1 to 15 decimal digits. STRING is `"`, any number of characters other than `"`, and `"`.
- REFERENCE is an optional `$`, a letter, an optional `$`, and a row number from 1 to 999 without leading zeros.
- Letters in references and function names can be uppercase or lowercase.
- Spaces are allowed between these tokens, but not inside them (except in a STRING). Operators of two characters are read as one token wherever possible. A maximal run of letters, digits and `$` is always one token.

The *normal form* is the formula without spaces outside of strings, with references and function names in uppercase. Everything else, such as parentheses and the digits of numbers, stays as it was written.

A RANGE stands for the cells of the rectangle that has the two references as opposite corners, whichever corners they are.

## Values

The value of a cell is empty, a number, a text or an error. The errors are `#REF!`, `#DIV/0!`, `#VALUE!` and `#CYCLE!`. (A text that looks like an error is still a text.) The value of a formula is computed like this:

- A REFERENCE has the value of its cell. `#REF!` has the error `#REF!` as its value.
- All binary operators: if the left operand is an error, the result is this error; otherwise, if the right operand is an error, the result is that error. Only then are the types checked.
- `+ - * /` and unary `-`: a text as an operand gives `#VALUE!`, an empty value counts as 0. Division by 0 gives `#DIV/0!`; otherwise the quotient is rounded towards zero. Unary `-` of an error is the error.
- `&` joins two texts. A number is converted to its decimal form and an empty value to a text without characters.
- Comparisons give 1 (true) or 0 (false). Two numbers are compared by value, two texts in byte order. A number and a text give `#VALUE!`. If exactly one operand is empty, it counts as 0 if the other one is a number, and as a text without characters if the other one is a text. Two empty values are equal.
- `IF(c, x, y)`: if `c` is an error, the result is this error; if `c` is a text, the result is `#VALUE!`. Otherwise the result is the value of `y` if `c` is 0 or empty, else the value of `x`. The argument that is not chosen does not influence the result.
- `SUM`, `MIN`, `MAX`, `COUNT` look at the values of their arguments from left to right, and for a RANGE at the values of its cells row by row from top to bottom, each row from left to right. If there are errors among them, the result is the first error. Otherwise texts and empty values are ignored, and the result is the sum, the smallest, the largest or the number of the numbers. If there are no numbers, the result is 0.
- If the result of a whole formula is empty, the value of the cell is 0.

A cell *depends* on all cells that appear in its formula, alone or in a RANGE, also in an argument of `IF` that is not chosen, and on all cells that those cells depend on. If a cell depends on itself, its value is `#CYCLE!`. For other cells that refer to it, this is an error like any other. Dependencies can form chains through all the cells of the sheet.

## Adapting references

- `copy` moves the references: with CELL2 being `c` columns to the right and `r` rows below CELL1 (both can be negative), every column letter without a `$` before it moves by `c` columns, and every row number without a `$` before it moves by `r` rows. `$` signs stay. A reference that would leave the sheet is replaced by `#REF!`. If this happens to at least one corner of a RANGE, the whole RANGE is replaced by one `#REF!`.
- `insert N` adds 1 to all row numbers ≥ N in all formulas of the sheet, with or without `$`. If a row number becomes 1000, the reference (or the whole RANGE) is replaced by `#REF!`.
- `delete N` subtracts 1 from all row numbers > N in all formulas of the sheet, with or without `$`. A single reference to row N is replaced by `#REF!`. A RANGE is replaced by `#REF!` if it only covers row N. Otherwise, if one of its corners is in row N, the RANGE loses this row: if the other corner is below, the row number stays N; if the other corner is above, it becomes N - 1.

These changes are permanent: a `#REF!` in a formula never becomes a reference again.

### Example input
```text
set A1 10
set A2 -4
set A3 text
set B1 = sum( A1:a3 , 5 ) * (2+$a$1)
get B1
formula B1
copy B1 C2
formula C2
get C2
set D1 =IF(A1>A2, "big " & A1, 1/0)
set D2 =D3+1
set D3 =D2
set D4 =1/0+D3
show A1:D4
delete 3
formula B1
insert 2
formula B1
formula D1
copy D1 A1
formula A1
set C1 =1+
```

### Example output
```text
132
=SUM(A1:A3,5)*(2+$A$1)
=SUM(B2:B4,5)*(2+$A$1)
60
10|132||big 10
-4||60|#CYCLE!
text|||#CYCLE!
|||#DIV/0!
=SUM(A1:A2,5)*(2+$A$1)
=SUM(A1:A3,5)*(2+$A$1)
=IF(A1>A3,"big "&A1,1/0)
=IF(#REF!>#REF!,"big "&#REF!,1/0)
error: bad formula
```
