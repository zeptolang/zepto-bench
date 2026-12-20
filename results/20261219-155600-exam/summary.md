# Run 20261219-155600-exam

Models: claude-haiku-5-5@high · samples per cell: 3 · max attempts: 3

Toolchains: zepto: Zepto 0.1.0

## Overall

Percentages with 95% Wilson intervals. Samples of one task are correlated, so treat differences smaller than the intervals as noise. Python's build step only checks syntax, so its name and type errors show up as crashes, not compile errors.

| model | lang | n | pass@1 | solved@3 | rounds (solved) | 1st: compile err | 1st: crash/timeout | 1st: wrong | 1st: no/cut code | out tokens | excluded |
|---|---|---|---|---|---|---|---|---|---|---|---|
| claude-haiku-5-5@high | zepto | 36 | 69% (53–82) | 97% (86–100) | 1.29 | 0% | 0% | 6% | 25% | 37691 |  |

## Why attempts failed (all rounds)

| lang | compile errors | top categories | crashes/timeouts | top kinds |
|---|---|---|---|---|

## Per task (first try / solved / samples)

| task | zepto |
|---|---|
| e01-rate-limiter | 3/3/3 |
| e02-image-edits | 3/3/3 |
| e03-route-table | 3/3/3 |
| e04-track | 3/3/3 |
| e05-account-merge | 2/3/3 |
| e06-patch | 2/2/3 |
| e07-spreadsheet | 0/3/3 |
| e08-layout | 3/3/3 |
| e09-sql | 0/3/3 |
| e10-scheduler | 3/3/3 |
| e11-terminal | 3/3/3 |
| e12-resolver | 0/3/3 |
