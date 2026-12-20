# Run 20261219-134823-v-pyfull

Models: claude-haiku-5-5@high · samples per cell: 3 · max attempts: 1

Toolchains: zepto: Zepto 0.1.0

Excluded from scores: 1 harness_error. Exclusions are not random (long, failing conversations hit API errors more often), so finish them with `langbench run --resume` before publishing.

## Overall

Percentages with 95% Wilson intervals. Samples of one task are correlated, so treat differences smaller than the intervals as noise. Python's build step only checks syntax, so its name and type errors show up as crashes, not compile errors.

| model | lang | n | pass@1 | solved@1 | rounds (solved) | 1st: compile err | 1st: crash/timeout | 1st: wrong | 1st: no/cut code | out tokens | excluded |
|---|---|---|---|---|---|---|---|---|---|---|---|
| claude-haiku-5-5@high | zepto | 29 | 0% (0–12) | 0% (0–12) | – | 100% | 0% | 0% | 0% | 20067 | 1 |

## Why attempts failed (all rounds)

| lang | compile errors | top categories | crashes/timeouts | top kinds |
|---|---|---|---|---|
| zepto | 29 | syntax 29 | 0 | – |

## Per task (first try / solved / samples)

| task | zepto |
|---|---|
| d01-receipt | 0/0/2 |
| d02-text-box | 0/0/3 |
| d03-standings | 0/0/3 |
| d04-checked-registers | 0/0/3 |
| d05-stack-machine | 0/0/3 |
| d06-term-rewrite | 0/0/3 |
| d07-falling-blocks | 0/0/3 |
| d08-binary-dump | 0/0/3 |
| d09-order-book | 0/0/3 |
| d10-road-map | 0/0/3 |
