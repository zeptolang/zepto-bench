# Run 20261219-153602-dev-python

Models: claude-haiku-5-5@high · samples per cell: 3 · max attempts: 1

Toolchains: python: Python 3.12.16

## Overall

Percentages with 95% Wilson intervals. Samples of one task are correlated, so treat differences smaller than the intervals as noise. Python's build step only checks syntax, so its name and type errors show up as crashes, not compile errors.

| model | lang | n | pass@1 | solved@1 | rounds (solved) | 1st: compile err | 1st: crash/timeout | 1st: wrong | 1st: no/cut code | out tokens | excluded |
|---|---|---|---|---|---|---|---|---|---|---|---|
| claude-haiku-5-5@high | python | 30 | 90% (74–97) | 90% (74–97) | 1.00 | 0% | 3% | 7% | 0% | 12225 |  |

## Why attempts failed (all rounds)

| lang | compile errors | top categories | crashes/timeouts | top kinds |
|---|---|---|---|---|
| python | 0 | – | 1 | exception 1 |

## Per task (first try / solved / samples)

| task | python |
|---|---|
| d01-receipt | 3/3/3 |
| d02-text-box | 3/3/3 |
| d03-standings | 3/3/3 |
| d04-checked-registers | 3/3/3 |
| d05-stack-machine | 2/2/3 |
| d06-term-rewrite | 3/3/3 |
| d07-falling-blocks | 2/2/3 |
| d08-binary-dump | 3/3/3 |
| d09-order-book | 2/2/3 |
| d10-road-map | 3/3/3 |
