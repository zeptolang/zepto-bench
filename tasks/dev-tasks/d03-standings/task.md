---
title: Contest standings
tags: easy, hashing, sets, sorting, strings
time_limit: 5
---
Compute the standings of a programming contest from its submission log.

## Input

The first line contains the integer `n` (0 ≤ n ≤ 30 000). Then `n` lines follow, one submission each:

```
time team problem verdict
```

`time` is an integer number of minutes from 0 to 100000, `team` is 1 to 20 characters from `A-Z a-z 0-9 _`, `problem` is 1 to 4 characters from `A-Z 0-9`, and `verdict` is `OK`, `WA` or `CE`. The fields are separated by single spaces. Team names are case-sensitive.

The log is **not** sorted. Submissions are judged in order of time; submissions with equal times are judged in the order in which they appear in the input.

## Rules

- A `CE` submission never counts as an attempt. It only makes its team (and its problem) appear in the output.
- A team solves a problem with its first `OK` on it. Every later submission of that team on that problem is ignored.
- The penalty of a solved problem is the time of that `OK` plus 20 for every `WA` of the team on this problem judged before it. Unsolved problems have no penalty. A team's penalty is the sum over its solved problems.
- A team's *last time* is the time of its latest solving submission (0 if it solved nothing).

Teams are ordered by number of solved problems (descending), then penalty (ascending), then last time (ascending), then name (ascending, byte order). Teams that are equal in the first three values share the same rank; the rank of a team is 1 plus the number of teams that are strictly better in the first three values (so ranks go 1, 2, 2, 4).

## Output

First, one line for every team that appears in the log, in standings order:

```
rank team solved penalty details
```

`details` describes every problem on which the team has at least one counted attempt, ordered by problem name (ascending, byte order), joined with `,`. A problem solved with no `WA` before is written `X:+`, a problem solved after `k ≥ 1` `WA`s is written `X:+k`, and a problem with `k` `WA`s that was not solved is written `X:-k`, where `X` is the problem name. If there is no such problem, `details` is `-`.

Then a line `==`.

Then one line for every problem that appears in the log, ordered by name (ascending, byte order):

```
problem solvers tried first
```

`solvers` is the number of teams that solved it, `tried` is the number of teams with at least one counted attempt on it, and `first` is the team whose solving submission on this problem was judged first, or `-` if nobody solved it.

### Example input
```text
9
50 red A OK
10 red A WA
30 blue B OK
70 blue A CE
40 blue A OK
45 blue A WA
20 green A CE
60 red B WA
61 red B WA
```

### Example output
```text
1 blue 2 70 A:+,B:+
2 red 1 70 A:+1,B:-2
3 green 0 0 -
==
A 2 2 blue
B 1 2 blue
```
