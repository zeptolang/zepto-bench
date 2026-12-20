# Run 20261219-155600-exam-go

Models: claude-haiku-5-5@high · samples per cell: 3 · max attempts: 3

Toolchains: go: go version go1.27.5 linux/arm64

## Overall

Percentages with 95% Wilson intervals. Samples of one task are correlated, so treat differences smaller than the intervals as noise. Python's build step only checks syntax, so its name and type errors show up as crashes, not compile errors.

| model | lang | n | pass@1 | solved@3 | rounds (solved) | 1st: compile err | 1st: crash/timeout | 1st: wrong | 1st: no/cut code | out tokens | excluded |
|---|---|---|---|---|---|---|---|---|---|---|---|
| claude-haiku-5-5@high | go | 36 | 81% (65–90) | 100% (90–100) | 1.22 | 0% | 0% | 11% | 8% | 31563 |  |

## Why attempts failed (all rounds)

| lang | compile errors | top categories | crashes/timeouts | top kinds |
|---|---|---|---|---|
| go | 0 | – | 1 | panic 1 |

## Per task (first try / solved / samples)

| task | go |
|---|---|
| e01-rate-limiter | 3/3/3 |
| e02-image-edits | 3/3/3 |
| e03-route-table | 3/3/3 |
| e04-track | 3/3/3 |
| e05-account-merge | 2/3/3 |
| e06-patch | 2/3/3 |
| e07-spreadsheet | 3/3/3 |
| e08-layout | 2/3/3 |
| e09-sql | 2/3/3 |
| e10-scheduler | 3/3/3 |
| e11-terminal | 2/3/3 |
| e12-resolver | 1/3/3 |
