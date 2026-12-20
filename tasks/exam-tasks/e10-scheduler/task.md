---
title: Process scheduler
tags: hard, simulation, priority-queue, state, integers
time_limit: 5
---
Simulate how an operating system runs processes on several processor cores, with priorities, time slices and locks.

## Input

The input is ASCII. The first line is `cores C quantum Q` (1 ≤ C ≤ 16, 1 ≤ Q ≤ 10^12). Then come 1 to 300 processes. Each begins with a line `proc NAME ARRIVAL PRIORITY`: a name of 1 to 12 characters from `A-Z a-z 0-9 _` (all names are different), the time at which the process arrives (0 to 10^12), and its priority (0 to 99, larger numbers are more important). The lines after it, up to the next `proc` line or the end of the input, are its instructions, one per line, possibly none:

- `run N`: computes for N units of time (1 ≤ N ≤ 10^12);
- `sleep N`: sleeps for N units of time (1 ≤ N ≤ 10^12);
- `lock M` and `unlock M`: acquires and releases the lock M (a name like those of processes);
- `wait NAME`: waits until the process NAME has ended (NAME is always the name of a process in the input);
- `prio N`: changes the priority of the process to N (0 to 99);
- `say WORD`: prints a message (WORD has 1 to 20 characters other than spaces).

Processes have numbers according to their order in the input. All input is well-formed. In the tests processes get a core at most 50 000 times in total, and no time is greater than 10^15.

## States

A process that has arrived and not ended is *ready* (it could use a core but has none), *running* (it has a core) or *blocked* (it sleeps, or waits for a lock or for the end of a process). Only a running process executes instructions. All instructions except `run` take no time.

Whenever a process becomes ready, it gets a *ticket*: the first ticket is 1, the next one 2, and so on. The only exception is a process that loses its core to a more important one: it keeps the ticket that it has.

The *effective priority* of a process is the largest of its own priority and the priorities of all processes that directly or indirectly wait for a lock it holds. (P waits directly for a lock held by R if P is blocked at `lock M` and R holds M. P waits indirectly for a lock held by R if P waits directly for a lock held by a process that waits, directly or indirectly, for a lock held by R.) It changes immediately whenever one of these things changes. `wait` has no influence on it.

## Executing instructions

A process that gets a core, or ends a `run`, executes its next instructions one after the other until one of these things happens:

- `run N`: the process computes on its core. After N units of time of computing the instruction is complete. If the process loses the core before that, it continues with the rest when it gets a core again.
- `sleep N` at time `t`: the process is blocked and gives up the core. At the time `t + N` it becomes ready; the instruction is then complete.
- `lock M`: if nobody holds the lock, the process holds it now and goes on. If the process holds it itself, the process is killed. Otherwise it is blocked and gives up the core.
- `unlock M`: if the process does not hold M, it is killed. Otherwise the lock is released, and the process goes on. If other processes are blocked at `lock M`, the one with the highest effective priority at this moment, when nobody holds the lock (of several, the one that was blocked first), holds the lock immediately and becomes ready; its `lock` instruction is complete.
- `wait NAME`: if that process has already ended, the process goes on. If it is the process itself, the process is killed. Otherwise it is blocked and gives up the core.
- There are no more instructions: the process ends.

`prio` and `say` never stop this sequence. A process also ends when it is killed. When a process ends, it gives up its core; then all locks it still holds are released, in the order in which it acquired them, with the same effect as `unlock`; then all processes that wait for its end become ready, in the order of their numbers, with their `wait` instructions complete.

## Order of events

At every time `t`, beginning with 0, these three steps are done in this order:

1. For every core with a running process, in the order of the core numbers (from 0): if the process has just completed a `run`, it executes its next instructions. Then, if it still has the core and has had it for `Q` units of time without interruption, it loses the core and becomes ready (with a new ticket).
2. All processes that arrive at `t` and all processes whose `sleep` ends at `t` become ready, in the order of their numbers.
3. Cores are given to processes. As long as there are ready processes, take the one with the highest effective priority (of several, the one with the smallest ticket), called P.
   - If at least one core is idle, P gets a core: the one it had last, if that one is idle, otherwise the idle core with the smallest number.
   - If no core is idle, find the running process with the lowest effective priority (of several, the one on the core with the largest number). If its effective priority is lower than that of P, it loses its core and becomes ready, keeping its ticket, and P gets this core. Otherwise step 3 is finished.

   When P gets a core, it immediately executes instructions as described above (or continues with its interrupted `run`). Only then is the next P determined. So the same core can be given away several times at the same time `t`, also to the same process.

The simulation ends at the time when all processes have ended, or when all processes that have not ended wait for locks or for ends of processes, so that nothing can ever happen again (*deadlock*).

## Output

While simulating, print one line for each of these events, in the order in which they happen: `T NAME: WORD` for `say`, `T NAME ended` when a process ends normally, `T NAME killed` when it is killed; T is the time. In case of a deadlock, print `T deadlock` with the time of the last event (the time at which a process was the last to end or to become blocked).

Then print one line per process in the order of the input: `NAME END CPU READY BLOCKED CORES`, where END is the time when the process ended (or `-`), CPU, READY and BLOCKED are the total times it was running, ready and blocked (in case of a deadlock up to its time T), and CORES is how often it got a core. Finally print one line per core, `core K BUSY`: its number and the total time it was used.

### Example input
```text
cores 1 quantum 4
proc low 0 1
lock disk
run 6
unlock disk
say done
run 2
proc mid 2 5
run 5
proc high 3 9
lock disk
run 1
unlock disk
wait low
proc late 20 1
lock x
unlock y
```

### Example output
```text
7 low: done
12 mid ended
14 low ended
14 high ended
20 late killed
low 14 8 6 0 3
mid 12 5 5 0 2
high 14 1 0 10 3
late 20 0 0 0 1
core 0 14
```
