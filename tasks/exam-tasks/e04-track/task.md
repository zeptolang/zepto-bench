---
title: Track log
tags: easy, floats, geometry, binary-search, formatting
time_limit: 5
---
Answer questions about the recorded track of a vehicle on a flat map.

## Input

The first line contains the number of points `n` (2 ≤ n ≤ 20 000). Then `n` lines follow with `T X Y`: at time T (an integer number of seconds, 0 ≤ T ≤ 10^9) the vehicle was at the position (X, Y), in metres. X and Y are decimal numbers with an optional `-`, 1 to 6 digits and optionally a `.` with one or two more digits. Every T is greater than the T before it. Between two neighbouring points the vehicle moves along a straight line with constant speed. Two neighbouring points can have the same position.

The next line contains the number of questions `q` (0 ≤ q ≤ 20 000). Then `q` lines follow with one question each. The numbers in them have the same form as X and Y, except that T, T1 and T2 are integers from 0 to 10^9.

- `at T`: the position at time T. Print it as `X Y`. Print `outside` if T is before the first point or after the last one.
- `travel T1 T2`: the length of the path travelled from time T1 to time T2. Always T1 ≤ T2. Before the first point and after the last one the vehicle does not move.
- `after D`: the time at which the vehicle has travelled exactly the distance D (D ≥ 0) since the first point; if there are several such times, the earliest one. Print `never` if the whole path is shorter than D. (In the tests D is 0 or differs from the length of the whole path and from the distance to every point by at least 0.0001.)
- `near X Y`: the smallest distance between (X, Y) and any position on the track (not only the recorded points). There are at most 50 such questions.
- `speed`: the average speed over the whole track in metres per second, that is the length of the whole path divided by the time between the first and the last point. 

## Output

One line per question. Print all numbers rounded to the nearest number with exactly 3 digits after the decimal point. A number that rounds to zero is printed as `0.000`, never as `-0.000`. Double precision is enough: in the tests no exact result is closer than 10^-6 to a number where the rounding changes, and the whole path is not longer than 10^6 metres.

### Example input
```text
4
100 0 0
110 30 40
130 30 40
150 -30.5 40
8
at 103
at 140
at 99
travel 0 135
travel 103 140
after 60.5
near 10 45.25
speed
```

### Example output
```text
9.000 12.000
-0.250 40.000
outside
65.125
65.250
133.471
5.250
2.210
```
