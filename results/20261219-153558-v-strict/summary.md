# Run 20261219-153558-v-strict

Models: claude-haiku-5-5@high · samples per cell: 3 · max attempts: 1

Toolchains: zepto: Zepto 0.1.0

## Overall

Percentages with 95% Wilson intervals. Samples of one task are correlated, so treat differences smaller than the intervals as noise. Python's build step only checks syntax, so its name and type errors show up as crashes, not compile errors.

| model | lang | n | pass@1 | solved@1 | rounds (solved) | 1st: compile err | 1st: crash/timeout | 1st: wrong | 1st: no/cut code | out tokens | excluded |
|---|---|---|---|---|---|---|---|---|---|---|---|
| claude-haiku-5-5@high | zepto | 30 | 0% (0–11) | 0% (0–11) | – | 100% | 0% | 0% | 0% | 20375 |  |

## Why attempts failed (all rounds)

| lang | compile errors | top categories | crashes/timeouts | top kinds |
|---|---|---|---|---|
| zepto | 30 | syntax 30 | 0 | – |

## Per task (first try / solved / samples)

| task | zepto |
|---|---|
| d01-receipt | 0/0/3 |
| d02-text-box | 0/0/3 |
| d03-standings | 0/0/3 |
| d04-checked-registers | 0/0/3 |
| d05-stack-machine | 0/0/3 |
| d06-term-rewrite | 0/0/3 |
| d07-falling-blocks | 0/0/3 |
| d08-binary-dump | 0/0/3 |
| d09-order-book | 0/0/3 |
| d10-road-map | 0/0/3 |
