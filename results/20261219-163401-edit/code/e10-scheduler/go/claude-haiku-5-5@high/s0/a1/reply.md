The change adds `yield` and `kill NAME` as two new opcodes in the interpreter. I traced the example by hand and it produces the expected output.

- **`yield`** advances the pc, then calls `preempt` with a new ticket. That keeps `inRun` false, so the process re-enters the ready queue with no run remainder.
- **`kill NAME`** on an ended process does nothing. On the process itself it is a self-kill, handled like a wrong `lock`. Otherwise a new `killProc` runs first. For a ready process it adds the ready time so far. For a blocked process it adds the blocked time and removes the process from its lock's waiter list. It then clears `blockedLock`, so effective priorities are recomputed, and hands off to `endProc`, which prints `killed`, frees a running core, releases locks and wakes `wait`ers. A not-yet-arrived process goes straight to ended, so it never arrives.

```go
package main

import (
	"bufio"
	"fmt"
	"os"
	"sort"
	"strconv"
	"strings"
)

const (
	opRun = iota
	opSleep
	opLock
	opUnlock
	opWait
	opPrio
	opSay
	opYield
	opKill
)

const (
	sNot = iota
	sReady
	sRunning
	sBlocked
	sEnded
)

const INF = int64(1) << 62

type Instr struct {
	op     int
	n      int64
	lock   int
	target int
	tname  string
	word   string
}

type Proc struct {
	name        string
	arrival     int64
	prio        int
	instrs      []Instr
	pc          int
	state       int
	ticket      int64
	core        int
	lastCore    int
	coreStart   int64
	sliceStart  int64
	inRun       bool
	runEnd      int64
	remaining   int64
	held        []int
	blockedLock int
	waitTarget  int
	sleeping    bool
	sleepWake   int64
	blockStart  int64
	readyStart  int64
	endTime     int64
	cpu         int64
	ready       int64
	blocked     int64
	cores       int
	waiters     []int
}

var (
	C           int
	Q           int64
	procs       []Proc
	coreProc    []int
	busy        []int64
	holder      []int
	lockWaiters [][]int
	eff         []int
	vis         []int
	stamp       int
	dirty       bool
	nextTicket  int64 = 1
	lastEvent   int64
	out         *bufio.Writer
	nEnded      int
)

func atoi64(s string) int64 {
	v, _ := strconv.ParseInt(s, 10, 64)
	return v
}

func makeReady(i int, t int64, newTicket bool) {
	p := &procs[i]
	p.state = sReady
	p.readyStart = t
	if newTicket {
		p.ticket = nextTicket
		nextTicket++
	}
}

func leaveCore(i int, t int64) {
	p := &procs[i]
	if p.core < 0 {
		return
	}
	d := t - p.coreStart
	p.cpu += d
	busy[p.core] += d
	coreProc[p.core] = -1
	p.lastCore = p.core
	p.core = -1
}

func preempt(i int, t int64, newTicket bool) {
	p := &procs[i]
	if p.inRun {
		p.remaining = p.runEnd - t
	}
	leaveCore(i, t)
	makeReady(i, t, newTicket)
}

func blockOn(i int, t int64) {
	p := &procs[i]
	leaveCore(i, t)
	p.state = sBlocked
	p.blockStart = t
	lastEvent = t
}

func unblock(i int, t int64) {
	p := &procs[i]
	p.blocked += t - p.blockStart
	makeReady(i, t, true)
}

func assign(i, k int, t int64) {
	p := &procs[i]
	p.ready += t - p.readyStart
	p.state = sRunning
	p.core = k
	coreProc[k] = i
	p.coreStart = t
	p.sliceStart = t
	p.cores++
	exec(i, t)
}

func recompute() {
	if !dirty {
		return
	}
	dirty = false
	for i := range procs {
		eff[i] = procs[i].prio
	}
	for i := range procs {
		if procs[i].blockedLock < 0 {
			continue
		}
		stamp++
		vis[i] = stamp
		pr := procs[i].prio
		cur := i
		for {
			m := procs[cur].blockedLock
			if m < 0 {
				break
			}
			h := holder[m]
			if h < 0 || vis[h] == stamp {
				break
			}
			vis[h] = stamp
			if pr > eff[h] {
				eff[h] = pr
			}
			cur = h
		}
	}
}

func releaseLock(m int, t int64) {
	holder[m] = -1
	dirty = true
	recompute()
	ws := lockWaiters[m]
	if len(ws) == 0 {
		return
	}
	best := 0
	for j := 1; j < len(ws); j++ {
		if eff[ws[j]] > eff[ws[best]] {
			best = j
		}
	}
	w := ws[best]
	nw := make([]int, 0, len(ws)-1)
	nw = append(nw, ws[:best]...)
	nw = append(nw, ws[best+1:]...)
	lockWaiters[m] = nw
	q := &procs[w]
	q.blockedLock = -1
	holder[m] = w
	q.held = append(q.held, m)
	q.pc++
	dirty = true
	unblock(w, t)
}

func endProc(i int, t int64, killed bool) {
	p := &procs[i]
	if killed {
		fmt.Fprintf(out, "%d %s killed\n", t, p.name)
	} else {
		fmt.Fprintf(out, "%d %s ended\n", t, p.name)
	}
	leaveCore(i, t)
	p.state = sEnded
	p.endTime = t
	nEnded++
	lastEvent = t
	dirty = true
	held := p.held
	p.held = nil
	for _, m := range held {
		releaseLock(m, t)
	}
	ws := p.waiters
	p.waiters = nil
	sort.Ints(ws)
	for _, w := range ws {
		q := &procs[w]
		if q.state == sBlocked && q.waitTarget == i {
			q.waitTarget = -1
			q.pc++
			unblock(w, t)
		}
	}
}

// killProc kills process j (not the caller) immediately, whatever its state.
func killProc(j int, t int64) {
	q := &procs[j]
	switch q.state {
	case sReady:
		q.ready += t - q.readyStart
	case sBlocked:
		q.blocked += t - q.blockStart
		if q.blockedLock >= 0 {
			m := q.blockedLock
			ws := lockWaiters[m]
			nw := make([]int, 0, len(ws))
			for _, x := range ws {
				if x != j {
					nw = append(nw, x)
				}
			}
			lockWaiters[m] = nw
			q.blockedLock = -1
		}
		q.waitTarget = -1
		q.sleeping = false
	}
	dirty = true
	endProc(j, t, true)
}

func exec(i int, t int64) {
	p := &procs[i]
	for {
		if p.pc >= len(p.instrs) {
			endProc(i, t, false)
			return
		}
		in := &p.instrs[p.pc]
		switch in.op {
		case opRun:
			if !p.inRun {
				p.inRun = true
				p.remaining = in.n
			}
			p.runEnd = t + p.remaining
			return
		case opSleep:
			p.pc++
			p.sleeping = true
			p.sleepWake = t + in.n
			blockOn(i, t)
			return
		case opLock:
			m := in.lock
			if holder[m] < 0 {
				holder[m] = i
				p.held = append(p.held, m)
				p.pc++
				dirty = true
				continue
			}
			if holder[m] == i {
				endProc(i, t, true)
				return
			}
			p.blockedLock = m
			lockWaiters[m] = append(lockWaiters[m], i)
			dirty = true
			blockOn(i, t)
			return
		case opUnlock:
			m := in.lock
			if holder[m] != i {
				endProc(i, t, true)
				return
			}
			for j, x := range p.held {
				if x == m {
					p.held = append(p.held[:j:j], p.held[j+1:]...)
					break
				}
			}
			p.pc++
			releaseLock(m, t)
			continue
		case opWait:
			tg := in.target
			if procs[tg].state == sEnded {
				p.pc++
				continue
			}
			if tg == i {
				endProc(i, t, true)
				return
			}
			p.waitTarget = tg
			procs[tg].waiters = append(procs[tg].waiters, i)
			blockOn(i, t)
			return
		case opPrio:
			p.prio = int(in.n)
			dirty = true
			p.pc++
		case opSay:
			fmt.Fprintf(out, "%d %s: %s\n", t, p.name, in.word)
			p.pc++
		case opYield:
			p.pc++
			preempt(i, t, true)
			return
		case opKill:
			tg := in.target
			if procs[tg].state == sEnded {
				p.pc++
				continue
			}
			if tg == i {
				endProc(i, t, true)
				return
			}
			p.pc++
			killProc(tg, t)
		}
	}
}

func main() {
	out = bufio.NewWriterSize(os.Stdout, 1<<16)
	defer out.Flush()

	sc := bufio.NewScanner(os.Stdin)
	sc.Buffer(make([]byte, 1<<20), 1<<20)
	var lines [][]string
	for sc.Scan() {
		f := strings.Fields(sc.Text())
		if len(f) > 0 {
			lines = append(lines, f)
		}
	}
	C = int(atoi64(lines[0][1]))
	Q = atoi64(lines[0][3])

	nameIdx := map[string]int{}
	lockIdx := map[string]int{}
	lockID := func(s string) int {
		if v, ok := lockIdx[s]; ok {
			return v
		}
		v := len(lockIdx)
		lockIdx[s] = v
		return v
	}
	for _, f := range lines[1:] {
		switch f[0] {
		case "proc":
			p := Proc{name: f[1], arrival: atoi64(f[2]), prio: int(atoi64(f[3])),
				core: -1, lastCore: -1, blockedLock: -1, waitTarget: -1}
			procs = append(procs, p)
			nameIdx[f[1]] = len(procs) - 1
		default:
			if len(procs) == 0 {
				continue
			}
			p := &procs[len(procs)-1]
			var in Instr
			switch f[0] {
			case "run":
				in = Instr{op: opRun, n: atoi64(f[1])}
			case "sleep":
				in = Instr{op: opSleep, n: atoi64(f[1])}
			case "lock":
				in = Instr{op: opLock, lock: lockID(f[1])}
			case "unlock":
				in = Instr{op: opUnlock, lock: lockID(f[1])}
			case "wait":
				in = Instr{op: opWait, tname: f[1]}
			case "prio":
				in = Instr{op: opPrio, n: atoi64(f[1])}
			case "say":
				in = Instr{op: opSay, word: f[1]}
			case "yield":
				in = Instr{op: opYield}
			case "kill":
				in = Instr{op: opKill, tname: f[1]}
			default:
				continue
			}
			p.instrs = append(p.instrs, in)
		}
	}
	for i := range procs {
		for j := range procs[i].instrs {
			in := &procs[i].instrs[j]
			if in.op == opWait || in.op == opKill {
				in.target = nameIdx[in.tname]
			}
		}
	}

	N := len(procs)
	coreProc = make([]int, C)
	for k := range coreProc {
		coreProc[k] = -1
	}
	busy = make([]int64, C)
	holder = make([]int, len(lockIdx))
	for m := range holder {
		holder[m] = -1
	}
	lockWaiters = make([][]int, len(lockIdx))
	eff = make([]int, N)
	vis = make([]int, N)
	dirty = true

	var t int64 = 0
	for {
		// Step 1
		for k := 0; k < C; k++ {
			i := coreProc[k]
			if i < 0 {
				continue
			}
			p := &procs[i]
			if p.runEnd == t {
				p.inRun = false
				p.pc++
				exec(i, t)
				if p.state != sRunning {
					continue
				}
			}
			if t-p.sliceStart >= Q {
				preempt(i, t, true)
			}
		}
		// Step 2
		for i := range procs {
			p := &procs[i]
			if p.state == sNot && p.arrival == t {
				makeReady(i, t, true)
			} else if p.state == sBlocked && p.sleeping && p.sleepWake == t {
				p.sleeping = false
				unblock(i, t)
			}
		}
		// Step 3
		for {
			recompute()
			P := -1
			for i := range procs {
				if procs[i].state != sReady {
					continue
				}
				if P < 0 || eff[i] > eff[P] || (eff[i] == eff[P] && procs[i].ticket < procs[P].ticket) {
					P = i
				}
			}
			if P < 0 {
				break
			}
			pp := &procs[P]
			idle := -1
			if pp.lastCore >= 0 && coreProc[pp.lastCore] < 0 {
				idle = pp.lastCore
			} else {
				for k := 0; k < C; k++ {
					if coreProc[k] < 0 {
						idle = k
						break
					}
				}
			}
			if idle >= 0 {
				assign(P, idle, t)
				continue
			}
			v := -1
			for k := 0; k < C; k++ {
				if v < 0 || eff[coreProc[k]] <= eff[coreProc[v]] {
					v = k
				}
			}
			vi := coreProc[v]
			if eff[vi] < eff[P] {
				preempt(vi, t, false)
				assign(P, v, t)
				continue
			}
			break
		}
		// Next event time
		nt := INF
		for k := 0; k < C; k++ {
			i := coreProc[k]
			if i >= 0 {
				p := &procs[i]
				nt = min(nt, p.runEnd, p.sliceStart+Q)
			}
		}
		for i := range procs {
			p := &procs[i]
			if p.state == sNot {
				nt = min(nt, p.arrival)
			}
			if p.state == sBlocked && p.sleeping {
				nt = min(nt, p.sleepWake)
			}
		}
		if nt == INF {
			break
		}
		t = nt
	}

	if nEnded < N {
		fmt.Fprintf(out, "%d deadlock\n", lastEvent)
		for i := range procs {
			if procs[i].state == sBlocked {
				procs[i].blocked += lastEvent - procs[i].blockStart
			}
		}
	}

	for i := range procs {
		p := &procs[i]
		end := "-"
		if p.state == sEnded {
			end = strconv.FormatInt(p.endTime, 10)
		}
		fmt.Fprintf(out, "%s %s %d %d %d %d\n", p.name, end, p.cpu, p.ready, p.blocked, p.cores)
	}
	for k := range busy {
		fmt.Fprintf(out, "core %d %d\n", k, busy[k])
	}
}
```