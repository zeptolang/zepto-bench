# Processes as generators that yield what they need; all bookkeeping in dictionaries keyed by process number.
import sys

src = [l.split() for l in sys.stdin.read().splitlines() if l.strip()]
C, Q = int(src[0][1]), int(src[0][3])
names, arrive, prio, code = [], [], [], []
for w in src[1:]:
    if w[0] == "proc":
        names.append(w[1])
        arrive.append(int(w[2]))
        prio.append(int(w[3]))
        code.append([])
    else:
        code[-1].append(w)
N = len(names)
num = {n: i for i, n in enumerate(names)}
now = 0
ended = {}            # number -> time
held = [[] for _ in range(N)]
holder = {}
queue = {}            # lock -> numbers of blocked processes, oldest first
waits_for = {}        # number -> lock
join = {}             # number -> number waited for
ready = {}            # number -> ticket
ticket = [0] * N
counter = 0
wake_at = {i: arrive[i] for i in range(N)}
on = [None] * C
got_at = [0] * C      # when the process on the core got it
until = [None] * C    # when the current run would be complete
left = [0] * N
last = [None] * N
hist = [[] for _ in range(N)]   # (time, state)
uses = [0] * N
usage = [0] * C
eff = list(prio)


def recompute():
    """effective priorities as a fixed point along the edges waiter -> holder"""
    eff[:] = prio
    again = True
    while again:
        again = False
        for w, m in waits_for.items():
            h = holder.get(m)
            if h is not None and eff[h] < eff[w]:
                eff[h] = eff[w]
                again = True


def log(i, st):
    hist[i].append((now, st))


def make_ready(i):
    global counter
    counter += 1
    ticket[i] = counter
    ready[i] = counter
    log(i, "R")


def free(i, m):
    held[i].remove(m)
    del holder[m]
    q = queue.get(m)
    if q:
        recompute()
        top = max(eff[x] for x in q)
        w = [x for x in q if eff[x] == top][0]
        q.remove(w)
        del waits_for[w]
        holder[m] = w
        held[w].append(m)
        make_ready(w)
    recompute()


def program(i):
    """yields ('run', n) or 'block'; returns 'ended' / 'killed'"""
    for w in code[i]:
        op, a = w[0], w[-1]
        if op == "run":
            yield int(a)
        elif op == "sleep":
            wake_at[i] = now + int(a)
            yield None
        elif op == "say":
            print(f"{now} {names[i]}: {a}")
        elif op == "prio":
            prio[i] = int(a)
            recompute()
        elif op == "lock":
            if holder.get(a) == i:
                return "killed"
            if a in holder:
                queue.setdefault(a, []).append(i)
                waits_for[i] = a
                recompute()
                yield None
            else:
                holder[a] = i
                held[i].append(a)
        elif op == "unlock":
            if holder.get(a, -1) != i:
                return "killed"
            free(i, a)
        elif op == "wait":
            j = num[a]
            if j == i:
                return "killed"
            if j not in ended:
                join[i] = j
                yield None
        elif op == "yield":
            yield "again"
        elif op == "kill":
            j = num[a]
            if j == i:
                return "killed"
            if j not in ended:
                destroy(j)
    return "ended"


progs = [program(i) for i in range(N)]


def leave(k):
    i = on[k]
    usage[k] += now - got_at[k]
    on[k] = None
    until[k] = None
    return i


def die(i, how):
    """the process has no core any more"""
    print(f"{now} {names[i]} {how}")
    ended[i] = now
    log(i, "E")
    for m in list(held[i]):
        free(i, m)
    for j in sorted(j for j in join if join[j] == i):
        del join[j]
        make_ready(j)


def destroy(i):
    if i in on:
        leave(on.index(i))
    for table in (ready, wake_at, join):
        table.pop(i, None)
    if i in waits_for:
        queue[waits_for.pop(i)].remove(i)
        recompute()
    die(i, "killed")


def go(k):
    i = on[k]
    try:
        n = next(progs[i])
    except StopIteration as e:
        leave(k)
        return die(i, e.value)
    if n == "again":
        leave(k)
        make_ready(i)
    elif n is None:
        leave(k)
        log(i, "B")
    else:
        until[k] = now + n


while True:
    for k in range(C):
        if on[k] is None:
            continue
        if until[k] == now:
            go(k)
        if on[k] is not None and now - got_at[k] >= Q:
            rest = until[k] - now
            i = leave(k)
            left[i] = rest
            make_ready(i)
    for i in sorted(i for i in wake_at if wake_at[i] == now):
        del wake_at[i]
        make_ready(i)
    while ready:
        top = max(eff[i] for i in ready)
        p = min((i for i in ready if eff[i] == top), key=ready.get)
        idle = [k for k in range(C) if on[k] is None]
        if last[p] in idle:
            k = last[p]
        elif idle:
            k = idle[0]
        else:
            worst = min(eff[i] for i in on)
            if worst >= top:
                break
            k = max(k for k in range(C) if eff[on[k]] == worst)
            rest = until[k] - now
            v = leave(k)
            left[v] = rest
            ready[v] = ticket[v]
            log(v, "R")
        del ready[p]
        on[k], last[p], got_at[k] = p, k, now
        uses[p] += 1
        log(p, "C")
        if left[p]:
            until[k] = now + left[p]
            left[p] = 0
        else:
            go(k)
    nxt = list(wake_at.values())
    for k in range(C):
        if on[k] is not None:
            nxt.append(min(until[k], got_at[k] + Q))
    if not nxt:
        break
    now = min(nxt)
if len(ended) < N:
    print(now, "deadlock")
for i in range(N):
    tot = {"R": 0, "C": 0, "B": 0, "E": 0}
    for (a, s), (b, _) in zip(hist[i], hist[i][1:] + [(now, "")]):
        tot[s] += b - a
    print(names[i], ended.get(i, "-"), tot["C"], tot["R"], tot["B"], uses[i])
for k in range(C):
    print("core", k, usage[k])
