---
title: Road map
tags: hard, graphs, shortest-path, priority-queue, errors, sorting
time_limit: 5
---
Maintain a map of towns and roads and answer questions about it.

Town names are 1 to 12 characters from `A-Z a-z 0-9`, case-sensitive. Names are always compared in byte order (so `10` < `9` < `B` < `a`). A road connects two different towns, can be used in both directions, has a length (an integer from 1 to 10^15) and may be a *toll road*. There is at most one road between two towns. A road can be closed for some time; a closed road still exists but cannot be used, and all the questions below ignore it.

## Commands

The input has one command per line, with tokens separated by single spaces. All commands are well-formed. There are at most 4000 towns and 12 000 commands. A command with an error prints one line with the error and does nothing else.

Commands that change the map print nothing if they succeed:

- `town A`: adds a town without roads. Error if it is already known: `error: town A exists`.
- `road A B LEN` or `road A B LEN toll`: adds an open road. Towns that are not known yet are added. Errors, checked in this order: `error: same town` if A and B are equal (A is not added); `error: road A B exists` if there is a road between A and B, open or closed.
- `remove A B`: removes the road, open or closed. The towns stay.
- `close A B`: closes the road. `open A B`: opens it again.

`remove`, `close` and `open` print `error: no road A B` if there is no such road (also if a town is not known). Otherwise `close` prints `error: road A B is closed` if it is closed already, and `open` prints `error: road A B is open` if it is open. In all these messages A and B are printed in the order of the command.

Questions:

- `route A B` or `route A B K`: the shortest route from A to B; with K (an integer from 0 to 10) only routes with at most K toll roads are allowed. Print `LENGTH: A > ... > B` with the total length and all the towns on the route. If several allowed routes have the smallest length, choose among them like this: compare their lists of towns from the start, and at the first town where they differ take the one with the smaller name. If A and B are equal, the answer is `0: A`. If there is no allowed route, print `no route`.
- `near A D`: all other towns whose shortest distance from A (with any number of toll roads) is at most D (an integer from 0 to 10^18), ordered by distance, then name. Print them in one line as `NAME=DISTANCE`, separated by spaces, or `none`.
- `regions`: a region is a maximal set of towns that can reach each other. Print `regions R:` followed by `SIZE/NAME` for each of the R regions, each preceded by a space, where SIZE is the number of its towns and NAME its smallest town name; larger regions come first, regions of equal size are ordered by NAME. If there are no towns, print `regions 0:`.
- `critical`: all critical roads: open roads whose closing would increase the number of regions. Print each as `A-B`, where A is the smaller name of the two, ordered by A, then by B, all in one line separated by spaces, or `none`.
- `network`: choose open roads with the smallest possible total length such that the regions stay the same when all the other open roads are closed. Print `network N LENGTH` with the number of chosen roads and their total length.

`route` and `near` print `error: unknown town X` if a town is not known; if both towns of `route` are unknown, X is the first one.

Route lengths, distances and the total length in `network` are always less than 2^63.

### Example input
```text
road Oslo Bergen 460
road Oslo Hamar 120 toll
road Hamar Bergen 340
road Oslo Voss 350
road Voss Bergen 110 toll
town Svalbard
route Oslo Bergen
route Oslo Bergen 0
close Oslo Bergen
route Bergen Oslo 1
route Bergen Oslo 0
near Voss 400
road Hamar Lom 200
critical
regions
network
open Bergen Oslo
open Bergen Oslo
remove Lom Voss
route Oslo Svalbard
```

### Example output
```text
460: Oslo > Bergen
460: Oslo > Bergen
460: Bergen > Hamar > Oslo
no route
Bergen=110 Oslo=350
Hamar-Lom
regions 2: 5/Bergen 1/Svalbard
network 4 770
error: road Bergen Oslo is open
error: no road Lom Voss
no route
```
