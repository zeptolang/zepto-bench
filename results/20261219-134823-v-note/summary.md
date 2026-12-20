# Run 20261219-134823-v-note

Models: claude-haiku-5-5@high · samples per cell: 3 · max attempts: 3

Toolchains: zepto: Zepto 0.1.0

## Overall

Percentages with 95% Wilson intervals. Samples of one task are correlated, so treat differences smaller than the intervals as noise. Python's build step only checks syntax, so its name and type errors show up as crashes, not compile errors.

| model | lang | n | pass@1 | solved@3 | rounds (solved) | 1st: compile err | 1st: crash/timeout | 1st: wrong | 1st: no/cut code | out tokens | excluded |
|---|---|---|---|---|---|---|---|---|---|---|---|
| claude-haiku-5-5@high | zepto | 21 | 100% (85–100) | 100% (85–100) | 1.00 | 0% | 0% | 0% | 0% | 19516 |  |

## Why attempts failed (all rounds)

| lang | compile errors | top categories | crashes/timeouts | top kinds |
|---|---|---|---|---|

## Per task (first try / solved / samples)

| task | zepto |
|---|---|
| d01-receipt | 2/2/2 |
| d02-text-box | 3/3/3 |
| d03-standings | 2/2/2 |
| d04-checked-registers | 2/2/2 |
| d05-stack-machine | 1/1/1 |
| d06-term-rewrite | 2/2/2 |
| d07-falling-blocks | 3/3/3 |
| d08-binary-dump | 2/2/2 |
| d09-order-book | 2/2/2 |
| d10-road-map | 2/2/2 |
