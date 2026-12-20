# Run 20261219-125821-dev-go

Models: claude-haiku-5-5@high · samples per cell: 2 · max attempts: 3

Toolchains: go: go version go1.27.5 linux/arm64

## Overall

Percentages with 95% Wilson intervals. Samples of one task are correlated, so treat differences smaller than the intervals as noise. Python's build step only checks syntax, so its name and type errors show up as crashes, not compile errors.

| model | lang | n | pass@1 | solved@3 | rounds (solved) | 1st: compile err | 1st: crash/timeout | 1st: wrong | 1st: no/cut code | out tokens | excluded |
|---|---|---|---|---|---|---|---|---|---|---|---|
| claude-haiku-5-5@high | go | 20 | 95% (76–99) | 100% (84–100) | 1.05 | 0% | 5% | 0% | 0% | 14724 |  |

## Why attempts failed (all rounds)

| lang | compile errors | top categories | crashes/timeouts | top kinds |
|---|---|---|---|---|
| go | 0 | – | 1 | panic 1 |

## Per task (first try / solved / samples)

| task | go |
|---|---|
| d01-receipt | 2/2/2 |
| d02-text-box | 2/2/2 |
| d03-standings | 2/2/2 |
| d04-checked-registers | 2/2/2 |
| d05-stack-machine | 1/2/2 |
| d06-term-rewrite | 2/2/2 |
| d07-falling-blocks | 2/2/2 |
| d08-binary-dump | 2/2/2 |
| d09-order-book | 2/2/2 |
| d10-road-map | 2/2/2 |
