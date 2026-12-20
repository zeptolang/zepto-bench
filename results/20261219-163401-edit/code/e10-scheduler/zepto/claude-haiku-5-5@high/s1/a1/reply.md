# Changes

- **`yield`** gives up the core in `run_proc`, takes a new ticket via `make_ready`, and does not update `lastevt`.
- **`kill NAME`** has three cases: a self-kill goes through `finish(..., true)`. A target that has already ended is skipped. Any other target is passed to `finish(s, tg, t, true)`, and the killer then continues.
- **`finish`** now calls `leave_core` only when the process holds a core, since a killed process may be ready, blocked or not yet arrived. It also clears `bkind`.
- **Parsing** accepts `yield` with no argument and resolves `kill` targets the same way as `wait`.

I traced the second example by hand. The `twin` and `other` ordering comes out as expected, and the `other` counts match (CORES 2, READY 2).

```zepto
# Process scheduler: cores, priorities, time slices and locks.
# Event-driven simulation: at each event time t run step 1 (run completions and
# quantum expiry), step 2 (arrivals and wake-ups), step 3 (dispatch to cores).

# op: run/sleep/lock/unlock/wait/prio/say/yield/kill; n: number; s: lock name, word or process name; target: process index for wait/kill
struct Ins { op: str, n: int, s: str, target: int }

# state: 0 not arrived, 1 ready, 2 running, 3 blocked, 4 ended
# bkind: 1 sleep, 2 lock, 3 wait
struct Proc {
    name: str
    arrival: int
    prio: int
    ins: [Ins]
    pc: int = 0
    rem: int = 0
    state: int = 0
    bkind: int = 0
    bobj: str = ""
    bidx: int = -1
    wake: int = 0
    ticket: int = 0
    bseq: int = 0
    core: int = -1
    lastcore: int = -1
    sl: int = 0
    endat: int = 0
    tstart: int = 0
    t_run: int = 0
    t_ready: int = 0
    t_blk: int = 0
    ncores: int = 0
    endtime: int = -1
    held: [str] = []
    eff: int = 0
}

struct Sim {
    procs: [Proc]
    cores: [int]
    cstart: [int]
    cbusy: [int]
    holder: {str: int}
    quantum: int
    nextticket: int = 1
    bseq: int = 0
    lastevt: int = 0
}

fn set_state(p: Proc, st: int, t: int) {
    let d = t - p.tstart
    if p.state == 1 {
        p.t_ready = p.t_ready + d
    } elif p.state == 2 {
        p.t_run = p.t_run + d
    } elif p.state == 3 {
        p.t_blk = p.t_blk + d
    }
    p.state = st
    p.tstart = t
}

fn make_ready(s: Sim, p: Proc, t: int) {
    set_state(p, 1, t)
    p.ticket = s.nextticket
    s.nextticket = s.nextticket + 1
}

fn compute_eff(s: Sim) {
    for p in s.procs {
        p.eff = p.prio
    }
    let changed = true
    while changed {
        changed = false
        for q in s.procs {
            if q.state == 3 and q.bkind == 2 {
                let h = s.holder.get(q.bobj, -1)
                if h >= 0 {
                    let hp = s.procs[h]
                    if q.eff > hp.eff {
                        hp.eff = q.eff
                        changed = true
                    }
                }
            }
        }
    }
}

fn best_ready(s: Sim) -> int {
    let best = -1
    for i in range(len(s.procs)) {
        let p = s.procs[i]
        if p.state == 1 {
            if best < 0 {
                best = i
            } else {
                let b = s.procs[best]
                if p.eff > b.eff or (p.eff == b.eff and p.ticket < b.ticket) { best = i }
            }
        }
    }
    return best
}

fn worst_running(s: Sim) -> int {
    let best = -1
    for c in range(len(s.cores)) {
        let pi = s.cores[c]
        if pi >= 0 {
            if best < 0 {
                best = c
            } else {
                let b = s.procs[s.cores[best]]
                if s.procs[pi].eff <= b.eff { best = c }
            }
        }
    }
    return best
}

fn consider(best: int, v: int) -> int {
    if best < 0 or v < best { return v }
    return best
}

fn leave_core(s: Sim, p: Proc, t: int) {
    let c = p.core
    s.cbusy[c] = s.cbusy[c] + (t - s.cstart[c])
    s.cores[c] = -1
    p.core = -1
}

fn give_core(s: Sim, pi: int, c: int, t: int) {
    let p = s.procs[pi]
    s.cores[c] = pi
    p.core = c
    p.lastcore = c
    p.sl = t
    p.ncores = p.ncores + 1
    s.cstart[c] = t
    set_state(p, 2, t)
    run_proc(s, pi, t)
}

fn block_proc(s: Sim, p: Proc, t: int) {
    leave_core(s, p, t)
    set_state(p, 3, t)
    s.lastevt = t
}

fn preempt(s: Sim, p: Proc, t: int) {
    p.rem = p.endat - t
    leave_core(s, p, t)
    set_state(p, 1, t)
}

fn release(s: Sim, pi: int, m: str, t: int) {
    let p = s.procs[pi]
    p.held.remove(m)
    s.holder[m] = -1
    compute_eff(s)
    let best = -1
    for j in range(len(s.procs)) {
        let q = s.procs[j]
        if q.state == 3 and q.bkind == 2 and q.bobj == m {
            if best < 0 {
                best = j
            } else {
                let b = s.procs[best]
                if q.eff > b.eff or (q.eff == b.eff and q.bseq < b.bseq) { best = j }
            }
        }
    }
    if best >= 0 {
        let w = s.procs[best]
        s.holder[m] = best
        w.held.append(m)
        w.bkind = 0
        w.bobj = ""
        make_ready(s, w, t)
    }
}

fn finish(s: Sim, pi: int, t: int, killed: bool) {
    let p = s.procs[pi]
    if p.core >= 0 { leave_core(s, p, t) }
    set_state(p, 4, t)
    p.endtime = t
    p.bkind = 0
    s.lastevt = t
    if killed {
        print(f"{t} {p.name} killed")
    } else {
        print(f"{t} {p.name} ended")
    }
    while len(p.held) > 0 {
        release(s, pi, p.held[0], t)
    }
    for j in range(len(s.procs)) {
        let q = s.procs[j]
        if q.state == 3 and q.bkind == 3 and q.bidx == pi {
            q.bkind = 0
            make_ready(s, q, t)
        }
    }
}

# Process pi holds a core at time t and executes instructions.
fn run_proc(s: Sim, pi: int, t: int) {
    let p = s.procs[pi]
    while true {
        if p.pc >= len(p.ins) {
            finish(s, pi, t, false)
            return
        }
        let ins = p.ins[p.pc]
        if ins.op == "run" {
            if p.rem == 0 { p.rem = ins.n }
            p.endat = t + p.rem
            return
        } elif ins.op == "sleep" {
            p.pc = p.pc + 1
            p.wake = t + ins.n
            p.bkind = 1
            block_proc(s, p, t)
            return
        } elif ins.op == "lock" {
            let h = s.holder.get(ins.s, -1)
            if h == pi {
                finish(s, pi, t, true)
                return
            }
            p.pc = p.pc + 1
            if h < 0 {
                s.holder[ins.s] = pi
                p.held.append(ins.s)
            } else {
                p.bkind = 2
                p.bobj = ins.s
                p.bseq = s.bseq
                s.bseq = s.bseq + 1
                block_proc(s, p, t)
                return
            }
        } elif ins.op == "unlock" {
            if s.holder.get(ins.s, -1) != pi {
                finish(s, pi, t, true)
                return
            }
            release(s, pi, ins.s, t)
            p.pc = p.pc + 1
        } elif ins.op == "wait" {
            let tg = ins.target
            if tg == pi {
                finish(s, pi, t, true)
                return
            }
            p.pc = p.pc + 1
            if s.procs[tg].state != 4 {
                p.bkind = 3
                p.bidx = tg
                block_proc(s, p, t)
                return
            }
        } elif ins.op == "yield" {
            p.pc = p.pc + 1
            leave_core(s, p, t)
            make_ready(s, p, t)
            return
        } elif ins.op == "kill" {
            let tg = ins.target
            if tg == pi {
                finish(s, pi, t, true)
                return
            }
            p.pc = p.pc + 1
            if s.procs[tg].state != 4 {
                finish(s, tg, t, true)
            }
        } elif ins.op == "prio" {
            p.prio = ins.n
            p.pc = p.pc + 1
        } elif ins.op == "say" {
            print(f"{t} {p.name}: {ins.s}")
            p.pc = p.pc + 1
        } else {
            p.pc = p.pc + 1
        }
    }
}

fn step1(s: Sim, t: int) {
    let nc = len(s.cores)
    for c in range(nc) {
        let pi = s.cores[c]
        if pi >= 0 {
            let p = s.procs[pi]
            if p.endat == t {
                p.rem = 0
                p.pc = p.pc + 1
                run_proc(s, pi, t)
            }
            if s.cores[c] == pi {
                if t - p.sl >= s.quantum {
                    preempt(s, p, t)
                    p.ticket = s.nextticket
                    s.nextticket = s.nextticket + 1
                }
            }
        }
    }
}

fn step2(s: Sim, t: int) {
    for i in range(len(s.procs)) {
        let p = s.procs[i]
        if p.state == 0 and p.arrival == t {
            make_ready(s, p, t)
        } elif p.state == 3 and p.bkind == 1 and p.wake == t {
            p.bkind = 0
            make_ready(s, p, t)
        }
    }
}

fn step3(s: Sim, t: int) {
    let nc = len(s.cores)
    while true {
        compute_eff(s)
        let bi = best_ready(s)
        if bi < 0 { return }
        let pb = s.procs[bi]
        let idle = -1
        if pb.lastcore >= 0 and s.cores[pb.lastcore] < 0 {
            idle = pb.lastcore
        } else {
            for c in range(nc) {
                if idle < 0 and s.cores[c] < 0 { idle = c }
            }
        }
        if idle >= 0 {
            give_core(s, bi, idle, t)
        } else {
            let wc = worst_running(s)
            if wc < 0 { return }
            let ri = s.cores[wc]
            let pr = s.procs[ri]
            if pr.eff < pb.eff {
                preempt(s, pr, t)
                give_core(s, bi, wc, t)
            } else {
                return
            }
        }
    }
}

fn main() {
    let lines = read_lines()
    let ncores = 1
    let quantum = 1
    let procs: [Proc] = []
    let nameidx: {str: int} = {}
    for line in lines {
        let tk = line.split()
        if len(tk) == 0 { continue }
        if tk[0] == "cores" {
            ncores = int(tk[1])
            quantum = int(tk[3])
        } elif tk[0] == "proc" {
            nameidx[tk[1]] = len(procs)
            procs.append(Proc(tk[1], int(tk[2]), int(tk[3]), []))
        } else {
            let op = tk[0]
            let n = 0
            let sv = ""
            if op == "run" or op == "sleep" or op == "prio" {
                n = int(tk[1])
            } elif op != "yield" {
                sv = tk[1]
            }
            let cur = procs[len(procs) - 1]
            cur.ins.append(Ins(op, n, sv, -1))
        }
    }
    for p in procs {
        for ins in p.ins {
            if ins.op == "wait" or ins.op == "kill" { ins.target = nameidx[ins.s] }
        }
    }

    let cores = [-1] * ncores
    let cstart = [0] * ncores
    let cbusy = [0] * ncores
    let holder: {str: int} = {}
    let s = Sim(procs, cores, cstart, cbusy, holder, quantum)

    let t = 0
    while true {
        step1(s, t)
        step2(s, t)
        step3(s, t)
        let nlive = 0
        for p in procs {
            if p.state != 4 { nlive = nlive + 1 }
        }
        if nlive == 0 { break }
        let nt = -1
        for p in procs {
            if p.state == 2 {
                nt = consider(nt, p.endat)
                nt = consider(nt, p.sl + quantum)
            } elif p.state == 3 and p.bkind == 1 {
                nt = consider(nt, p.wake)
            } elif p.state == 0 {
                nt = consider(nt, p.arrival)
            }
        }
        if nt < 0 {
            print(f"{s.lastevt} deadlock")
            for p in procs {
                if p.state != 4 { set_state(p, p.state, s.lastevt) }
            }
            break
        }
        t = nt
    }

    for p in procs {
        let es = "-"
        if p.endtime >= 0 { es = str(p.endtime) }
        print(f"{p.name} {es} {p.t_run} {p.t_ready} {p.t_blk} {p.ncores}")
    }
    for c in range(ncores) {
        print(f"core {c} {cbusy[c]}")
    }
}
```