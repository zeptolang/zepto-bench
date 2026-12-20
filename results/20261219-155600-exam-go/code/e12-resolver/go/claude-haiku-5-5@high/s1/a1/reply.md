## Approach

**Relaxed problem.** Drop the "every package is needed" condition and optimise over relaxed solutions (required packages present, present versions have their dependencies present and fitting). The lexicographically best relaxed solution is always reachable: removing unneeded packages keeps it valid and makes it strictly better, since absent ranks best. So the optimum is the same, and feasibility checks can use the relaxed form.

**Feasibility search.** The search only branches on "needed" packages, meaning required or depended upon by a chosen version. It picks the one with the fewest remaining viable values (minimum remaining values), restricts dependency domains, and backtracks. Domains are `uint64` bitmasks: bit 0 is "absent", bit k+1 is the k-th version of the package.

**Conflict detection.** Check the prefixes of the requirement list in order. The first prefix with no solution names the conflicting requirement.

**Optimum.** Go through the packages in the required-then-by-name order. For each one, try its values in preference order: absent, then the installed version (resolve only), then the remaining versions from greatest to least. Fix the first value that still admits a solution. A witness solution from the last successful search avoids re-searching when it already has the preferred value.

**Output.** Print `ok N` followed by the sorted change lines, or `conflict NAME`. `list` builds the dependents and "available" annotations from the installed state.

I traced the sample input by hand through resolve, upgrade, the conflict case and `list`, and it matches the expected output. The program has not been compiled or run.

```go
package main

import (
	"bufio"
	"fmt"
	"math/bits"
	"os"
	"sort"
	"strconv"
	"strings"
)

const (
	opAny = iota
	opEq
	opNe
	opLt
	opLe
	opGt
	opGe
	opTilde
	opCaret
)

type Version struct {
	a, b, c int
	rank    int
	n       int
	preview bool
	s       string
}

func cmpInt(x, y int) int {
	if x < y {
		return -1
	}
	if x > y {
		return 1
	}
	return 0
}

func cmpV(x, y *Version) int {
	if r := cmpInt(x.a, y.a); r != 0 {
		return r
	}
	if r := cmpInt(x.b, y.b); r != 0 {
		return r
	}
	if r := cmpInt(x.c, y.c); r != 0 {
		return r
	}
	if r := cmpInt(x.rank, y.rank); r != 0 {
		return r
	}
	return cmpInt(x.n, y.n)
}

func atoi(s string) int {
	n, _ := strconv.Atoi(s)
	return n
}

func parseVersion(s string) *Version {
	v := &Version{rank: 3, s: s}
	core, pre := s, ""
	if i := strings.IndexByte(s, '-'); i >= 0 {
		core = s[:i]
		pre = s[i+1:]
	}
	p := strings.Split(core, ".")
	v.a = atoi(p[0])
	v.b = atoi(p[1])
	v.c = atoi(p[2])
	if pre != "" {
		q := strings.Split(pre, ".")
		switch q[0] {
		case "alpha":
			v.rank = 0
		case "beta":
			v.rank = 1
		case "rc":
			v.rank = 2
		}
		v.n = atoi(q[1])
		v.preview = true
	}
	return v
}

type Cond struct {
	op int
	v  *Version
}

type Constraint struct {
	alts [][]Cond
}

func parseCond(s string) Cond {
	if s == "*" {
		return Cond{op: opAny}
	}
	type pr struct {
		p  string
		op int
	}
	for _, x := range []pr{{"!=", opNe}, {"<=", opLe}, {">=", opGe}, {"<", opLt}, {">", opGt}, {"=", opEq}, {"~", opTilde}, {"^", opCaret}} {
		if strings.HasPrefix(s, x.p) {
			return Cond{x.op, parseVersion(s[len(x.p):])}
		}
	}
	return Cond{opEq, parseVersion(s)}
}

func parseConstraint(s string) *Constraint {
	cs := &Constraint{}
	for _, a := range strings.Split(s, "||") {
		var alt []Cond
		for _, c := range strings.Split(a, ",") {
			alt = append(alt, parseCond(c))
		}
		cs.alts = append(cs.alts, alt)
	}
	return cs
}

func condOK(c Cond, x *Version) bool {
	switch c.op {
	case opAny:
		return true
	case opEq:
		return cmpV(x, c.v) == 0
	case opNe:
		return cmpV(x, c.v) != 0
	case opLt:
		return cmpV(x, c.v) < 0
	case opLe:
		return cmpV(x, c.v) <= 0
	case opGt:
		return cmpV(x, c.v) > 0
	case opGe:
		return cmpV(x, c.v) >= 0
	case opTilde:
		if cmpV(x, c.v) < 0 {
			return false
		}
		up := &Version{a: c.v.a, b: c.v.b + 1, rank: 3}
		return cmpV(x, up) < 0
	case opCaret:
		if cmpV(x, c.v) < 0 {
			return false
		}
		var up *Version
		if c.v.a > 0 {
			up = &Version{a: c.v.a + 1, rank: 3}
		} else if c.v.b > 0 {
			up = &Version{b: c.v.b + 1, rank: 3}
		} else {
			up = &Version{c: c.v.c + 1, rank: 3}
		}
		return cmpV(x, up) < 0
	}
	return false
}

func fits(x *Version, cs *Constraint) bool {
	for _, alt := range cs.alts {
		ok := true
		for _, c := range alt {
			if !condOK(c, x) {
				ok = false
				break
			}
		}
		if !ok {
			continue
		}
		if x.preview {
			found := false
			for _, c := range alt {
				if c.op != opAny && c.v.preview && c.v.a == x.a && c.v.b == x.b && c.v.c == x.c {
					found = true
					break
				}
			}
			if !found {
				continue
			}
		}
		return true
	}
	return false
}

type cacheEntry struct {
	cnt  int
	mask uint64
}

type Dep struct {
	d     int
	cons  *Constraint
	cache cacheEntry
}

type Ver struct {
	v      *Version
	yanked bool
	deps   []*Dep
}

type Pkg struct {
	name string
	vers []*Ver
	idx  map[string]int
}

type Req struct {
	p     int
	cons  *Constraint
	cache cacheEntry
}

type edge struct {
	d int
	m uint64
}

var (
	pkgs      []*Pkg
	pkgIdx    = map[string]int{}
	reqs      []*Req
	installed = map[int]int{}
	gNp       int
	gEdges    [][][]edge
	gWit      []int
)

func getPkg(name string) int {
	if i, ok := pkgIdx[name]; ok {
		return i
	}
	pkgs = append(pkgs, &Pkg{name: name, idx: map[string]int{}})
	pkgIdx[name] = len(pkgs) - 1
	return len(pkgs) - 1
}

func fitMask(cons *Constraint, p int, ce *cacheEntry) uint64 {
	vs := pkgs[p].vers
	if ce.cnt == len(vs) {
		return ce.mask
	}
	var m uint64
	for k, v := range vs {
		if fits(v.v, cons) {
			m |= uint64(1) << uint(k+1)
		}
	}
	ce.cnt = len(vs)
	ce.mask = m
	return m
}

func findReq(p int) int {
	for i, r := range reqs {
		if r.p == p {
			return i
		}
	}
	return -1
}

func search(dom []uint64, decided []bool) bool {
	best, bestCnt := -1, 1<<30
	for p := 0; p < gNp; p++ {
		if dom[p]&1 == 0 && !decided[p] {
			c := bits.OnesCount64(dom[p])
			if c < bestCnt {
				best, bestCnt = p, c
			}
		}
	}
	if best < 0 {
		for p := 0; p < gNp; p++ {
			gWit[p] = bits.TrailingZeros64(dom[p])
		}
		return true
	}
	d := dom[best]
	for d != 0 {
		b := bits.TrailingZeros64(d)
		d &= d - 1
		nd := make([]uint64, gNp)
		copy