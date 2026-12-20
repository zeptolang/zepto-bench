This change adds `yield` (instruction kind 7) and `kill NAME` (kind 8) to the scheduler. I also made three supporting fixes:

- `leave_core` now checks that the process actually has a core, so a process that was already moved off its core (for example, a preempted or killed one) cannot index `cores[-1]`.
- `finish` marks effective priorities dirty, because a killed process may have been waiting on a lock or holding one.
- `kill` on another live process calls the same `finish` path as a normal end, so the message, lock release and waiter wake-up all happen as the spec requires.

I traced the example input by hand against the expected output and it matches.

```zepto
# Process scheduler simulation.
# Process states: 0 not arrived, 1 ready, 2 running, 3 blocked, 4 ended.
# Block kinds: 1 sleep, 2 lock, 3 wait.
# Instruction kinds: 0 run, 1 sleep, 2 lock, 3 unlock, 4 wait, 5 prio, 6 say,
# 7 yield, 8 kill.

struct Ins { kind: int, n: int, s: str }

struct Proc {
    name: str
    arrival: int
    base: int
    instrs: [Ins] = []
    state: int = 0
    bk: int = 0
    blockLock: str = ""
    blockProc: int = -1
    blockSeq: int = 0
    sleepUntil: int = 0
    ticket: int = 0
    core: int = -1
    lastCore: int = -1
    coreStart: int = 0
    pc: int = 0
    remaining: int = 0
    runActive: bool = false
    held: [str] = []
    eff: int = 0
    cpu: int = 0
    readyT: int = 0
    blockedT: int = 0
    ncores: int = 0
    endT: int = -1
}

struct Sim {
    nc: int = 1
    quantum: int = 1
    procs: [Proc] = []
    cores: [int] = []
    busy: [int] = []
    holder: {str: int} = {}
    names: {str: int} = {}
    visit: [int] = []
    stamp: int = 0
    t: int = 0
    tick: int = 0
    seq: int = 0
    lastEvt: int = 0
    dirty: bool = true
}

fn pick(cur: int, v: int) -> int {
    if cur == -1 or v < cur { return v }
    return cur
}

fn ready_push(sim: Sim, p: Proc) {
    sim.tick += 1
    p.ticket = sim.tick
    p.state = 1
    p.bk = 0
}

fn leave_core(sim: Sim, p: Proc) {
    if p.core >= 0 {
        sim.cores[p.core] = -1
    }
    p.core = -1
}

fn waitee(sim: Sim, p: Proc) -> int {
    if p.state == 3 and p.bk == 2 { return sim.holder.get(p.blockLock, -1) }
    return -1
}

fn ensure_eff(sim: Sim) {
    if not sim.dirty { return }
    sim.dirty = false
    for p in sim.procs {
        p.eff = p.base
    }
    let n = len(sim.procs)
    for i in range(n) {
        let y = sim.procs[i]
        if y.state == 3 and y.bk == 2 {
            sim.stamp += 1
            sim.visit[i] = sim.stamp
            let x = waitee(sim, y)
            while x != -1 and sim.visit[x] != sim.stamp {
                sim.visit[x] = sim.stamp
                let px = sim.procs[x]
                if y.base > px.eff { px.eff = y.base }
                x = waitee(sim, px)
            }
        }
    }
}

fn release(sim: Sim, m: str, idx: int) {
    let p = sim.procs[idx]
    p.held.remove(m)
    sim.holder[m] = -1
    sim.dirty = true
    ensure_eff(sim)
    let best = -1
    for i in range(len(sim.procs)) {
        let q = sim.procs[i]
        if q.state == 3 and q.bk == 2 and q.blockLock == m {
            if best == -1 {
                best = i
            } else {
                let b = sim.procs[best]
                if q.eff > b.eff or (q.eff == b.eff and q.blockSeq < b.blockSeq) { best = i }
            }
        }
    }
    if best != -1 {
        let q = sim.procs[best]
        sim.holder[m] = best
        q.held.append(m)
        q.pc += 1
        q.blockLock = ""
        sim.dirty = true
        ready_push(sim, q)
    }
}

fn finish(sim: Sim, idx: int, killed: bool) {
    let p = sim.procs[idx]
    leave_core(sim, p)
    p.state = 4
    p.endT = sim.t
    sim.lastEvt = sim.t
    sim.dirty = true
    if killed {
        print(f"{sim.t} {p.name} killed")
    } else {
        print(f"{sim.t} {p.name} ended")
    }
    let hs = p.held.copy()
    for m in hs {
        release(sim, m, idx)
    }
    for i in range(len(sim.procs)) {
        let q = sim.procs[i]
        if q.state == 3 and q.bk == 3 and q.blockProc == idx {
            q.pc += 1
            ready_push(sim, q)
        }
    }
}

fn execute(sim: Sim, idx: int) {
    let p = sim.procs[idx]
    while true {
        if p.pc >= len(p.instrs) {
            finish(sim, idx, false)
            return
        }
        let ins = p.instrs[p.pc]
        let k = ins.kind
        if k == 0 {
            if not p.runActive {
                p.runActive = true
                p.remaining = ins.n
            }
            return
        } elif k == 1 {
            leave_core(sim, p)
            p.state = 3
            p.bk = 1
            p.sleepUntil = sim.t + ins.n
            sim.lastEvt = sim.t
            return
        } elif k == 2 {
            let h = sim.holder.get(ins.s, -1)
            if h == -1 {
                sim.holder[ins.s] = idx
                p.held.append(ins.s)
                sim.dirty = true
                p.pc += 1
            } elif h == idx {
                finish(sim, idx, true)
                return
            } else {
                leave_core(sim, p)
                p.state = 3
                p.bk = 2
                p.blockLock = ins.s
                p.blockSeq = sim.seq
                sim.seq += 1
                sim.dirty = true
                sim.lastEvt = sim.t
                return
            }
        } elif k == 3 {
            if sim.holder.get(ins.s, -1) != idx {
                finish(sim, idx, true)
                return
            }
            release(sim, ins.s, idx)
            p.pc += 1
        } elif k == 4 {
            let target = sim.names[ins.s]
            if target == idx {
                finish(sim, idx, true)
                return
            }
            if sim.procs[target].state == 4 {
                p.pc += 1
            } else {
                leave_core(sim, p)
                p.state = 3
                p.bk = 3
                p.blockProc = target
                sim.lastEvt = sim.t
                return
            }
        } elif k == 5 {
            p.base = ins.n
            sim.dirty = true
            p.pc += 1
        } elif k == 7 {
            leave_core(sim, p)
            p.pc += 1
            ready_push(sim, p)
            return
        } elif k == 8 {
            let target = sim.names[ins.s]
            if target == idx {
                finish(sim, idx, true)
                return
            }
            if sim.procs[target].state != 4 {
                finish(sim, target, true)
            }
            p.pc += 1
        } else {
            print(f"{sim.t} {p.name}: {ins.s}")
            p.pc += 1
        }
    }
}

fn assign(sim: Sim, idx: int, c: int) {
    let p = sim.procs[idx]
    sim.cores[c] = idx
    p.core = c
    p.lastCore = c
    p.coreStart = sim.t
    p.state = 2
    p.ncores += 1
    execute(sim, idx)
}

fn step1(sim: Sim) {
    for c in range(sim.nc) {
        let idx = sim.cores[c]
        if idx == -1 { continue }
        let p = sim.procs[idx]
        if p.runActive and p.remaining == 0 {
            p.runActive = false
            p.pc += 1
            execute(sim, idx)
        }
        if sim.cores[c] == idx and sim.t - p.coreStart >= sim.quantum {
            sim.cores[c] = -1
            p.core = -1
            ready_push(sim, p)
        }
    }
}

fn step2(sim: Sim) {
    for i in range(len(sim.procs)) {
        let p = sim.procs[i]
        if p.state == 0 and p.arrival == sim.t {
            ready_push(sim, p)
        } elif p.state == 3 and p.bk == 1 and p.sleepUntil == sim.t {
            p.pc += 1
            ready_push(sim, p)
        }
    }
}

fn step3(sim: Sim) {
    let n = len(sim.procs)
    while true {
        ensure_eff(sim)
        let bi = -1
        for i in range(n) {
            let q = sim.procs[i]
            if q.state == 1 {
                if bi == -1 {
                    bi = i
                } else {
                    let b = sim.procs[bi]
                    if q.eff > b.eff or (q.eff == b.eff and q.ticket < b.ticket) { bi = i }
                }
            }
        }
        if bi == -1 { return }
        let bp = sim.procs[bi]
        let idle = -1
        if bp.lastCore >= 0 and sim.cores[bp.lastCore] == -1 {
            idle = bp.lastCore
        } else {
            for c in range(sim.nc) {
                if idle == -1 and sim.cores[c] == -1 { idle = c }
            }
        }
        if idle != -1 {
            assign(sim, bi, idle)
        } else {
            let vc = 0
            for c in range(sim.nc) {
                if sim.procs[sim.cores[c]].eff <= sim.procs[sim.cores[vc]].eff { vc = c }
            }
            let victim = sim.procs[sim.cores[vc]]
            if victim.eff < bp.eff {
                sim.cores[vc] = -1
                victim.core = -1
                victim.state = 1
                assign(sim, bi, vc)
            } else {
                return
            }
        }
    }
}

fn main() {
    let lines = read_lines()
    let sim = Sim()
    for raw in lines {
        let w = raw.split()
        if len(w) == 0 { continue }
        let k = w[0]
        if k == "cores" {
            sim.nc = int(w[1])
            sim.quantum = int(w[3])
        } elif k == "proc" {
            sim.names[w[1]] = len(sim.procs)
            sim.procs.append(Proc(w[1], int(w[2]), int(w[3])))
        } else {
            let p = sim.procs[len(sim.procs) - 1]
            if k == "run" {
                p.instrs.append(Ins(0, int(w[1]), ""))
            } elif k == "sleep" {
                p.instrs.append(Ins(1, int(w[1]), ""))
            } elif k == "lock" {
                p.instrs.append(Ins(2, 0, w[1]))
            } elif k == "unlock" {
                p.instrs.append(Ins(3, 0, w[1]))
            } elif k == "wait" {
                p.instrs.append(Ins(4, 0, w[1]))
            } elif k == "prio" {
                p.instrs.append(Ins(5, int(w[1]), ""))
            } elif k == "yield" {
                p.instrs.append(Ins(7, 0, ""))
            } elif k == "kill" {
                p.instrs.append(Ins(8, 0, w[1]))
            } else {
                p.instrs.append(Ins(6, 0, w[1]))
            }
        }
    }
    let n = len(sim.procs)
    sim.visit = [0] * n
    sim.cores = [-1] * sim.nc
    sim.busy = [0] * sim.nc
    sim.dirty = true
    sim.t = 0

    while true {
        step1(sim)
        step2(sim)
        step3(sim)
        let nxt = -1
        for p in sim.procs {
            if p.state == 0 {
                nxt = pick(nxt, p.arrival)
            } elif p.state == 3 and p.bk == 1 {
                nxt = pick(nxt, p.sleepUntil)
            }
        }
        for c in range(sim.nc) {
            let idx = sim.cores[c]
            if idx != -1 {
                let p = sim.procs[idx]
                nxt = pick(nxt, sim.t + p.remaining)
                nxt = pick(nxt, p.coreStart + sim.quantum)
            }
        }
        if nxt == -1 { break }
        let dt = nxt - sim.t
        for p in sim.procs {
            if p.state == 2 {
                p.cpu += dt
                p.remaining -= dt
            } elif p.state == 1 {
                p.readyT += dt
            } elif p.state == 3 {
                p.blockedT += dt
            }
        }
        for c in range(sim.nc) {
            if sim.cores[c] != -1 { sim.busy[c] += dt }
        }
        sim.t = nxt
    }

    let dead = false
    for p in sim.procs {
        if p.state != 4 { dead = true }
    }
    if dead { print(f"{sim.lastEvt} deadlock") }
    for p in sim.procs {
        let es = "-"
        if p.state == 4 { es = str(p.endT) }
        print(f"{p.name} {es} {p.cpu} {p.readyT} {p.blockedT} {p.ncores}")
    }
    for c in range(sim.nc) {
        print(f"core {c} {sim.busy[c]}")
    }
}
```