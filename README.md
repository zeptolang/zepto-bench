# zepto-bench

Measurements behind [Zepto](https://github.com/zeptolang/zepto), a language designed for code that LLMs write: tasks, scripts, every prompt setting, and every reply of the model. All runs: Claude Haiku 5.5, high effort, December 2026.

**The question:** can a model write a language it has never seen, from a description that fits in the prompt, and is there any advantage in it?

**The short answer:** it can. For plain algorithms it costs more than a language the model knows. For web services, where routes, storage and input rules are part of the language, it costs as much as Django and less than Go or FastAPI + SQLModel.

| experiment | programs | result |
|---|---|---|
| [16 algorithm tasks](#algorithm-tasks) | 48 | 44 right on the first try (Go 48), 1.48x the output tokens of Go |
| [12 unseen, longer tasks](#unseen-tasks) | 36 + 36 | 25 right on the first try (Go 29) |
| [changing existing programs](#changing-existing-programs) | 36 + 36 | 35 right on the first try (Go 36), 1.02x the tokens |
| [other descriptions and syntaxes](#can-the-description-make-it-cheaper) | 30 each | none clearly cheaper, except Python's layout (1.35x) |
| [web services, with equal reference sheets](web/README.md#the-strong-comparison-rivals-with-their-own-sheet) | 24 per tool | a tie with Django; cheaper than SQLModel and Go |
| [attacks on services in Go and Python](web/README.md) | 48 | no classic holes; errors on malformed input |

## How far to trust this

- The language was designed by Claude, and Claude wrote the tasks, the tests and the rivals' reference sheets. "Unseen" means: written by a separate agent that was told not to look at the language, and not read by the designer before the run.
- For each final run the compiler and the description were frozen by checksum beforehand, and the run was made once. The files have been renamed since, so this can't be checked from the repository. What can be checked: the exact description the model got is in `config.json` of every algorithm run, and all replies are in `results`.
- One model, small programs, three samples per task. The intervals are 95%.
- During the runs the language had a working name. In the results and in `variants` that word was replaced by "Zepto" afterwards; nothing else in the prompts, replies and numbers was changed by this. The compiler has changed since the runs: it is faster, and accepts a few more spellings.
- Local paths and request numbers were removed from the raw results. Compiled programs and caches were left out.

## Algorithm tasks

Haiku 5.5, the 16 langbench tasks, 3 samples each, same settings as the main langbench run. The compiler and the spec were frozen before the run, and it was run once. Since then only spellings and the formatter have changed; the programs from that run give the same results with the current compiler. The exact spec the model saw is in the run's `config.json`.

| language | first try | 95% interval | solved in 3 | output tokens vs Go |
|---|---|---|---|---|
| Python | 48/48 | 93-100% | 48 | 0.80x |
| Go | 48/48 | 93-100% | 48 | 1.00x |
| C++ | 47/48 | 89-100% | 48 | 1.24x |
| Rust | 43/48 | 78-95% | 48 | 1.35x |
| **Zepto** | **44/48** | **80-97%** | **48** | **1.48x** |
| C | 43/48 | 78-95% | 47 | 1.85x |
| Zig 0.17 | 8/48 | 9-30% | 45 | 2.76x |

- 3 of the 4 misses are the mini interpreter task, where all three first replies hit the 64,000-token cap. The fourth is a stray line the compiler rejected.
- The programs are about as long as in Go. The extra tokens are reasoning: the model works more carefully in a language it doesn't know.
- The language was tuned on 10 other tasks. Its designer (Claude) had seen the 16 benchmark tasks, so this is not a blind test. An early example in the spec was a word count, close to one of the 16, and was replaced before the run.

## Unseen tasks

The 16 tasks above were known to the designer, so the final check used 12 new ones, written by a separate agent that was told not to look at Zepto. The designer saw only their names. Compiler and spec were frozen, and each language was run once: Haiku 5.5, 3 samples per task.

| | Zepto | Go |
|---|---|---|
| first try | 25/36 (53-82%) | 29/36 (65-90%) |
| solved in 3 | 35/36 | 36/36 |
| first replies cut off at 64,000 tokens | 9 | 3 |
| wrong answers on the first try | 2 | 4 |
| compile errors, all attempts | 0 | 0 |

- These tasks are longer than the first set: on three of them Go also needs about 62,000 tokens per reply. All nine cut-off Zepto replies are on those three.
- On the other nine tasks Zepto got 25 of 27 right on the first try and Go 23 of 27, with 1.26x the tokens of Go. Over all tasks the ratio is 1.19x, but that understates it, because replies that were cut off can't get longer.
- So the cost of an unfamiliar language is not wrong code. It is more reasoning, which runs into the limit on long programs.
- In the one unsolved sample the model forgot an `i += 1`. It could not find the mistake and blamed the language instead: it rewrote string slices, `ord` and `min` by hand, which were fine.

## Changing existing programs

Writing from scratch is the hard case for an unknown language. So Haiku also got 72 working programs that it had written earlier (12 tasks, 36 programs per language, 250-1,200 lines), each with a change request of about 250 words, and had to reply with the whole changed program. `edit.py` runs it, and the change requests were written by a separate agent that didn't look at Zepto.

| | Zepto | Go |
|---|---|---|
| first try | 35/36 (86-100%) | 36/36 (90-100%) |
| solved in 3 | 36/36 | 36/36 |
| output tokens of the first replies, vs Go | 1.02x (0.96-1.07) | 1.00x |

- **The extra cost of the unfamiliar language is gone** once there is a program to look at. The experiment can't say whether that is because of the code in the prompt or because the job is smaller.
- The one miss is a list of function declarations without bodies, as in C. The compiler rejected it.
- The requests were too easy to tell the languages apart by correctness.
- The hope was that exhaustive `match` would catch forgotten cases. That was not tested: only 2 of the 36 starting programs use `enum`. Haiku encodes variants as ints and strings, as it does in Go.

## Can the description make it cheaper?

Output tokens of Haiku's first replies on the 10 development tasks, relative to its Go programs on the same tasks (3 samples per task, 95% intervals from resampling replies; Go has 2).

| what the model got | tokens vs Go |
|---|---|
| `SPEC.md`: full rules, one example | 1.48x (1.40-1.57) |
| short rules, one example | 1.76x (1.66-1.86) |
| short rules, four examples | 1.79x (1.72-1.86) |
| full rules plus 57 checked examples | 1.56x (1.49-1.63) |
| full rules plus "write it once, don't re-check the syntax" | 1.48x (1.41-1.55), 21 of 30 samples |
| full rules for the same language with Python's layout and keywords | 1.35x (1.29-1.42) |
| a strict subset of Python, described only by its differences | 1.41x (1.35-1.48) |
| for comparison: plain Python, no sheet | 0.85x (0.80-0.89) |

Shorter rules cost more, not less: the model spends tokens on what the spec leaves open. The two variants with Python syntax measure tokens only. No compiler for them exists, so nothing is known about correctness. All 30 programs of the strict variant parse as valid Python, and they still cost far more than plain Python: the syntax is not what makes an unfamiliar language expensive. The variants are in `variants/`.

## Web services

In [web/README.md](web/README.md): security of AI-written services, the comparison with Go, FastAPI, Django and SQLModel, and the speed.

## What is where

| | |
|---|---|
| `tasks/dev-tasks`, `exam-tasks`, `edit-tasks` | algorithm tasks with tests; the 16 of the first table are in [langbench](https://github.com/muskhnv/langbench) |
| `tasks/edit-bases` | the programs to be changed |
| `tasks/web-tasks`, `web-exam`, `web-exam2` | services with functional tests and attacks |
| `results/<date>-<label>` | one folder per run: settings, every attempt, every reply |
| `variants` | the descriptions tried |
| `web/sheets` | the reference sheets of the other tools |
| `bench.py`, `edit.py`, `web/run.py` | run an experiment |
| `compare.py`, `tokens.py`, `edit_report.py`, `web/report.py`, `web/strong.py` | the tables above from the raw results |
| `rejudge.py`, `web/rejudge.py` | test collected programs again with the current compiler |

## The tables from the raw results

Needs only Python, and langbench next to this folder for the first one:

```
python3 compare.py results/20261219-131031-main ../langbench/results/20261219-055743-full
python3 edit_report.py results/*-edit
python3 web/strong.py results/*-web-strong-a results/*-web-strong-b
```

## Running it again

Needs Docker, access to the Claude API (`ant auth login` or `ANTHROPIC_API_KEY`) and `pip install anthropic`. The eight services with four tools cost about $2.50. `bench.py` and `edit.py` also need a langbench that has the `--notes` option.

```
git clone https://github.com/zeptolang/zepto
git clone https://github.com/zeptolang/zepto-bench
git clone https://github.com/muskhnv/langbench
docker build -t langbench-toolchains:2026.12 langbench/docker
cd zepto-bench && ./image.sh
python3 web/run.py --services web-exam2 --langs zepto,django --samples 3 --label mine --image langbench-web-strong
```

MIT license.
