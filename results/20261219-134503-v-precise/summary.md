# Run 20261219-134503-v-precise

Models: claude-haiku-5-5@high · samples per cell: 3 · max attempts: 3

Toolchains: zepto: Zepto 0.1.0

## Overall

Percentages with 95% Wilson intervals. Samples of one task are correlated, so treat differences smaller than the intervals as noise. Python's build step only checks syntax, so its name and type errors show up as crashes, not compile errors.

| model | lang | n | pass@1 | solved@3 | rounds (solved) | 1st: compile err | 1st: crash/timeout | 1st: wrong | 1st: no/cut code | out tokens | excluded |
|---|---|---|---|---|---|---|---|---|---|---|---|
| claude-haiku-5-5@high | zepto | 30 | 97% (83–99) | 100% (89–100) | 1.03 | 3% | 0% | 0% | 0% | 22581 |  |

## Why attempts failed (all rounds)

| lang | compile errors | top categories | crashes/timeouts | top kinds |
|---|---|---|---|---|
| zepto | 1 | syntax 1 | 0 | – |

## Per task (first try / solved / samples)

| task | zepto |
|---|---|
| d01-receipt | 2/3/3 |
| d02-text-box | 3/3/3 |
| d03-standings | 3/3/3 |
| d04-checked-registers | 3/3/3 |
| d05-stack-machine | 3/3/3 |
| d06-term-rewrite | 3/3/3 |
| d07-falling-blocks | 3/3/3 |
| d08-binary-dump | 3/3/3 |
| d09-order-book | 3/3/3 |
| d10-road-map | 3/3/3 |
