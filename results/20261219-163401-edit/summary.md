# Run 20261219-163401-edit

Models: claude-haiku-5-5@high · samples per cell: 3 · max attempts: 3

Toolchains: zepto: Zepto 0.1.0; go: go version go1.27.5 linux/arm64

## Overall

Percentages with 95% Wilson intervals. Samples of one task are correlated, so treat differences smaller than the intervals as noise. Python's build step only checks syntax, so its name and type errors show up as crashes, not compile errors.

| model | lang | n | pass@1 | solved@3 | rounds (solved) | 1st: compile err | 1st: crash/timeout | 1st: wrong | 1st: no/cut code | out tokens | excluded |
|---|---|---|---|---|---|---|---|---|---|---|---|
| claude-haiku-5-5@high | go | 36 | 100% (90–100) | 100% (90–100) | 1.00 | 0% | 0% | 0% | 0% | 12751 |  |
| claude-haiku-5-5@high | zepto | 36 | 97% (86–100) | 100% (90–100) | 1.03 | 3% | 0% | 0% | 0% | 13281 |  |

## Why attempts failed (all rounds)

| lang | compile errors | top categories | crashes/timeouts | top kinds |
|---|---|---|---|---|
| zepto | 1 | syntax 1 | 0 | – |

## Per task (first try / solved / samples)

| task | go | zepto |
|---|---|---|
| d05-stack-machine | 3/3/3 | 3/3/3 |
| d07-falling-blocks | 3/3/3 | 3/3/3 |
| d08-binary-dump | 3/3/3 | 3/3/3 |
| d09-order-book | 3/3/3 | 3/3/3 |
| d10-road-map | 3/3/3 | 3/3/3 |
| e06-patch | 3/3/3 | 3/3/3 |
| e07-spreadsheet | 3/3/3 | 3/3/3 |
| e08-layout | 3/3/3 | 3/3/3 |
| e09-sql | 3/3/3 | 2/3/3 |
| e10-scheduler | 3/3/3 | 3/3/3 |
| e11-terminal | 3/3/3 | 3/3/3 |
| e12-resolver | 3/3/3 | 3/3/3 |
