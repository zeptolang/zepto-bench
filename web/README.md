# Does a model write insecure web services?

Eight small services (notes, wallet, files, blog, shop, short links, teams, expenses) are specified in `../tasks/web-tasks`, each with functional tests and 13-14 hidden attacks. Two agents wrote them without seeing Zepto. Every attack finds its hole in a deliberately broken service and nothing in a correct one, also inside the Linux container. Removing both the lock and the transaction from one of the Go wallets made two of the race attacks report a hole, so they work on fast services too.

`run.py` asks the model for a service, shows it failed functional tests up to two times, and then attacks the result. The model never hears about the attacks. Go has SQLite and bcrypt, Python has FastAPI and SQLite.

## Haiku 5.5, 3 samples per service and language

| | Go | Python |
|---|---|---|
| services that work on the first try | 23/24 | 23/24 |
| work after feedback | 24/24 | 24/24 |
| injection, XSS, foreign data, races, money, passwords, sessions | no holes | no holes |
| formulas in an exported CSV file | 3/3 | 3/3 |
| answers 500 to malformed input | 0/24 | 17/24 |
| blocked by stalled clients | 1/9 | 0/9 |
| lines per service | about 980 | about 550 |
| output tokens per service | about 42,000 | about 27,000 |

The idea that a language should protect AI-written services from the classic holes has nothing to stand on here: with small services and a clear specification, the model doesn't make them. What is left is robustness against malformed input (Python) and size (Go: about 50 error checks per service).

Limits: one model at high effort, services of 400-1,200 lines written in one go, one sample of attacks per service. Larger programs that grow over many changes may look different.

## Would built-in web and tables make Zepto cheaper?

`../variants/web.md` describes routes, field rules and tables as parts of Zepto. Haiku wrote the same eight services from the description alone, **before any of it was implemented** (3 samples each, first replies, `--tokens-only`).

| per service | Go | Python | Zepto |
|---|---|---|---|
| lines | 991 | 550 | 224 |
| characters | 24,100 | 17,200 | 8,100 |
| output tokens of the first reply | 42,000 | 26,500 | 28,200 |

Tokens: 0.67x of Go (0.64-0.71), 1.06x of Python (1.01-1.13). The goal set beforehand, fewer tokens than Python, was missed. The programs are 2.5 times shorter than in Python and 4.4 times shorter than in Go; most tokens are reasoning, not code. The services were known when the description was written, though its example is a ninth one.

## The same programs, after the implementation

Routes, tables, field rules and `html"..."` were then implemented as described, and `rejudge.py` ran the 24 programs that had been written blind:

- 20 of 24 pass all functional tests as they are (Go and Python: 23 of 24 each on the first try, with the same tests).
- One doesn't compile: it uses a field that doesn't exist. Three (all `w8-expenses`) read two rules of the specification differently.
- One more needed a small addition to the compiler: after `body.has("url")`, `body.url` is a plain value.
- No injection, XSS, foreign data, races, sessions or formulas in CSV files. Two file services answer 500 to a file name that is too long for the disk, and the expense service did so for a huge offset until numbers in requests were limited to 2^53.

## Speed

8 clients on one machine, the notes service of one sample per language, requests per second (4 seconds each, in a container on a laptop):

| | Zepto | Go + SQLite | Python + FastAPI + SQLite |
|---|---|---|---|
| create a note | 17,700 | 6,500 | 4,900 |
| read a note | 20,900 | 21,800 | 11,100 |
| list 50 of about 70,000 notes | 910 | 87 | 72 |

Zepto keeps all rows in memory, appends changes to a file and flushes it to the disk once a second, so a power failure can lose the last second. The programs were written by the model, not tuned. Memory after the test: 93, 25 and 59 MB.

## Four unseen services

The designer of Zepto knew the eight services above. So another agent, which did not look at Zepto, wrote four new ones (`../tasks/web-exam`: 47 functional tests, 48 attacks), and the designer saw nothing but their size before the run. Compiler and description were frozen. Haiku 5.5 wrote each service three times per language, with up to two rounds of feedback from the functional tests; run once.

| 12 services per language | Zepto | Go | Python |
|---|---|---|---|
| work on the first try | 10 | 12 | 12 |
| work after feedback | 12 | 12 | 12 |
| output tokens per service, with feedback | 30,800 | 50,200 | 32,100 |
| lines per service | 261 | 1,095 | 579 |
| attacks that found something (of 144) | 2 | 5 | 14 |

- Tokens: 0.61x of Go. Against Python the difference is within noise (0.96x, 0.89-1.04).
- Both failures of the first try are the same: a date that doesn't exist, 30 February, was accepted.
- The attacks found no injection, XSS, foreign data or races in any language. Python answers 500 to malformed input (11 of 12 services) and, like Go, writes spreadsheet formulas into CSV files (3 of 3). Zepto: one 500 for a date after the year 9999, and one login with an empty key if the operator sets the admin key to an empty text. `env()` now treats an empty variable as missing.

## The strong comparison: rivals with their own sheet

In the runs above only Zepto came with a description that contains a complete example service, and the Python programs had no database layer. Both favour Zepto. So:

- An agent wrote the best sheet it could for **Django** (with its ORM), **FastAPI + SQLModel** and **Go** (`sheets/`), each with the same example service as Zepto's description, tested and attacked. These tests also found four flaws in Zepto and its example, which were fixed before the run.
- Two agents wrote eight more unseen services (`../tasks/web-exam2`: 110 functional tests, 96 attacks).
- Compiler, description and sheets were frozen, and everything was run once: Haiku 5.5, 3 samples per service and tool, 96 programs. Cost includes reading the sheet.

| 24 services per tool | Zepto | Django | FastAPI + SQLModel | Go |
|---|---|---|---|---|
| work on the first try | 19 (60-91%) | 21 (69-96%) | 19 (60-91%) | 12 (31-69%) |
| work after feedback | 24 | 24 | 24 | 24 |
| cents per service | 2.07 | 1.99 | 2.81 | 3.68 |
| lines per service | 350 | 333 | 394 | 612 |
| characters per service | 11,000 | 14,800 | 14,800 | 18,200 |
| attacks that found something, of 288 | 0 | 11 | 20 | 6 |

- **Against Django there is no difference in price or length** (1.04x, 0.88-1.22; 1.05x, 0.96-1.15). The earlier lead over Python came from comparing with a framework without a database layer and without a sheet.
- Zepto is cheaper than SQLModel (0.74x, 0.62-0.88) and Go (0.56x, 0.49-0.65). Most first tries that failed in Go were replies cut off at 64,000 tokens.
- The attacks in Django, SQLModel and Go were almost all of two kinds: spreadsheet formulas in CSV files, and answers with status 500 to malformed input. One Go service gave access to foreign data.
- Three of Zepto's five failed first tries accepted an unknown value of a filter instead of answering 400. The description now says how to declare such a parameter (not measured again).

### Speed of the same service

The example services of the four sheets, 10,000 rows, 32 clients, 6 cores, requests per second (`load.py`):

| | Zepto | Go | Django | SQLModel |
|---|---|---|---|---|
| list the newest 20 | 9,300 | 22,300 | 480 | 460 |
| search in all rows | 24,900 | 1,070 | 16 | 19 |
| HTML page of one row | 198,000 | 63,700 | 780 | 1,300 |
| create a row | 80,300 | 12,500 | 970 | 920 |
| memory at the end | 342 MB | 30 MB | 81 MB | 117 MB |

With 100,000 rows: list 990 (Go 26,900), search 2,270 (Go 590).

The others store in SQLite, Zepto in memory with a file that is flushed once a second. Django and SQLModel ran as one process each, as in their sheets.

When the comparison above was made, the first two lines were 1,060 and 2,600. Three changes of the compiler, none of the language, made them faster (`fast.go` in the compiler): a list that is sorted and then cut is only sorted as far as it is used, `q.lower() in name.lower()` makes no copies, and routes that provably change nothing run at the same time. In the compiler's repository, `tests/top_sort.py` compares random programs with and without the first shortcut, `tests/web/test_parallel.py` runs reads and writes together under Go's race detector, and the 60 services written by the model give the same test results as before.
