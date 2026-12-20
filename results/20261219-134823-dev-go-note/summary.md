# Run 20261219-134823-dev-go-note

Models: claude-haiku-5-5@high · samples per cell: 3 · max attempts: 3

Toolchains: go: go version go1.27.5 linux/arm64

## Overall

Percentages with 95% Wilson intervals. Samples of one task are correlated, so treat differences smaller than the intervals as noise. Python's build step only checks syntax, so its name and type errors show up as crashes, not compile errors.

| model | lang | n | pass@1 | solved@3 | rounds (solved) | 1st: compile err | 1st: crash/timeout | 1st: wrong | 1st: no/cut code | out tokens | excluded |
|---|---|---|---|---|---|---|---|---|---|---|---|
| claude-haiku-5-5@high | go | 30 | 97% (83–99) | 100% (89–100) | 1.03 | 0% | 0% | 3% | 0% | 13956 |  |

## Why attempts failed (all rounds)

| lang | compile errors | top categories | crashes/timeouts | top kinds |
|---|---|---|---|---|

## Per task (first try / solved / samples)

| task | go |
|---|---|
| d01-receipt | 3/3/3 |
| d02-text-box | 3/3/3 |
| d03-standings | 2/3/3 |
| d04-checked-registers | 3/3/3 |
| d05-stack-machine | 3/3/3 |
| d06-term-rewrite | 3/3/3 |
| d07-falling-blocks | 3/3/3 |
| d08-binary-dump | 3/3/3 |
| d09-order-book | 3/3/3 |
| d10-road-map | 3/3/3 |
