---
title: Spreadsheet, change request
tags: edit
time_limit: 5
---
# Change request: truth values

Cells and formulas get a fourth kind of value besides numbers, texts and errors: the *truth values* `TRUE` and `FALSE`. `get`, `show` and `formula` print them like this.

**Input.** If the CONTENT of `set` is the word `true` or `false`, in any mixture of uppercase and lowercase, it is a truth value, not a text. In formulas, `TRUE` and `FALSE` are new tokens and can be used as a `primary`; like function names, they can be written in any case and are uppercase in the normal form.

**Comparisons** now give `TRUE` or `FALSE` instead of 1 or 0. Two truth values can be compared; `FALSE` is less than `TRUE`. A truth value and a number, or a truth value and a text, give `#VALUE!`. An empty operand counts as `FALSE` if the other one is a truth value.

**Other rules**

- For `+ - * /` and unary `-`, `TRUE` counts as 1 and `FALSE` as 0; the result is a number.
- `&` converts truth values to the texts `TRUE` and `FALSE`.
- `IF`: the condition `FALSE` chooses `y`, `TRUE` chooses `x`.
- `SUM`, `MIN`, `MAX` and `COUNT` ignore truth values, as they ignore texts.

**New function** `NOT(comparison)`, also a `primary`, with exactly one argument (not a RANGE). An error as the argument is the result, a text gives `#VALUE!`. Otherwise the result is `TRUE` if the argument is 0, `FALSE` or empty, else `FALSE`.

Everything not mentioned here stays as it is.

### Example input
```text
set A1 5
set A2 True
set B1 =a1>3
set B2 = not( B1 ) & "!"
set B3 =IF(A2=B1, A1+true, 0)
set C1 =COUNT(A1:B3, 1=1)
set C2 =A1=A2
set C3 =NOT(A9)<A9
show A1:C3
formula A2
formula B2
formula B3
set A1 =NOT(A2:B2)
```

### Example output
```text
5|TRUE|2
TRUE|FALSE!|#VALUE!
|6|FALSE
TRUE
=NOT(B1)&"!"
=IF(A2=B1,A1+TRUE,0)
error: bad formula
```
