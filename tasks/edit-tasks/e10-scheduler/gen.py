import random


def make(r, cores, q, n, steps, unit, locks=3, spread=20, prios=5, messy=0.1, cpu=0.45, waits=True, kills=0, yields=0):
    out = [f"cores {cores} quantum {q}"]
    names = [f"{r.choice(['job', 'p', 'Net', 'io_'])}{i}" for i in range(n)]
    for i in range(n):
        out.append(f"proc {names[i]} {r.randint(0, spread) * unit} {r.randrange(prios)}")
        held = []
        for _ in range(r.randint(0, steps)):
            if kills and r.random() < kills:
                out.append("kill " + names[r.randrange(n)])
                continue
            if yields and r.random() < yields:
                out.append("yield")
                continue
            k = r.random()
            if k < cpu:
                out.append(f"run {r.randint(1, 12) * unit}")
            elif k < cpu + 0.1:
                out.append(f"sleep {r.randint(1, 15) * unit}")
            elif k < cpu + 0.33 and locks:
                if held and r.random() < 0.6:
                    m = held.pop(r.randrange(len(held)))
                    out.append(f"unlock {m}")
                else:
                    # ordered locking avoids most deadlocks
                    free = [m for m in range(locks) if not held or r.random() < messy or f"m{m}" > max(held)]
                    if r.random() > messy:
                        free = [m for m in free if f"m{m}" not in held]
                    if free:
                        m = f"m{r.choice(free)}"
                        out.append(f"lock {m}")
                        held.append(m)
            elif k < cpu + 0.4:
                out.append(f"prio {r.randrange(prios)}")
            elif k < cpu + 0.5:
                out.append("say " + r.choice(["hi", "step", "a:b", "100%"]))
            elif waits and k < cpu + 0.53 and (i or r.random() < messy):
                out.append("wait " + names[r.randrange(max(1, i)) if r.random() > messy else r.randrange(n)])
            elif r.random() < messy * 0.2:
                out.append(f"unlock m{r.randrange(max(1, locks))}")
        for m in held:
            if r.random() < 0.8:
                out.append(f"unlock {m}")
    return "\n".join(out) + "\n"


def old_cases() -> list[str]:
    r = random.Random(7110)
    cs = [
        "cores 2 quantum 5\nproc nop 0 0\n",
        "cores 1 quantum 3\nproc a 5 1\nproc b 5 1\nrun 3\nrun 3\nrun 1\nproc c 0 1\nrun 7\nsay c\nproc d 5 1\nsay d\nprio 9\nrun 4\nsay d2\nprio 0\nsay d3\nrun 1\n",
        # two processes that need each other's locks, and one that waits for one of them
        "cores 2 quantum 100\nproc a 0 1\nlock x\nrun 5\nlock y\nproc b 1 2\nlock y\nrun 10\nlock x\nproc c 2 3\nwait a\nsay never\nproc d 3 3\nrun 2\nlock z\n",
        # all ways to be killed; locks of dead processes
        "cores 3 quantum 10\nproc a 0 1\nlock x\nlock y\nrun 3\nlock x\nsay no\nproc b 1 1\nlock y\nsay y\nunlock x\nproc c 1 1\nlock x\nsay x\nwait c\nproc d 1 2\nlock y\nsay y2\nunlock y\nunlock y\nproc e 1 0\nwait d\nwait a\nsay end\n",
        # inheritance through a chain, and the end of it
        "cores 1 quantum 1000\nproc p1 0 1\nlock a\nrun 10\nunlock a\nrun 10\nproc p2 2 2\nlock b\nlock a\nrun 10\nunlock a\nrun 5\nunlock b\nrun 5\nproc p4 4 4\nrun 20\nproc p5 5 5\nlock b\nrun 1\nunlock b\nrun 1\nproc p3 5 3\nrun 100\nproc p0 6 0\nlock b\nsay p0\n",
        # the core used last, preemption of the largest core number, tickets kept by preempted processes
        "cores 3 quantum 4\nproc a 0 1\nrun 9\nsleep 2\nrun 3\nproc b 0 1\nrun 5\nsleep 1\nrun 3\nproc c 0 1\nrun 12\nproc d 1 1\nrun 6\nproc e 2 7\nrun 1\nsleep 1\nrun 1\nsleep 1\nrun 9\nproc f 3 8\nrun 2\nproc g 3 1\nrun 1\n",
        "cores 4 quantum 1000000000000\nproc big 0 99\nrun 1000000000000\nrun 999999999999\nsleep 1000000000000\nrun 1\nproc other 999999999999 0\nlock L\nsleep 1000000000000\nunlock L\nproc third 1000000000000 5\nlock L\nrun 1000000000000\nwait big\n",
    ]
    cs.append(make(r, 1, 4, 5, 10, 1))
    cs.append(make(r, 2, 7, 10, 14, 1))
    cs.append(make(r, 2, 10, 14, 20, 2, locks=5, messy=0.0))
    cs.append(make(r, 3, 5 * 10**8, 25, 25, 10**8, locks=6, messy=0.02, waits=False))
    cs.append(make(r, 1, 3, 40, 20, 1, locks=4, messy=0.0, prios=3))
    cs.append(make(r, 8, 6, 120, 40, 1, locks=12, messy=0.0, spread=300, prios=100))
    cs.append(make(r, 4, 2, 100, 60, 3, locks=0, spread=200, prios=4, cpu=0.6))
    cs.append(make(r, 16, 20, 300, 45, 2, locks=40, messy=0.001, spread=1200, prios=10, cpu=0.35))
    return cs


def fuzz(r):
    return make(r, r.choice([1, 1, 2, 3, 5]), r.choice([1, 3, 5, 12]), r.randint(2, 14), r.choice([4, 10, 20]), 1, r.randint(0, 5), r.choice([0, 5, 20]), r.choice([2, 5]), r.choice([0, 0.1, 0.3]),
                r.choice([0.2, 0.45]), kills=r.choice([0, 0.03, 0.08]), yields=r.choice([0, 0.05, 0.2]))


def cases() -> list[str]:
    r = random.Random(8110)
    old = old_cases()
    cs = [old[1], old[3], old[4], old[8], old[11]]
    cs += [
        # yield: alone, with equals, with a higher priority, at the end of a slice, before and after a run
        "cores 1 quantum 4\nproc a 0 1\nsay a1\nyield\nsay a2\nrun 4\nyield\nsay a3\nproc b 0 1\nsay b1\nrun 2\nyield\nsay b2\nrun 2\nproc c 2 3\nyield\nyield\nsay c\nrun 1\nyield\nproc d 6 0\nyield\nsay d\n",
        "cores 2 quantum 3\nproc a 0 1\nrun 1\nyield\nrun 3\nyield\nsay a\nrun 2\nproc b 0 1\nrun 1\nyield\nrun 1\nsay b\nproc c 0 1\nlock m\nyield\nrun 2\nunlock m\nyield\nproc d 1 2\nlock m\nyield\nrun 5\n",
        # every state: ready, running on a lower and on a higher core, sleeping, waiting for a lock and for an end, not arrived, ended
        "cores 3 quantum 100\nproc low 0 5\nrun 5\nsay no\nproc k 0 5\nrun 5\nkill low\nkill high\nkill rdy\nkill slp\nkill lck\nkill jn\nkill future\nkill low\nkill k\nsay no\nproc high 0 5\nlock m\nrun 5\nsay no\nproc rdy 0 1\nrun 1\nproc slp 0 9\nsleep 50\nsay no\nproc lck 0 9\nsleep 1\nlock m\nsay no\nproc jn 0 9\nwait last\nsay no\nproc future 1000 1\nsay no\nproc last 7 1\nwait future\nsay end\nlock m\nrun 2\nkill jn\n",
        # locks of a killed process go on; a killed waiter does not get the lock and lends no priority any more
        "cores 1 quantum 50\nproc h 0 1\nlock a\nlock b\nrun 10\nunlock a\nrun 5\nunlock b\nproc w9 1 9\nlock a\nsay got\nproc w3 2 3\nlock a\nsay w3\nrun 1\nproc mid 3 5\nrun 20\nproc killer 4 10\nkill w9\nsleep 3\nsay awake\nkill h\nsleep 30\nlock b\nsay b\n",
        # deadlock solved by a kill, a new deadlock caused by it, time of the deadlock
        "cores 2 quantum 100\nproc a 0 1\nlock x\nrun 2\nlock y\nsay a\nunlock x\nproc b 0 1\nlock y\nrun 2\nlock x\nsay b\nproc c 0 1\nwait z\nproc d 3 1\nsleep 6\nkill b\nkill z\nproc z 500 1\nsay z\nproc e 1 1\nwait f\nproc f 2 1\nlock q\nwait g\nproc g 2 1\nlock q\nwait e\nproc i 4 2\nsleep 20\nkill j\nproc j 900 1\nrun 4\n",
    ]
    cs.append(make(r, 1, 4, 8, 14, 1, kills=0.04, yields=0.15))
    cs.append(make(r, 3, 5, 25, 20, 2, locks=5, kills=0.02, yields=0.1))
    cs.append(make(r, 2, 10**9, 30, 25, 10**8, locks=4, kills=0.015, yields=0.05, messy=0.02))
    cs.append(make(r, 8, 6, 120, 40, 1, locks=12, messy=0.0, spread=300, prios=100, kills=0.004, yields=0.1))
    cs.append(make(r, 16, 20, 300, 40, 2, locks=40, messy=0.001, spread=1200, prios=10, cpu=0.35, kills=0.002, yields=0.03))
    return cs
