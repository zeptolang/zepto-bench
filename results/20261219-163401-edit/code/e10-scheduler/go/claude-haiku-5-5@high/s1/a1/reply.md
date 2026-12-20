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
	kRun = iota
	kSleep
	kLock
	kUnlock
	kWait
	kPrio
	kSay
	kYield
	kKill
)

const (
	stUnarr = iota
	stReady
	stRunning
	stBlocked
	stEnded
)

const (
	bkNone = iota
	bkSleep
	bkLock
	bkWait
)

type Instr struct {
	kind   int
	n      int64
	lock   int
	target int
	word   string
}

type Proc struct {
	name     string
	id       int
	arrival  int64
	prio     int
	instrs   []Instr
	pc       int
	rem      int64
	runEnd   int64
	state    int
	bk       int
	sleepEnd int64
	waitLock int
	waitFor  int
	ticket   int64
	core     int
	lastCore int
	grant    int64
	locks    []int
	cpu      int64
	readyT   int64
	blockedT int64
	cores    int
	endTime  int64
	since    int64
	waiters  []int
	eff      int
}

type Lock struct {
	holder  int
	waiters []int
}

var (
	procs     []*Proc
	locks     []*Lock
	coreOwner []int
	coreStart []int64
	coreBusy  []int64
	numCores  int
	quantum   int64
	ticketCtr int64
	stampCtr  int
	mark      []int
	w         *bufio.Writer
)

func atoi64(s string) int64 {
	v, _ := strconv.ParseInt(s, 10, 64)
	return v
}

func transition(p *Proc, ns int, t int64) {
	if p.state != stUnarr {
		acc := t - p.since
		switch p.state {
		case stReady:
			p.readyT += acc
		case stRunning:
			p.cpu += acc
		case stBlocked:
			p.blockedT += acc
		}
	}
	p.state = ns
	p.since = t
}

func makeReady(p *Proc, t int64, newTicket bool) {
	transition(p, stReady, t)
	p.bk = bkNone
	if newTicket {
		p.ticket = ticketCtr
		ticketCtr++
	}
}

func releaseCore(p *Proc, t int64) {
	k := p.core
	coreBusy[k] += t - coreStart[k]
	coreOwner[k] = -1
	p.lastCore = k
	p.core = -1
}

func grantCore(p *Proc, k int, t int64) {
	coreOwner[k] = p.id
	coreStart[k] = t
	p.core = k
	p.grant = t
	p.cores++
}

func recomputeEff() {
	for _, p := range procs {
		p.eff = p.prio
	}
	for i, p := range procs {
		if p.state != stBlocked || p.bk != bkLock {
			continue
		}
		stampCtr++
		op := p.prio
		cur := i
		for {
			cp := procs[cur]
			h := locks[cp.waitLock].holder
			if h < 0 || mark[h] == stampCtr {
				break
			}
			mark[h] = stampCtr
			hp := procs[h]
			if op > hp.eff {
				hp.eff = op
			}
			if hp.state != stBlocked || hp.bk != bkLock {
				break
			}
			cur = h
		}
	}
}

func removeInt(s []int, v int) []int {
	for j, x := range s {
		if x == v {
			return append(s[:j], s[j+1:]...)
		}
	}
	return s
}

func release(li int, p *Proc, t int64) {
	p.locks = removeInt(p.locks, li)
	lk := locks[li]
	lk.holder = -1
	if len(lk.waiters) == 0 {
		return
	}
	recomputeEff()
	best := 0
	for j := 1; j < len(lk.waiters); j++ {
		if procs[lk.waiters[j]].eff > procs[lk.waiters[best]].eff {
			best = j
		}
	}
	wid := lk.waiters[best]
	lk.waiters = append(lk.waiters[:best], lk.waiters[best+1:]...)
	lk.holder = wid
	wp := procs[wid]
	wp.locks = append(wp.locks, li)
	wp.pc++
	wp.waitLock = -1
	makeReady(wp, t, true)
}

// detach removes a blocked process from the wait structures it is in.
func detach(p *Proc) {
	if p.state == stBlocked {
		if p.bk == bkLock && p.waitLock >= 0 {
			lk := locks[p.waitLock]
			lk.waiters = removeInt(lk.waiters, p.id)
		} else if p.bk == bkWait {
			tg := procs[p.waitFor]
			tg.waiters = removeInt(tg.waiters, p.id)
		}
	}
	p.bk = bkNone
	p.waitLock = -1
}

func finish(p *Proc, t int64, killed bool) {
	detach(p)
	if p.state == stRunning {
		releaseCore(p, t)
	}
	transition(p, stEnded, t)
	p.endTime = t
	if killed {
		fmt.Fprintf(w, "%d %s killed\n", t, p.name)
	} else {
		fmt.Fprintf(w, "%d %s ended\n", t, p.name)
	}
	held := append([]int(nil), p.locks...)
	for _, li := range held {
		release(li, p, t)
	}
	ws := p.waiters
	p.waiters = nil
	sort.Ints(ws)
	for _, wid := range ws {
		makeReady(procs[wid], t, true)
	}
}

func execute(p *Proc, t int64) {
	for {
		if p.pc >= len(p.instrs) {
			finish(p, t, false)
			return
		}
		in := p.instrs[p.pc]
		switch in.kind {
		case kRun:
			if p.rem == 0 {
				p.rem = in.n
			}
			p.runEnd = t + p.rem
			return
		case kSleep:
			p.pc++
			releaseCore(p, t)
			transition(p, stBlocked, t)
			p.bk = bkSleep
			p.sleepEnd = t + in.n
			return
		case kLock:
			lk := locks[in.lock]
			if lk.holder < 0 {
				lk.holder = p.id
				p.locks = append(p.locks, in.lock)
				p.pc++
			} else if lk.holder == p.id {
				finish(p, t, true)
				return
			} else {
				lk.waiters = append(lk.waiters, p.id)
				p.waitLock = in.lock
				p.bk = bkLock
				releaseCore(p, t)
				transition(p, stBlocked, t)
				return
			}
		case kUnlock:
			lk := locks[in.lock]
			if lk.holder != p.id {
				finish(p, t, true)
				return
			}
			p.pc++
			release(in.lock, p, t)
		case kWait:
			tg := procs[in.target]
			if tg.state == stEnded {
				p.pc++
				continue
			}
			if tg.id == p.id {
				finish(p, t, true)
				return
			}
			p.pc++
			tg.waiters = append(tg.waiters, p.id)
			p.bk = bkWait
			p.waitFor = in.target
			releaseCore(p, t)
			transition(p, stBlocked, t)
			return
		case kPrio:
			p.prio = int(in.n)
			p.pc++
		case kSay:
			fmt.Fprintf(w, "%d %s: %s\n", t, p.name, in.word)
			p.pc++
		case kYield:
			p.pc++
			releaseCore(p, t)
			makeReady(p, t, true)
			return
		case kKill:
			tg := procs[in.target]
			if tg.state == stEnded {
				p.pc++
				continue
			}
			if tg.id == p.id {
				finish(p, t, true)
				return
			}
			p.pc++
			finish(tg, t, true)
		}
	}
}

func main() {
	w = bufio.NewWriterSize(os.Stdout, 1<<16)
	defer w.Flush()

	sc := bufio.NewScanner(os.Stdin)
	sc.Buffer(make([]byte, 1<<20), 1<<20)
	header := false
	lockIDs := map[string]int{}
	nameIdx := map[string]int{}
	var cur *Proc
	getLock := func(name string) int {
		if id, ok := lockIDs[name]; ok {
			return id
		}
		id := len(locks)
		locks = append(locks, &Lock{holder: -1})
		lockIDs[name] = id
		return id
	}
	for sc.Scan() {
		f := strings.Fields(sc.Text())
		if len(f) == 0 {
			continue
		}
		if !header {
			header = true
			numCores = int(atoi64(f[1]))
			quantum = atoi64(f[3])
			continue
		}
		switch f[0] {
		case "proc":
			p := &Proc{name: f[1], id: len(procs), arrival: atoi64(f[2]), prio: int(atoi64(f[3])),
				core: -1, lastCore: -1, endTime: -1, waitLock: -1}
			nameIdx[f[1]] = p.id
			procs = append(procs, p)
			cur = p
		case "run":
			if cur != nil {
				cur.instrs = append(cur.instrs, Instr{kind: kRun, n: atoi64(f[1])})
			}
		case "sleep":
			if cur != nil {
				cur.instrs = append(cur.instrs, Instr{kind: kSleep, n: atoi64(f[1])})
			}
		case "lock":
			if cur != nil {
				cur.instrs = append(cur.instrs, Instr{kind: kLock, lock: getLock(f[1])})
			}
		case "unlock":
			if cur != nil {
				cur.instrs = append(cur.instrs, Instr{kind: kUnlock, lock: getLock(f[1])})
			}
		case "wait":
			if cur != nil {
				cur.instrs = append(cur.instrs, Instr{kind: kWait, word: f[1], target: -1})
			}
		case "kill":
			if cur != nil {
				cur.instrs = append(cur.instrs, Instr{kind: kKill, word: f[1], target: -1})
			}
		case "yield":
			if cur != nil {
				cur.instrs = append(cur.instrs, Instr{kind: kYield})
			}
		case "prio":
			if cur != nil {
				cur.instrs = append(cur.instrs, Instr{kind: kPrio, n: atoi64(f[1])})
			}
		case "say":
			if cur != nil {
				word := ""
				if len(f) > 1 {
					word = f[1]
				}
				cur.instrs = append(cur.instrs, Instr{kind: kSay, word: word})
			}
		}
	}
	for _, p := range procs {
		for i := range p.instrs {
			if p.instrs[i].kind == kWait || p.instrs[i].kind == kKill {
				p.instrs[i].target = nameIdx[p.instrs[i].word]
			}
		}
	}

	coreOwner = make([]int, numCores)
	for i := range coreOwner {
		coreOwner[i] = -1
	}
	coreStart = make([]int64, numCores)
	coreBusy = make([]int64, numCores)
	mark = make([]int, len(procs))
	ticketCtr = 1

	var t int64 = 0
	for {
		// Step 1: running processes at run completion / quantum end.
		for k := 0; k < numCores; k++ {
			id := coreOwner[k]
			if id < 0 {
				continue
			}
			p := procs[id]
			if p.runEnd == t {
				p.rem = 0
				p.pc++
				execute(p, t)
			}
			if p.state == stRunning && t-p.grant >= quantum {
				p.rem = p.runEnd - t
				releaseCore(p, t)
				makeReady(p, t, true)
			}
		}

		// Step 2: arrivals and sleep ends.
		for _, p := range procs {
			if p.state == stUnarr && p.arrival == t {
				makeReady(p, t, true)
			} else if p.state == stBlocked && p.bk == bkSleep && p.sleepEnd == t {
				makeReady(p, t, true)
			}
		}

		// Step 3: dispatch.
		for {
			recomputeEff()
			var P *Proc
			for _, p := range procs {
				if p.state != stReady {
					continue
				}
				if P == nil || p.eff > P.eff || (p.eff == P.eff && p.ticket < P.ticket) {
					P = p
				}
			}
			if P == nil {
				break
			}
			idle := -1
			if P.lastCore >= 0 && coreOwner[P.lastCore] < 0 {
				idle = P.lastCore
			} else {
				for k := 0; k < numCores; k++ {
					if coreOwner[k] < 0 {
						idle = k
						break
					}
				}
			}
			if idle >= 0 {
				grantCore(P, idle, t)
				transition(P, stRunning, t)
				execute(P, t)
				continue
			}
			vk := -1
			for k := 0; k < numCores; k++ {
				q := procs[coreOwner[k]]
				if vk < 0 || q.eff <= procs[coreOwner[vk]].eff {
					vk = k
				}
			}
			vq := procs[coreOwner[vk]]
			if vq.eff < P.eff {
				vq.rem = vq.runEnd - t
				releaseCore(vq, t)
				makeReady(vq, t, false)
				grantCore(P, vk, t)
				transition(P, stRunning, t)
				execute(P, t)
				continue
			}
			break
		}

		// Termination / deadlock check.
		allEnded := true
		anyActive := false
		for _, p := range procs {
			switch p.state {
			case stUnarr, stReady, stRunning:
				allEnded = false
				anyActive = true
			case stBlocked:
				allEnded = false
				if p.bk == bkSleep {
					anyActive = true
				}
			}
		}
		if allEnded {
			break
		}
		if !anyActive {
			fmt.Fprintf(w, "%d deadlock\n", t)
			for _, p := range procs {
				if p.state != stEnded {
					transition(p, p.state, t)
				}
			}
			break
		}

		// Next event time.
		var nt int64 = -1
		cand := func(c int64) {
			if nt < 0 || c < nt {
				nt = c
			}
		}
		for _, p := range procs {
			switch p.state {
			case stUnarr:
				cand(p.arrival)
			case stRunning:
				cand(p.runEnd)
				cand(p.grant + quantum)
			case stBlocked:
				if p.bk == bkSleep {
					cand(p.sleepEnd)
				}
			}
		}
		if nt < 0 {
			break
		}
		t = nt
	}

	for _, p := range procs {
		end := "-"
		if p.state == stEnded {
			end = strconv.FormatInt(p.endTime, 10)
		}
		fmt.Fprintf(w, "%s %s %d %d %d %d\n", p.name, end, p.cpu, p.readyT, p.blockedT, p.cores)
	}
	for k := range coreBusy {
		fmt.Fprintf(w, "core %d %d\n", k, coreBusy[k])
	}
}
```