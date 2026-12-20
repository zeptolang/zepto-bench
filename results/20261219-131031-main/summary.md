# Run 20261219-131031-main

Models: claude-haiku-5-5@high · samples per cell: 3 · max attempts: 3

Toolchains: zepto: Zepto 0.1.0

## Overall

Percentages with 95% Wilson intervals. Samples of one task are correlated, so treat differences smaller than the intervals as noise. Python's build step only checks syntax, so its name and type errors show up as crashes, not compile errors.

| model | lang | n | pass@1 | solved@3 | rounds (solved) | 1st: compile err | 1st: crash/timeout | 1st: wrong | 1st: no/cut code | out tokens | excluded |
|---|---|---|---|---|---|---|---|---|---|---|---|
| claude-haiku-5-5@high | zepto | 48 | 92% (80–97) | 100% (93–100) | 1.10 | 2% | 0% | 0% | 6% | 14742 |  |

## Why attempts failed (all rounds)

| lang | compile errors | top categories | crashes/timeouts | top kinds |
|---|---|---|---|---|
| zepto | 1 | syntax 1 | 0 | – |

## Per task (first try / solved / samples)

| task | zepto |
|---|---|
| 01-word-freq | 3/3/3 |
| 02-brackets | 3/3/3 |
| 03-expr-eval | 2/3/3 |
| 04-grid-paths | 3/3/3 |
| 05-lru-cache | 3/3/3 |
| 06-intervals | 3/3/3 |
| 07-bank-ledger | 3/3/3 |
| 08-csv-stats | 3/3/3 |
| 09-topo-order | 3/3/3 |
| 10-big-multiply | 3/3/3 |
| 11-mini-interp | 0/3/3 |
| 12-regex | 3/3/3 |
| 13-json-canon | 3/3/3 |
| 14-fs-tree | 3/3/3 |
| 15-rational-calc | 3/3/3 |
| 16-calendar | 3/3/3 |
