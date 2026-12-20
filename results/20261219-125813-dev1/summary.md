# Run 20261219-125813-dev1

Models: claude-haiku-5-5@high · samples per cell: 2 · max attempts: 3

Toolchains: zepto: Zepto 0.1.0

## Overall

Percentages with 95% Wilson intervals. Samples of one task are correlated, so treat differences smaller than the intervals as noise. Python's build step only checks syntax, so its name and type errors show up as crashes, not compile errors.

| model | lang | n | pass@1 | solved@3 | rounds (solved) | 1st: compile err | 1st: crash/timeout | 1st: wrong | 1st: no/cut code | out tokens | excluded |
|---|---|---|---|---|---|---|---|---|---|---|---|
| claude-haiku-5-5@high | zepto | 20 | 80% (58–92) | 90% (70–97) | 1.17 | 0% | 20% | 0% | 0% | 22052 |  |

## Why attempts failed (all rounds)

| lang | compile errors | top categories | crashes/timeouts | top kinds |
|---|---|---|---|---|
| zepto | 0 | – | 9 | exit_nonzero 9 |

## Per task (first try / solved / samples)

| task | zepto |
|---|---|
| d01-receipt | 2/2/2 |
| d02-text-box | 2/2/2 |
| d03-standings | 2/2/2 |
| d04-checked-registers | 2/2/2 |
| d05-stack-machine | 2/2/2 |
| d06-term-rewrite | 2/2/2 |
| d07-falling-blocks | 1/2/2 |
| d08-binary-dump | 2/2/2 |
| d09-order-book | 1/2/2 |
| d10-road-map | 0/0/2 |
