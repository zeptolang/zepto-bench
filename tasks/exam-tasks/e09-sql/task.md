---
title: Query engine
tags: hard, parsing, hashing, sorting, strings, errors
time_limit: 5
---
Answer queries over tables, in a small dialect of SQL.

## Input

The input is ASCII without tabs. First come the tables, at most 20, each in this form:

```
table NAME ROWS
COLUMN:TYPE COLUMN:TYPE ...
VALUE|VALUE|...
```

The second line names the 1 to 20 columns; TYPE is `int` or `text`. Exactly ROWS lines follow (0 ≤ ROWS ≤ 5000), one per row, with one value per column in the same order. An empty value stands for NULL in columns of both types (so there are no texts without characters in the tables). An `int` value is a decimal integer; a `text` value consists of printable characters other than `|`, also spaces (no line ends with a space).

Every line after the tables is one query, at most 500. Names of tables, columns and aliases consist of lowercase letters, digits and `_`, begin with a letter, and are never keywords. The columns of one table have different names, and so do the tables.

## Queries

Keywords can be written in uppercase, lowercase or a mixture. Spaces are allowed between tokens, and necessary only where two names, keywords or numbers would otherwise run together. `[ ]` marks an optional part, `{ }` a part that can appear any number of times, also zero.

```
query     := SELECT [DISTINCT] items FROM source { [LEFT] JOIN source ON expr }
             [WHERE expr] [GROUP BY column {, column}] [HAVING expr]
             [ORDER BY key {, key}] [LIMIT INTEGER [OFFSET INTEGER]]
items     := * | item {, item}
item      := expr [AS NAME]
source    := NAME [[AS] NAME]
key       := expr [ASC | DESC]
expr      := conj {OR conj}
conj      := neg {AND neg}
neg       := NOT neg | predicate
predicate := sum [ (= | <> | < | <= | > | >=) sum
                 | IS [NOT] NULL
                 | [NOT] IN ( sum {, sum} )
                 | [NOT] BETWEEN sum AND sum
                 | [NOT] LIKE sum ]
sum       := product {(+ | -) product}
product   := factor {* factor}
factor    := - factor | INTEGER | STRING | NULL | column | ( expr ) | aggregate
column    := NAME | NAME.NAME
aggregate := COUNT(*) | (COUNT | SUM | MIN | MAX) ( expr )
```

STRING is written in single quotes; two single quotes inside stand for one. INTEGER has only digits. There are no comments: `--` is two minus signs.

All queries follow this grammar and make sense except for the errors described below. In particular, you can rely on the following: types always fit (only numbers are used with `+ - *` and `SUM`; only values of equal type are compared, `NULL` fits everywhere; `AND`, `OR`, `NOT`, `ON`, `WHERE` and `HAVING` get conditions, that is comparisons and the like; items, keys, and arguments of aggregates are numbers or texts, not conditions). Aggregates only appear in items, `HAVING` and `ORDER BY` and are never nested. All names of sources in a query are different. All `AS` names of items in a query are different. `*` is never used as `items` in a grouped query (see below). With `DISTINCT`, every key is the `AS` name of an item. All numbers, including intermediate results, fit into 64-bit signed integers. No query has to look at more than 200 000 combinations of rows.

## Sources and columns

The name of a source is its alias (the second NAME), or the name of the table if there is no alias. `x.c` means the column `c` of the source with the name `x`. A NAME alone means the column with this name of the only source that has such a column. In the condition after `ON`, only the source of this `JOIN` and the sources to the left of it are known; everywhere else, all sources are known.

A key in `ORDER BY` that is just a NAME (with or without `ASC` or `DESC`) and equal to the `AS` name of an item means this item, even if there is also a column with this name. Anywhere else `AS` names have no meaning. A key that is an INTEGER is just a constant, not the number of an item.

## Meaning

1. **Rows.** Begin with the rows of the first source in order. Each `JOIN`, from left to right, combines every row so far with every row of the new source, in order (all partners of the first row, then all partners of the second row, ...) and keeps those combinations for which the condition after `ON` is true. With `LEFT JOIN`, a row without any such partner is kept once, in its place in the order, and all columns of the new source are NULL in it.
2. **`WHERE`** keeps the rows for which the condition is true.
3. **Groups.** A query is *grouped* if it has `GROUP BY`, `HAVING` or an aggregate. With `GROUP BY`, rows with equal values in all its columns form a group (NULL is equal to NULL here); the groups are ordered by their first rows. Without `GROUP BY`, all rows together form one group, even if there are no rows. `HAVING` keeps the groups for which the condition is true. Then every group gives one output row.
4. **Items.** Every remaining row or group gives an output row with the values of the items. `*` means all columns of all sources in order.
5. **`DISTINCT`** removes every output row that is equal to an earlier one (NULL is equal to NULL here).
6. **`ORDER BY`** sorts the output rows by the first key, rows with equal first keys by the second key, and so on; rows with all keys equal stay in their order. `ASC` is the default. With `ASC`, NULL comes before all other values, with `DESC` after them.
7. **`LIMIT n OFFSET m`** skips the first `m` rows (0 if there is no `OFFSET`) and keeps at most `n` of the others.

Texts are compared in byte order, case-sensitive.

**NULL.** Arithmetic with NULL gives NULL. Conditions can be true, false or NULL. Comparisons and `LIKE` with NULL on at least one side give NULL. `NOT` of NULL is NULL. `AND` is false if at least one side is false, otherwise NULL if at least one side is NULL, otherwise true. `OR` is true if at least one side is true, otherwise NULL if at least one side is NULL, otherwise false. `IS NULL` and `IS NOT NULL` are never NULL.

`a IN (x, y, ...)` means `(a = x OR a = y OR ...)`. `a BETWEEN x AND y` means `(a >= x AND a <= y)`. In the pattern on the right of `LIKE`, `%` stands for any number of characters (also zero) and `_` for exactly one character; all others stand for themselves, and the pattern has to match the whole text. `a NOT IN ...`, `a NOT BETWEEN ...` and `a NOT LIKE ...` mean `NOT` of the whole condition.

**Aggregates.** `COUNT(*)` is the number of rows in the group. The others look at the values of the expression for all rows of the group that are not NULL: `COUNT` is their number, `SUM`, `MIN` and `MAX` their sum, smallest and largest value, or NULL if there are none.

## Errors

A query can have errors. Then print only the first one by these rules, in this order:

1. `error: unknown table X` for the first source whose table does not exist.
2. For the first column in the query, in the order of the text, that is wrong: `error: unknown column X` if there is no such column (also if there is no source with this name), or `error: ambiguous column X` if it is a NAME alone and several known sources have such a column. X is the column as written in the query, without spaces.
3. In a grouped query: `error: column X is not grouped` for the first column, in the order of the text, in items, `HAVING` or `ORDER BY` that is not inside an aggregate and is not one of the `GROUP BY` columns. (`x.c` and `c` can be the same column.)

## Output

For every query print `query N` (from 1). If it has an error, print only the line with the error after this. Otherwise print a line with the names of the output columns, then the output rows, then `(R rows)` with their number (also `(1 rows)`). Names and values are separated by `|`, NULL is printed as `NULL`. The name of an output column is its `AS` name; without one, it is the name of the column, without the source, if the item is just a column (possibly in parentheses), and `?` for all other items. For `*` the names are those of the columns.

### Example input
```text
table staff 5
id:int name:text dept:text boss:int pay:int
1|Ann|dev||90
2|Bob|dev|1|70
3|Cyd|ops|1|70
4|Dan||2|
5|Eve|ops|3|40
table dept 3
code:text title:text
dev|Development
ops|Operations
law|Law
select * from dept where title not like '%e%'
SELECT s.name, b.name AS boss FROM staff s LEFT JOIN staff AS b ON s.boss=b.id WHERE s.pay>=70 OR b.pay IS NULL ORDER BY boss DESC, s.name
SELECT title, COUNT(*) AS n, SUM(pay)*12, MIN(name) FROM staff JOIN dept ON dept = code GROUP BY title HAVING COUNT(*)>1 ORDER BY n DESC, title DESC
SELECT DISTINCT pay AS p FROM staff WHERE NOT pay IN (90, NULL) OR dept IS NULL ORDER BY p
SELECT name FROM staff a JOIN staff b ON a.id = b.boss
SELECT dept, pay, count(*) FROM staff GROUP BY dept
SELECT COUNT(pay), MAX(pay) FROM staff WHERE id > 5
```

### Example output
```text
query 1
code|title
law|Law
(1 rows)
query 2
name|boss
Bob|Ann
Cyd|Ann
Ann|NULL
(3 rows)
query 3
title|n|?|?
Operations|2|1320|Cyd
Development|2|1920|Ann
(2 rows)
query 4
p
NULL
(1 rows)
query 5
error: ambiguous column name
query 6
error: column pay is not grouped
query 7
?|?
0|NULL
(1 rows)
```
