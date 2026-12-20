This change adds optional dependencies in three places: parsing `DEP?@CONSTRAINT`, the solver edges (an optional edge keeps "not in set" as an option, so it never forces a package), and `list` (the `?` suffix in WHO). Nothing was run, so the output is unverified; I checked the example by hand.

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
	opt   bool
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
		copy(nd, dom)
		nde := make([]bool, gNp)
		copy(nde, decided)
		nd[best] = uint64(1) << uint(b)
		nde[best] = true
		ok := true
		for _, e := range gEdges[best][b-1] {
			nd[e.d] &= e.m
			if nd[e.d] == 0 {
				ok = false
				break
			}
		}
		if ok && search(nd, nde) {
			return true
		}
	}
	return false
}

func doPublish(args []string, out *bufio.Writer) {
	name, ver := args[0], args[1]
	p := getPkg(name)
	pk := pkgs[p]
	if _, ok := pk.idx[ver]; ok {
		fmt.Fprintf(out, "error: %s %s exists\n", name, ver)
		return
	}
	v := &Ver{v: parseVersion(ver)}
	for _, d := range args[2:] {
		i := strings.IndexByte(d, '@')
		dname := d[:i]
		opt := false
		if strings.HasSuffix(dname, "?") {
			opt = true
			dname = dname[:len(dname)-1]
		}
		dp := &Dep{d: getPkg(dname), opt: opt, cons: parseConstraint(d[i+1:])}
		v.deps = append(v.deps, dp)
	}
	pk.idx[ver] = len(pk.vers)
	pk.vers = append(pk.vers, v)
}

func doYank(name, ver string, out *bufio.Writer) {
	k := -1
	p, ok := pkgIdx[name]
	if ok {
		if kk, ok2 := pkgs[p].idx[ver]; ok2 {
			k = kk
		}
	}
	if k < 0 {
		fmt.Fprintf(out, "error: no %s %s\n", name, ver)
		return
	}
	if pkgs[p].vers[k].yanked {
		fmt.Fprintf(out, "error: %s %s is yanked\n", name, ver)
		return
	}
	pkgs[p].vers[k].yanked = true
}

func doRequire(name, cons string) {
	p := getPkg(name)
	c := parseConstraint(cons)
	if i := findReq(p); i >= 0 {
		reqs[i].cons = c
		reqs[i].cache = cacheEntry{}
	} else {
		reqs = append(reqs, &Req{p: p, cons: c})
	}
}

func doDrop(name string, out *bufio.Writer) {
	i := -1
	if p, ok := pkgIdx[name]; ok {
		i = findReq(p)
	}
	if i < 0 {
		fmt.Fprintf(out, "error: %s is not required\n", name)
		return
	}
	reqs = append(reqs[:i], reqs[i+1:]...)
}

func doResolve(upgradeMode bool, out *bufio.Writer) {
	np := len(pkgs)
	gNp = np
	gWit = make([]int, np)
	instIdx := make([]int, np)
	for p := range instIdx {
		instIdx[p] = -1
	}
	for p, k := range installed {
		instIdx[p] = k
	}
	allowed := make([]uint64, np)
	for p := 0; p < np; p++ {
		for k, v := range pkgs[p].vers {
			if !v.yanked || (!upgradeMode && instIdx[p] == k) {
				allowed[p] |= uint64(1) << uint(k+1)
			}
		}
	}
	gEdges = make([][][]edge, np)
	for p := 0; p < np; p++ {
		gEdges[p] = make([][]edge, len(pkgs[p].vers))
		for k, v := range pkgs[p].vers {
			for _, dp := range v.deps {
				m := fitMask(dp.cons, dp.d, &dp.cache)
				if dp.opt {
					m |= 1
				}
				gEdges[p][k] = append(gEdges[p][k], edge{dp.d, m})
			}
		}
	}
	isReq := make([]bool, np)
	for _, r := range reqs {
		isReq[r.p] = true
	}
	base := func(k int) []uint64 {
		dom := make([]uint64, np)
		for p := range dom {
			dom[p] = allowed[p] | 1
		}
		for i := 0; i < k; i++ {
			r := reqs[i]
			dom[r.p] = fitMask(r.cons, r.p, &r.cache) & allowed[r.p]
		}
		return dom
	}
	for i := range reqs {
		if !search(base(i+1), make([]bool, np)) {
			fmt.Fprintf(out, "conflict %s\n", pkgs[reqs[i].p].name)
			return
		}
	}
	cur := base(len(reqs))
	search(cur, make([]bool, np))

	order := make([]int, 0, np)
	for _, r := range reqs {
		order = append(order, r.p)
	}
	var others []int
	for p := 0; p < np; p++ {
		if !isReq[p] {
			others = append(others, p)
		}
	}
	sort.Slice(others, func(i, j int) bool { return pkgs[others[i]].name < pkgs[others[j]].name })
	order = append(order, others...)

	for _, p := range order {
		var cands []int
		if !isReq[p] {
			cands = append(cands, 0)
		}
		vers := pkgs[p].vers
		idxs := make([]int, len(vers))
		for i := range idxs {
			idxs[i] = i
		}
		sort.Slice(idxs, func(i, j int) bool { return cmpV(vers[idxs[i]].v, vers[idxs[j]].v) > 0 })
		if !upgradeMode && instIdx[p] >= 0 {
			cands = append(cands, instIdx[p]+1)
		}
		for _, k := range idxs {
			if !upgradeMode && k == instIdx[p] {
				continue
			}
			cands = append(cands, k+1)
		}
		for _, c := range cands {
			bit := uint64(1) << uint(c)
			if cur[p]&bit == 0 {
				continue
			}
			if gWit[p] == c {
				cur[p] = bit
				break
			}
			trial := make([]uint64, np)
			copy(trial, cur)
			trial[p] = bit
			if search(trial, make([]bool, np)) {
				cur = trial
				break
			}
		}
	}

	newInst := make([]int, np)
	count := 0
	for p := 0; p < np; p++ {
		newInst[p] = -1
		if gWit[p] != 0 {
			newInst[p] = gWit[p] - 1
			count++
		}
	}
	fmt.Fprintf(out, "ok %d\n", count)
	names := make([]int, np)
	for i := range names {
		names[i] = i
	}
	sort.Slice(names, func(i, j int) bool { return pkgs[names[i]].name < pkgs[names[j]].name })
	for _, p := range names {
		old := instIdx[p]
		nw := newInst[p]
		switch {
		case old < 0 && nw >= 0:
			fmt.Fprintf(out, "+ %s %s\n", pkgs[p].name, pkgs[p].vers[nw].v.s)
		case old >= 0 && nw < 0:
			fmt.Fprintf(out, "- %s %s\n", pkgs[p].name, pkgs[p].vers[old].v.s)
		case old >= 0 && nw >= 0 && old != nw:
			fmt.Fprintf(out, "~ %s %s -> %s\n", pkgs[p].name, pkgs[p].vers[old].v.s, pkgs[p].vers[nw].v.s)
		}
	}
	installed = map[int]int{}
	for p, nw := range newInst {
		if nw >= 0 {
			installed[p] = nw
		}
	}
}

func doList(out *bufio.Writer) {
	if len(installed) == 0 {
		out.WriteString("nothing installed\n")
		return
	}
	keys := make([]int, 0, len(installed))
	for p := range installed {
		keys = append(keys, p)
	}
	sort.Slice(keys, func(i, j int) bool { return pkgs[keys[i]].name < pkgs[keys[j]].name })
	for _, p := range keys {
		pk := pkgs[p]
		cur := pk.vers[installed[p]]
		var who []string
		if findReq(p) >= 0 {
			who = append(who, "project")
		}
		for _, q := range keys {
			if q == p {
				continue
			}
			qv := pkgs[q].vers[installed[q]]
			for _, d := range qv.deps {
				if d.d == p {
					nm := pkgs[q].name
					if d.opt {
						nm += "?"
					}
					who = append(who, nm)
					break
				}
			}
		}
		w := "-"
		if len(who) > 0 {
			w = strings.Join(who, ",")
		}
		line := pk.name + " " + cur.v.s + " by " + w
		best := -1
		for j, v := range pk.vers {
			if !v.yanked && !v.v.preview && cmpV(v.v, cur.v) > 0 {
				if best < 0 || cmpV(v.v, pk.vers[best].v) > 0 {
					best = j
				}
			}
		}
		if best >= 0 {
			line += " (" + pk.vers[best].v.s + " available)"
		}
		out.WriteString(line + "\n")
	}
}

func main() {
	sc := bufio.NewScanner(os.Stdin)
	sc.Buffer(make([]byte, 1<<16), 1<<22)
	out := bufio.NewWriter(os.Stdout)
	defer out.Flush()
	for sc.Scan() {
		f := strings.Fields(sc.Text())
		if len(f) == 0 {
			continue
		}
		switch f[0] {
		case "publish":
			if len(f) >= 3 {
				doPublish(f[1:], out)
			}
		case "yank":
			if len(f) >= 3 {
				doYank(f[1], f[2], out)
			}
		case "require":
			if len(f) >= 3 {
				doRequire(f[1], f[2])
			}
		case "drop":
			if len(f) >= 2 {
				doDrop(f[1], out)
			}
		case "resolve":
			doResolve(false, out)
		case "upgrade":
			doResolve(true, out)
		case "list":
			doList(out)
		}
	}
}
```