---
title: Rate limiter
tags: easy, queues, hashing, simulation, integers
time_limit: 5
---
Simulate the rate limiter of a web service: every client may make only a limited number of requests in any period of a given length.

## Input

The input is ASCII. The first line contains three integers `LIMIT WINDOW PENALTY` (1 ≤ LIMIT ≤ 1000, 1 ≤ WINDOW ≤ 10^15, 0 ≤ PENALTY ≤ 10^15). Every other line is one request: `TIME CLIENT COST`, separated by single spaces. TIME is an integer from 0 to 10^15; the times never decrease from one line to the next, but can be equal. CLIENT is a name of 1 to 16 characters from `A-Z a-z 0-9 _`, case-sensitive. COST is an integer from 1 to 1000. There are at most 50 000 requests, possibly none.

## Rules

Clients do not affect each other. A client is not banned at the start. A request of a client at time `t` is handled like this:

1. If the client is banned until a time `B` and `t < B`, the request is refused: print `banned B`.
2. Otherwise let `used` be the sum of the costs of all accepted requests of this client with a time `s` such that `t - WINDOW < s ≤ t`. If `used + COST ≤ LIMIT`, the request is accepted: print `ok R`, where `R` is `LIMIT - used - COST`.
3. Otherwise, if `COST > LIMIT`, the request is refused: print `too big`. The client is not banned.
4. Otherwise the request is refused and the client is banned until the time `B = max(t + PENALTY, e)`, where `e` is the earliest time at which a request with the same cost would fit into the limit if the client made no other requests from now on. Print `limit B`.

## Output

One line for every request as described above. Then one line for every client that made at least one request, ordered by name (byte order): `NAME A/N C`, where `A` is the number of accepted requests, `N` the number of all requests and `C` the total cost of the accepted requests.

### Example input
```text
5 10 3
0 ann 2
4 ann 2
4 Bob 6
5 ann 2
9 ann 1
10 ann 3
11 ann 3
12 ann 1
20 Bob 5
20 Bob 1
```

### Example output
```text
ok 3
ok 1
too big
limit 10
banned 10
ok 0
limit 20
banned 20
ok 0
limit 30
Bob 1/3 5
ann 3/7 7
```

In the example, `ann` has used 4 at time 5, so a request with cost 2 does not fit. The request from time 0 leaves the window at time 10, which is later than 5 + 3. At time 11 the window contains 2 from time 4 and 3 from time 10. A request with cost 3 would still not fit after the first of them has left, so it has to wait until the second one leaves at time 20.
