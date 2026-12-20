This adds `yield` and `kill NAME` on top of the existing scheduler. `yield` releases the core and takes a new ticket. `kill` calls the same `finish` path as a normal end, with the killed flag set, so it releases locks, wakes waiters and prints `killed`. I traced the change request's example by hand and the output matches. I have not compiled or run the program.

```go
package main

import (
	"bufio"
	"fmt"
	"os"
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
	stNotArrived = iota
	stReady
	stRunning
	stSleep
	stLock
	stWait
	stEnded
)

type Instr struct {
	op     int
	n      int64
	s      string
	target int
}

type Proc struct {
	idx        int
	name       string
	arrival    int64
	prio       int64
	instrs     []Instr
	pc         int
	state      int
	ticket     int64
	core       int
	lastCore   int
	runEnd     int64
	runRem     int64
	started    int64
	sleepEnd   int64
	blockLock  string
	blockSeq   int64
	waitTarget int
	held       []string
	endTime    int64
	since      int64
	cpu        int64
	readyT     int64
	blockedT   int64
	cores      int64
}

var (
	procs        []*Proc
	C            int
	Q            int64
	coreOwner    []int
	coreStart    []int64
	coreBusy     []int64
	holder       = map[string]int{}
	ep           []int64
	dirty              = true
	nextTicket   int64 = 1
	blockCounter int64
	out          *bufio.Writer
)

func parseInt(s string) int64 {
	v, _ := strconv.ParseInt(s, 10, 64)
	return v
}

func setState(p *Proc, ns int, t int64) {
	d := t - p.since
	switch p.state {
	case stRunning:
		p.cpu += d
	case stReady:
		p.readyT += d
	case stSleep, stLock, stWait:
		p.blockedT += d
	}
	p.state = ns
	p.since = t
}

func makeReady(p *Proc, t int64) {
	setState(p, stReady, t)
	p.ticket = nextTicket
	nextTicket++
}

func leaveCore(p *Proc, t int64) {
	c := p.core
	coreBusy[c] += t - coreStart[c]
	coreOwner[c] = -1
	p.core = -1
}

func assignCore(p *Proc, c int, t int64) {
	coreOwner[c] = p.idx
	coreStart[c] = t
	p.core = c
	p.lastCore = c
	p.started = t
	p.cores++
	setState(p, stRunning, t)
	if p.runRem > 0 {
		p.runEnd = t + p.runRem
		p.runRem = 0
	} else {
		execute(p, t)
	}
}

func ensureEP() {
	if !dirty {
		return
	}
	n := len(procs)
	for i, p := range procs {
		ep[i] = p.prio
	}
	for _, y := range procs {
		if y.state != stLock {
			continue
		}
		cur := y
		for steps := 0; steps < n; steps++ {
			if cur.state != stLock {
				break
			}
			h, ok := holder[cur.blockLock]
			if !ok {
				break
			}
			if y.prio > ep[h] {
				ep[h] = y.prio
			}
			cur = procs[h]
		}
	}
	dirty = false
}

func removeHeld(p *Proc, m string) {
	for i, x := range p.held {
		if x == m {
			p.held = append(p.held[:i], p.held[i+1:]...)
			return
		}
	}
}

func releaseLock(m string, t int64) {
	h, ok := holder[m]
	if !ok {
		return
	}
	delete(holder, m)
	removeHeld(procs[h], m)
	dirty = true
	ensureEP()
	best := -1
	for i, q := range procs {
		if q.state == stLock && q.blockLock == m {
			if best < 0 || ep[i] > ep[best] || (ep[i] == ep[best] && q.blockSeq < procs[best].blockSeq) {
				best = i
			}
		}
	}
	if best >= 0 {
		w := procs[best]
		holder[m] = best
		w.held = append(w.held, m)
		w.pc++
		w.blockLock = ""
		makeReady(w, t)
		dirty = true
	}
}

func finish(p *Proc, t int64, killed bool) {
	if p.core >= 0 {
		leaveCore(p, t)
	}
	setState(p, stEnded, t)
	p.endTime = t
	if killed {
		fmt.Fprintf(out, "%d %s killed\n", t, p.name)
	} else {
		fmt.Fprintf(out, "%d %s ended\n", t, p.name)
	}
	held := append([]string(nil), p.held...)
	for _, m := range held {
		releaseLock(m, t)
	}
	for _, q := range procs {
		if q.state == stWait && q.waitTarget == p.idx {
			makeReady(q, t)
		}
	}
	dirty = true
}

func execute(p *Proc, t int64) {
	for {
		if p.pc >= len(p.instrs) {
			finish(p, t, false)
			return
		}
		in := &p.instrs[p.pc]
		switch in.op {
		case opRun:
			p.runEnd = t + in.n
			p.pc++
			return
		case opSleep:
			p.pc++
			leaveCore(p, t)
			p.sleepEnd = t + in.n
			setState(p, stSleep, t)
			return
		case opLock:
			h, ok := holder[in.s]
			if ok && h == p.idx {
				finish(p, t, true)
				return
			}
			if !ok {
				holder[in.s] = p.idx
				p.held = append(p.held, in.s)
				dirty = true
				p.pc++
				continue
			}
			leaveCore(p, t)
			p.blockLock = in.s
			blockCounter++
			p.blockSeq = blockCounter
			setState(p, stLock, t)
			dirty = true
			return
		case opUnlock:
			h, ok := holder[in.s]
			if !ok || h != p.idx {
				finish(p, t, true)
				return
			}
			releaseLock(in.s, t)
			p.pc++
		case opWait:
			tg := procs[in.target]
			if tg.state == stEnded {
				p.pc++
				continue
			}
			if in.target == p.idx {
				finish(p, t, true)
				return
			}
			p.pc++
			leaveCore(p, t)
			p.waitTarget = in.target
			setState(p, stWait, t)
			return
		case opPrio:
			p.prio = in.n
			dirty = true
			p.pc++
		case opSay:
			fmt.Fprintf(out, "%d %s: %s\n", t, p.name, in.s)
			p.pc++
		case opYield:
			p.pc++
			leaveCore(p, t)
			makeReady(p, t)
			return
		case opKill:
			tg := procs[in.target]
			if tg.state == stEnded {
				p.pc++
				continue
			}
			if in.target == p.idx {
				finish(p, t, true)
				return
			}
			p.pc++
			finish(tg, t, true)
		}
	}
}

func step1(t int64) {
	for c := 0; c < C; c++ {
		pi := coreOwner[c]
		if pi < 0 {
			continue
		}
		p := procs[pi]
		if p.runEnd == t {
			execute(p, t)
		}
		if coreOwner[c] == pi && t-p.started >= Q {
			leaveCore(p, t)
			p.runRem = p.runEnd - t
			makeReady(p, t)
		}
	}
}

func step2(t int64) {
	for _, p := range procs {
		if p.state == stNotArrived && p.arrival == t {
			makeReady(p, t)
		} else if p.state == stSleep && p.sleepEnd == t {
			makeReady(p, t)
		}
	}
}

func step3(t int64) {
	for {
		ensureEP()
		P := -1
		for i, p := range procs {
			if p.state != stReady {
				continue
			}
			if P < 0 || ep[i] > ep[P] || (ep[i] == ep[P] && p.ticket < procs[P].ticket) {
				P = i
			}
		}
		if P < 0 {
			return
		}
		pp := procs[P]
		idle := -1
		if pp.lastCore >= 0 && coreOwner[pp.lastCore] < 0 {
			idle = pp.lastCore
		} else {
			for c := 0; c < C; c++ {
				if coreOwner[c] < 0 {
					idle = c
					break
				}
			}
		}
		if idle >= 0 {
			assignCore(pp, idle, t)
			continue
		}
		best := -1
		for c := 0; c < C; c++ {
			if best < 0 || ep[coreOwner[c]] <= ep[coreOwner[best]] {
				best = c
			}
		}
		qp := procs[coreOwner[best]]
		if ep[qp.idx] < ep[P] {
			leaveCore(qp, t)
			qp.runRem = qp.runEnd - t
			setState(qp, stReady, t)
			assignCore(pp, best, t)
		} else {
			return
		}
	}
}

func allEnded() bool {
	for _, p := range procs {
		if p.state != stEnded {
			return false
		}
	}
	return true
}

func nextEvent(t int64) (int64, bool) {
	var best int64
	found := false
	cons := func(x int64) {
		if x > t && (!found || x < best) {
			best = x
			found = true
		}
	}
	for _, p := range procs {
		switch p.state {
		case stNotArrived:
			cons(p.arrival)
		case stSleep:
			cons(p.sleepEnd)
		case stRunning:
			cons(p.runEnd)
			cons(p.started + Q)
		}
	}
	return best, found
}

func main() {
	out = bufio.NewWriterSize(os.Stdout, 1<<16)
	defer out.Flush()
	sc := bufio.NewScanner(os.Stdin)
	sc.Buffer(make([]byte, 1<<20), 1<<20)
	var lines []string
	for sc.Scan() {
		s := strings.TrimSpace(sc.Text())
		if s != "" {
			lines = append(lines, s)
		}
	}
	if len(lines) == 0 {
		return
	}
	f := strings.Fields(lines[0])
	C = int(parseInt(f[1]))
	Q = parseInt(f[3])
	nameIdx := map[string]int{}
	var cur *Proc
	for _, ln := range lines[1:] {
		g := strings.Fields(ln)
		if len(g) == 0 {
			continue
		}
		switch g[0] {
		case "proc":
			p := &Proc{
				idx:        len(procs),
				name:       g[1],
				arrival:    parseInt(g[2]),
				prio:       parseInt(g[3]),
				core:       -1,
				lastCore:   -1,
				state:      stNotArrived,
				waitTarget: -1,
			}
			procs = append(procs, p)
			nameIdx[g[1]] = p.idx
			cur = p
		default:
			if cur == nil {
				continue
			}
			var in Instr
			switch g[0] {
			case "run":
				in = Instr{op: opRun, n: parseInt(g[1])}
			case "sleep":
				in = Instr{op: opSleep, n: parseInt(g[1])}
			case "lock":
				in = Instr{op: opLock, s: g[1]}
			case "unlock":
				in = Instr{op: opUnlock, s: g[1]}
			case "wait":
				in = Instr{op: opWait, s: g[1]}
			case "prio":
				in = Instr{op: opPrio, n: parseInt(g[1])}
			case "say":
				in = Instr{op: opSay, s: g[1]}
			case "yield":
				in = Instr{op: opYield}
			case "kill":
				in = Instr{op: opKill, s: g[1]}
			default:
				continue
			}
			cur.instrs = append(cur.instrs, in)
		}
	}
	for _, p := range procs {
		for i := range p.instrs {
			if p.instrs[i].op == opWait || p.instrs[i].op == opKill {
				p.instrs[i].target = nameIdx[p.instrs[i].s]
			}
		}
	}

	n := len(procs)
	ep = make([]int64, n)
	coreOwner = make([]int, C)
	coreStart = make([]int64, C)
	coreBusy = make([]int64, C)
	for i := range coreOwner {
		coreOwner[i] = -1
	}

	var t int64 = 0
	for {
		step1(t)
		step2(t)
		step3(t)
		if allEnded() {
			break
		}
		anyRun, anyReady, anyPend := false, false, false
		for _, p := range procs {
			switch p.state {
			case stRunning:
				anyRun = true
			case stReady:
				anyReady = true
			case stNotArrived, stSleep:
				anyPend = true
			}
		}
		if !anyRun && !anyReady && !anyPend {
			fmt.Fprintf(out, "%d deadlock\n", t)
			for _, p := range procs {
				if p.state == stLock || p.state == stWait {
					p.blockedT += t - p.since
				}
			}
			break
		}
		nt, ok := nextEvent(t)
		if !ok {
			break
		}
		t = nt
	}

	for _, p := range procs {
		end := "-"
		if p.state == stEnded {
			end = strconv.FormatInt(p.endTime, 10)
		}
		fmt.Fprintf(out, "%s %s %d %d %d %d\n", p.name, end, p.cpu, p.readyT, p.blockedT, p.cores)
	}
	for c := 0; c < C; c++ {
		fmt.Fprintf(out, "core %d %d\n", c, coreBusy[c])
	}
}
```