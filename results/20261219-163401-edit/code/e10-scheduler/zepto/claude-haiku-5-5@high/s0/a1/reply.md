This adds `yield` (kind 7) and `kill NAME` (kind 8) to the existing simulator. Killing a blocked process also removes it from its lock's waiter list, and `finish` now skips `leave_core` for processes that hold no core.

```zepto
# Process scheduler simulation.
# Op kinds: 0 run, 1 sleep, 2 lock, 3 unlock, 4 wait, 5 prio, 6 say,
# 7 yield, 8 kill.
# Process states: 0 not arrived, 1 ready, 2 running, 3 sleeping,
# 4 blocked on lock, 5 blocked on wait, 6 ended.

struct Op { kind: int, arg: int = 0, word: str = "" }

struct Proc {
    name: str
    arrival: int
    prio: int
    ops: [Op] = []
    pc: int = 0
    state: int = 0
    since: int = 0
    ticket: int = 0
    in_run: bool = false
    run_rem: int = 0
    run_end: int = 0
    slice_start: int = 0
    wake: int = 0
    wait_for: int = -1
    lock_wait: int = -1
    core: int = -1
    last_core: int = -1
    held: [int] = []
    end_t: int = -1
    cpu: int = 0
    ready_t: int = 0
    blocked_t: int = 0
    cores_n: int = 0
}

struct Lock { holder: int = -1, waiters: [int] = [] }

struct Sim {
    procs: [Proc]
    locks: [Lock]
    cores: [int]
    core_since: [int]
    core_busy: [int]
    quantum: int
    ticket: int = 0
    last_event: int = 0
}

fn account(p: Proc, t: int) {
    let d = t - p.since
    if p.state == 1 {
        p.ready_t += d
    } elif p.state == 2 {
        p.cpu += d
    } elif p.state >= 3 and p.state <= 5 {
        p.blocked_t += d
    }
}

fn set_state(p: Proc, ns: int, t: int) {
    account(p, t)
    p.state = ns
    p.since = t
}

fn make_ready(s: Sim, pi: int, t: int) {
    s.ticket += 1
    s.procs[pi].ticket = s.ticket
    set_state(s.procs[pi], 1, t)
}

fn leave_core(s: Sim, pi: int, t: int) {
    let p = s.procs[pi]
    let c = p.core
    s.core_busy[c] += t - s.core_since[c]
    s.cores[c] = -1
    p.core = -1
}

fn remove_val(xs: [int], v: int) {
    for i in range(len(xs)) {
        if xs[i] == v {
            xs.pop(i)
            return
        }
    }
}

# Effective priority: own priority, maximised with the priorities of all
# processes that transitively wait for locks held by r.
fn eff(s: Sim, r: int) -> int {
    let best = s.procs[r].prio
    if len(s.procs[r].held) == 0 { return best }
    let queue = [r]
    let seen: {int} = set()
    seen.add(r)
    let qi = 0
    while qi < len(queue) {
        let x = queue[qi]
        qi += 1
        for m in s.procs[x].held {
            for w in s.locks[m].waiters {
                if not (w in seen) {
                    seen.add(w)
                    queue.append(w)
                    if s.procs[w].prio > best { best = s.procs[w].prio }
                }
            }
        }
    }
    return best
}

# Lock m is free: give it to the best waiter (highest effective priority,
# earliest blocked on ties).
fn handover(s: Sim, m: int, t: int) {
    let lk = s.locks[m]
    if len(lk.waiters) == 0 {
        lk.holder = -1
        return
    }
    let bi = 0
    let be = -1
    for i in range(len(lk.waiters)) {
        let e = eff(s, lk.waiters[i])
        if e > be {
            be = e
            bi = i
        }
    }
    let w = lk.waiters.pop(bi)
    lk.holder = w
    let wp = s.procs[w]
    wp.held.append(m)
    wp.lock_wait = -1
    wp.pc += 1
    make_ready(s, w, t)
}

fn finish(s: Sim, pi: int, killed: bool, t: int) {
    let p = s.procs[pi]
    if killed {
        print(f"{t} {p.name} killed")
    } else {
        print(f"{t} {p.name} ended")
    }
    if p.core != -1 { leave_core(s, pi, t) }
    if p.lock_wait != -1 {
        remove_val(s.locks[p.lock_wait].waiters, pi)
        p.lock_wait = -1
    }
    set_state(p, 6, t)
    p.end_t = t
    s.last_event = t
    let order = p.held
    p.held = []
    for m in order {
        s.locks[m].holder = -1
        handover(s, m, t)
    }
    for i in range(len(s.procs)) {
        let q = s.procs[i]
        if q.state == 5 and q.wait_for == pi {
            q.pc += 1
            q.wait_for = -1
            make_ready(s, i, t)
        }
    }
}

# Process pi holds a core and executes instructions until it blocks,
# starts a run, or ends.
fn exec(s: Sim, pi: int, t: int) {
    let p = s.procs[pi]
    while true {
        if p.pc >= len(p.ops) {
            finish(s, pi, false, t)
            return
        }
        let op = p.ops[p.pc]
        if op.kind == 0 {
            if not p.in_run {
                p.in_run = true
                p.run_rem = op.arg
            }
            p.run_end = t + p.run_rem
            return
        }
        if op.kind == 1 {
            p.pc += 1
            p.wake = t + op.arg
            leave_core(s, pi, t)
            set_state(p, 3, t)
            return
        }
        if op.kind == 2 {
            let lk = s.locks[op.arg]
            if lk.holder == pi {
                finish(s, pi, true, t)
                return
            }
            if lk.holder == -1 {
                lk.holder = pi
                p.held.append(op.arg)
                p.pc += 1
            } else {
                lk.waiters.append(pi)
                p.lock_wait = op.arg
                leave_core(s, pi, t)
                set_state(p, 4, t)
                s.last_event = t
                return
            }
        }
        if op.kind == 3 {
            if s.locks[op.arg].holder != pi {
                finish(s, pi, true, t)
                return
            }
            remove_val(p.held, op.arg)
            s.locks[op.arg].holder = -1
            handover(s, op.arg, t)
            p.pc += 1
        }
        if op.kind == 4 {
            let target = op.arg
            if target == pi {
                finish(s, pi, true, t)
                return
            }
            if s.procs[target].state == 6 {
                p.pc += 1
            } else {
                p.wait_for = target
                leave_core(s, pi, t)
                set_state(p, 5, t)
                s.last_event = t
                return
            }
        }
        if op.kind == 5 {
            p.prio = op.arg
            p.pc += 1
        }
        if op.kind == 6 {
            print(f"{t} {p.name}: {op.word}")
            p.pc += 1
        }
        if op.kind == 7 {
            p.pc += 1
            leave_core(s, pi, t)
            make_ready(s, pi, t)
            return
        }
        if op.kind == 8 {
            let target = op.arg
            if target == pi {
                finish(s, pi, true, t)
                return
            }
            if s.procs[target].state != 6 {
                finish(s, target, true, t)
            }
            p.pc += 1
        }
    }
}

fn assign(s: Sim, pi: int, c: int, t: int) {
    let p = s.procs[pi]
    s.cores[c] = pi
    s.core_since[c] = t
    p.core = c
    p.last_core = c
    p.slice_start = t
    p.cores_n += 1
    set_state(p, 2, t)
    exec(s, pi, t)
}

fn lose_core(s: Sim, pi: int, t: int, new_ticket: bool) {
    let p = s.procs[pi]
    p.run_rem = p.run_end - t
    leave_core(s, pi, t)
    if new_ticket {
        make_ready(s, pi, t)
    } else {
        set_state(p, 1, t)
    }
}

fn step1(s: Sim, t: int) {
    for c in range(len(s.cores)) {
        let pi = s.cores[c]
        if pi != -1 {
            let p = s.procs[pi]
            if p.in_run and p.run_end == t {
                p.in_run = false
                p.run_rem = 0
                p.pc += 1
                exec(s, pi, t)
            }
            if s.cores[c] == pi and t - p.slice_start >= s.quantum { lose_core(s, pi, t, true) }
        }
    }
}

fn step2(s: Sim, t: int) {
    for i in range(len(s.procs)) {
        let p = s.procs[i]
        if p.state == 0 and p.arrival == t {
            make_ready(s, i, t)
        } elif p.state == 3 and p.wake == t {
            make_ready(s, i, t)
        }
    }
}

fn step3(s: Sim, t: int) {
    while true {
        let best = -1
        let best_e = -1
        for i in range(len(s.procs)) {
            let p = s.procs[i]
            if p.state == 1 {
                let e = eff(s, i)
                if best == -1 {
                    best = i
                    best_e = e
                } elif e > best_e {
                    best = i
                    best_e = e
                } elif e == best_e and p.ticket < s.procs[best].ticket {
                    best = i
                    best_e = e
                }
            }
        }
        if best == -1 { return }
        let c = -1
        let lc = s.procs[best].last_core
        if lc != -1 and s.cores[lc] == -1 {
            c = lc
        } else {
            for k in range(len(s.cores)) {
                if c == -1 and s.cores[k] == -1 { c = k }
            }
        }
        if c != -1 {
            assign(s, best, c, t)
        } else {
            let wc = -1
            let we = 0
            for k in range(len(s.cores)) {
                let e = eff(s, s.cores[k])
                if wc == -1 or e <= we {
                    wc = k
                    we = e
                }
            }
            if we < best_e {
                lose_core(s, s.cores[wc], t, false)
                assign(s, best, wc, t)
            } else {
                return
            }
        }
    }
}

fn consider(cur: int, c: int) -> int {
    if cur == -1 or c < cur { return c }
    return cur
}

fn main() {
    let lines = read_lines()
    let head = lines[0].split()
    let ncores = int(head[1])
    let quantum = int(head[3])
    let procs: [Proc] = []
    let locks: [Lock] = []
    let lock_ids: {str: int} = {}
    let proc_ids: {str: int} = {}
    for li in range(1, len(lines)) {
        let line = lines[li].strip()
        if line == "" { continue }
        let parts = line.split()
        let w = parts[0]
        if w == "proc" {
            proc_ids[parts[1]] = len(procs)
            procs.append(Proc(name=parts[1], arrival=int(parts[2]), prio=int(parts[3])))
        } else {
            let p = procs[len(procs) - 1]
            if w == "run" {
                p.ops.append(Op(kind=0, arg=int(parts[1])))
            } elif w == "sleep" {
                p.ops.append(Op(kind=1, arg=int(parts[1])))
            } elif w == "lock" or w == "unlock" {
                let nm = parts[1]
                if not (nm in lock_ids) {
                    lock_ids[nm] = len(locks)
                    locks.append(Lock())
                }
                let k = 2
                if w == "unlock" { k = 3 }
                p.ops.append(Op(kind=k, arg=lock_ids[nm]))
            } elif w == "wait" {
                p.ops.append(Op(kind=4, word=parts[1]))
            } elif w == "prio" {
                p.ops.append(Op(kind=5, arg=int(parts[1])))
            } elif w == "say" {
                p.ops.append(Op(kind=6, word=parts[1]))
            } elif w == "yield" {
                p.ops.append(Op(kind=7))
            } elif w == "kill" {
                p.ops.append(Op(kind=8, word=parts[1]))
            }
        }
    }
    for p in procs {
        for op in p.ops {
            if op.kind == 4 or op.kind == 8 { op.arg = proc_ids[op.word] }
        }
    }

    let cores: [int] = []
    let since: [int] = []
    let busy: [int] = []
    for k in range(ncores) {
        cores.append(-1)
        since.append(0)
        busy.append(0)
    }
    let s = Sim(procs=procs, locks=locks, cores=cores, core_since=since, core_busy=busy, quantum=quantum)

    let t = 0
    let deadlock = false
    while true {
        step1(s, t)
        step2(s, t)
        step3(s, t)
        let alldone = true
        for p in s.procs {
            if p.state != 6 { alldone = false }
        }
        if alldone { break }
        let nt = -1
        for k in range(ncores) {
            let pi = s.cores[k]
            if pi != -1 {
                let p = s.procs[pi]
                nt = consider(nt, p.run_end)
                nt = consider(nt, p.slice_start + quantum)
            }
        }
        for p in s.procs {
            if p.state == 0 {
                nt = consider(nt, p.arrival)
            } elif p.state == 3 {
                nt = consider(nt, p.wake)
            }
        }
        if nt == -1 {
            deadlock = true
            break
        }
        t = nt
    }

    if deadlock {
        let tt = s.last_event
        for p in s.procs {
            if p.state != 6 and p.state != 0 { account(p, tt) }
        }
        print(f"{tt} deadlock")
    }

    for p in s.procs {
        let es = "-"
        if p.end_t >= 0 { es = str(p.end_t) }
        print(f"{p.name} {es} {p.cpu} {p.ready_t} {p.blocked_t} {p.cores_n}")
    }
    for k in range(ncores) {
        print(f"core {k} {s.core_busy[k]}")
    }
}
```