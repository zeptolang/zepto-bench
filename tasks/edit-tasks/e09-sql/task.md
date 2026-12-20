---
title: Query engine, change request
tags: edit
time_limit: 5
---
# Change request: CASE, and DISTINCT in aggregates

Two additions to the grammar of queries. `CASE`, `WHEN`, `THEN`, `ELSE` and `END` are new keywords, so they can no longer be names.

**Conditional values.** A `factor` can also be

```
CASE WHEN expr THEN sum {WHEN expr THEN sum} [ELSE sum] END
```

What follows `WHEN` is a condition. The value is that of the `sum` after the first `WHEN` whose condition is true (not false or NULL). If there is none, it is the value after `ELSE`, or NULL without `ELSE`. All the possible values of one `CASE` are numbers or all are texts; NULL fits everywhere. A `CASE` can appear wherever a `factor` can, also inside another one or inside an aggregate, and an aggregate can appear anywhere inside a `CASE` in items, `HAVING` and `ORDER BY`. An item that is a `CASE` without an `AS` name has the column name `?`.

**Aggregates over different values.** In `COUNT`, `SUM`, `MIN` and `MAX`, `DISTINCT` can be written directly before the expression, as in `SUM(DISTINCT pay)`. Then every value that is not NULL is only looked at once, however often it occurs in the group. `COUNT(DISTINCT *)` does not exist.

The rules for errors apply to all columns in a `CASE` and in these aggregates, also in parts that are never evaluated. A query with such an aggregate is grouped like with any other.

Everything not mentioned here stays as it is.

### Example input
```text
table staff 5
name:text dept:text pay:int
Ann|dev|90
Bob|dev|70
Cyd|ops|70
Dan||
Eve|ops|70
select name, case when pay > 80 then 'high' when pay > 0 then 'low' end as level from staff order by case when dept is null then 0 else 1 end, name desc
SELECT dept, COUNT(DISTINCT pay), SUM(DISTINCT pay) AS s, SUM(CASE WHEN pay = 70 THEN 1 ELSE 0 END) AS n FROM staff GROUP BY dept
SELECT dept, CASE WHEN COUNT(*) > 1 THEN pay END FROM staff GROUP BY dept
```

### Example output
```text
query 1
name|level
Dan|NULL
Eve|low
Cyd|low
Bob|low
Ann|high
(5 rows)
query 2
dept|?|s|n
dev|2|160|1
ops|1|70|2
NULL|0|NULL|0
(3 rows)
query 3
error: column pay is not grouped
```
