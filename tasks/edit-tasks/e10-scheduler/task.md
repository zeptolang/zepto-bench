---
title: Process scheduler, change request
tags: edit
time_limit: 5
---
# Change request: `kill` and `yield`

Two new instructions. Both take no time.

**`yield`**: the process gives up its core and becomes ready (with a new ticket); the instruction is then complete.

**`kill NAME`** (NAME is always the name of a process in the input):

- If that process has already ended, nothing happens and the process goes on.
- If it is the process itself, the process is killed, like by a wrong `lock`.
- Otherwise the process NAME is killed immediately, whatever its state, and the process that executes `kill` then goes on with its next instruction. Everything that happens when a process ends happens first: the line `T NAME killed` is printed, NAME gives up its core if it has one, its locks are released and the processes that wait for its end become ready.

A process that is killed while it is blocked no longer waits for anything, so it can neither get a lock nor influence an effective priority. If it was running, its core is idle until step 3 gives it away, and a `run` that it had just completed has no further effect. Its times up to this moment count as usual. A process can also be killed before it arrives: then it never arrives, END is the time of the kill, and its three times and CORES are 0.

Being killed counts as an end everywhere, also for the time printed with `deadlock`.

Everything not mentioned here stays as it is.

### Example input
```text
cores 1 quantum 10
proc boss 0 5
sleep 3
kill worker
say next
kill late
kill worker
proc worker 0 1
lock m
run 8
proc other 1 1
lock m
yield
say mine
wait late
proc twin 1 1
say twin
proc late 9 9
run 1
```

### Example output
```text
3 worker killed
3 boss: next
3 late killed
3 boss ended
3 twin: twin
3 twin ended
3 other: mine
3 other ended
boss 3 0 0 3 2
worker 3 3 0 0 1
other 3 0 2 0 2
twin 3 0 2 0 1
late 3 0 0 0 0
core 0 3
```
