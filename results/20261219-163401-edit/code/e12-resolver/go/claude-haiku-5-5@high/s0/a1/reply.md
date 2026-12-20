The change is in three places: `publish` accepts `DEP?@CONSTRAINT` and records the dependency as optional, the solver only applies an optional dependency's constraint when that package is in the set (and never makes it needed), and `list` appends `?` to optional dependers. I traced the example by hand and it gives the expected output, including the final `conflict theme`. I have not compiled or run the program.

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
	tagAlpha = 0
	tagBeta  = 1
	tagRc    = 2
	tagNone  = 3
)

type Ver struct {
	a, b, c, tag, n int
	s               string
}

func mkVer(a, b, c int) Ver {
	return Ver{a: a, b: b, c: c, tag: tagNone}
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

func cmpVer(x, y Ver) int {
	if r := cmpInt(x.a, y.a); r != 0 {
		return r
	}
	if r := cmpInt(x.b, y.b); r != 0 {
		return r
	}
	if r := cmpInt(x.c, y.c); r != 0 {
		return r
	}
	if r := cmpInt(x.tag, y.tag); r != 0 {
		return r
	}
	return cmpInt(x.n, y.n)
}

func parseVer(s string) (Ver, bool) {
	v := Ver{s: s, tag: tagNone}
	core := s
	pre := ""
	hasPre := false
	if i := strings.IndexByte(s, '-'); i >= 0 {
		core = s[:i]
		pre = s[i+1:]
		hasPre = true
	}
	parts := strings.Split(core, ".")
	if len(parts) != 3 {
		return v, false
	}
	var nums [3]int
	for i, p := range parts {
		x, err := strconv.Atoi(p)
		if err != nil {
			return v, false
		}
		nums[i] = x
	}
	v.a, v.b, v.c = nums[0], nums[1], nums[2]
	if !hasPre {
		return v, true
	}
	pp := strings.Split(pre, ".")
	if len(pp) != 2 {
		return v, false
	}
	switch pp[0] {
	case "alpha":
		v.tag = tagAlpha
	case "beta":
		v.tag = tagBeta
	case "rc":
		v.tag = tagRc
	default:
		return v, false
	}
	x, err := strconv.Atoi(pp[1])
	if err != nil {
		return v, false
	}
	v.n = x
	return v, true
}

type Cond struct {
	op   int
	v    Ver
	hasV bool
}

type Cons [][]Cond

func parseCond(s string) Cond {
	if s == "*" {
		return Cond{op: 0}
	}
	var op int
	var rest string
	switch {
	case strings.HasPrefix(s, "!="):
		op, rest = 2, s[2:]
	case strings.HasPrefix(s, "<="):
		op, rest = 4, s[2:]
	case strings.HasPrefix(s, ">="):
		op, rest = 6, s[2:]
	case s[0] == '=':
		op, rest = 1, s[1:]
	case s[0] == '<':
		op, rest = 3, s[1:]
	case s[0] == '>':
		op, rest = 5, s[1:]
	case s[0] == '~':
		op, rest = 7, s[1:]
	case s[0] == '^':
		op, rest = 8, s[1:]
	}
	v, _ := parseVer(rest)
	return Cond{op: op, v: v, hasV: true}
}

func parseCons(s string) Cons {
	var res Cons
	for _, alt := range strings.Split(s, "||") {
		var conds []Cond
		for _, c := range strings.Split(alt, ",") {
			conds = append(conds, parseCond(c))
		}
		res = append(res, conds)
	}
	return res
}

func condTrue(c Cond, v Ver) bool {
	switch c.op {
	case 0:
		return true
	case 1:
		return cmpVer(v, c.v) == 0
	case 2:
		return cmpVer(v, c.v) != 0
	case 3:
		return cmpVer(v, c.v) < 0
	case 4:
		return cmpVer(v, c.v) <= 0
	case 5:
		return cmpVer(v, c.v) > 0
	case 6:
		return cmpVer(v, c.v) >= 0
	case 7:
		return cmpVer(v, c.v) >= 0 && cmpVer(v, mkVer(c.v.a, c.v.b+1, 0)) < 0
	case 8:
		var up Ver
		if c.v.a > 0 {
			up = mkVer(c.v.a+1, 0, 0)
		} else if c.v.b > 0 {
			up = mkVer(0, c.v.b+1, 0)
		} else {
			up = mkVer(0, 0, c.v.c+1)
		}
		return cmpVer(v, c.v) >= 0 && cmpVer(v, up) < 0
	}
	return false
}

func fits(v Ver, cons Cons) bool {
	for _, alt := range cons {
		ok := true
		for _, c := range alt {
			if !condTrue(c, v) {
				ok = false
				break
			}
		}
		if !ok {
			continue
		}
		if v.tag != tagNone {
			found := false
			for _, c := range alt {
				if c.hasV && c.v.tag != tagNone && c.v.a == v.a && c.v.b == v.b && c.v.c == v.c {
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

type Dep struct {
	pkg  int
	cons Cons
	mask uint64
	opt  bool
}

type PV struct {
	v      Ver
	yanked bool
	deps   []Dep
}

type Pkg struct {
	name string
	vers []PV
	inst int
}

type Req struct {
	pkg  int
	cons Cons
	mask uint64
}

var (
	pkgs []*Pkg
	ids  = map[string]int{}
	reqs []Req
	base []uint64
)

func getPkg(name string) int {
	if id, ok := ids[name]; ok {
		return id
	}
	pkgs = append(pkgs, &Pkg{name: name, inst: -1})
	ids[name] = len(pkgs) - 1
	return len(pkgs) - 1
}

func fitMask(p *Pkg, cons Cons) uint64 {
	var m uint64
	for i, pv := range p.vers {
		if fits(pv.v, cons) {
			m |= uint64(1) << uint(i)
		}
	}
	return m
}

func dfs(assign []int, init []uint64, nreq int, fixed []int) bool {
	n := len(pkgs)
	needed := make([]bool, n)
	allowed := make([]uint64, n)
	copy(allowed, init)
	for i := 0; i < nreq; i++ {
		r := &reqs[i]
		needed[r.pkg] = true
		allowed[r.pkg] &= r.mask
	}
	for p := 0; p < n; p++ {
		if fixed[p] >= 0 {
			needed[p] = true
		}
	}
	// mandatory dependencies make packages needed
	for p := 0; p < n; p++ {
		if assign[p] >= 0 {
			for _, d := range pkgs[p].vers[assign[p]].deps {
				if !d.opt {
					needed[d.pkg] = true
					allowed[d.pkg] &= d.mask
				}
			}
		}
	}
	// optional dependencies restrict only packages that are in the set
	for p := 0; p < n; p++ {
		if assign[p] >= 0 {
			for _, d := range pkgs[p].vers[assign[p]].deps {
				if d.opt && needed[d.pkg] {
					allowed[d.pkg] &= d.mask
				}
			}
		}
	}
	best, bestCnt := -1, 1000
	for p := 0; p < n; p++ {
		if !needed[p] {
			continue
		}
		if assign[p] >= 0 {
			if (allowed[p]>>uint(assign[p]))&1 == 0 {
				return false
			}
			continue
		}
		c := bits.OnesCount64(allowed[p])
		if c == 0 {
			return false
		}
		if c < bestCnt {
			best, bestCnt = p, c
		}
	}
	if best < 0 {
		return true
	}
	m := allowed[best]
	for m != 0 {
		i := bits.TrailingZeros64(m)
		m &= m - 1
		assign[best] = i
		if dfs(assign, init, nreq, fixed) {
			return true
		}
	}
	assign[best] = -1
	return false
}

// fixed[p]: -1 undecided, -2 absent, >=0 version index
func check(nreq int, fixed []int) bool {
	n := len(pkgs)
	assign := make([]int, n)
	init := make([]uint64, n)
	for p := 0; p < n; p++ {
		assign[p] = -1
		switch {
		case fixed[p] == -1:
			init[p] = base[p]
		case fixed[p] == -2:
			init[p] = 0
		default:
			init[p] = base[p] & (uint64(1) << uint(fixed[p]))
		}
	}
	return dfs(assign, init, nreq, fixed)
}

func doResolve(upgrade bool, out *bufio.Writer) {
	n := len(pkgs)
	for _, p := range pkgs {
		for i := range p.vers {
			for j := range p.vers[i].deps {
				d := &p.vers[i].deps[j]
				d.mask = fitMask(pkgs[d.pkg], d.cons)
			}
		}
	}
	for i := range reqs {
		reqs[i].mask = fitMask(pkgs[reqs[i].pkg], reqs[i].cons)
	}
	base = make([]uint64, n)
	desc := make([][]int, n)
	for p := 0; p < n; p++ {
		pk := pkgs[p]
		for i := range pk.vers {
			if !pk.vers[i].yanked || (!upgrade && pk.inst == i) {
				base[p] |= uint64(1) << uint(i)
			}
		}
		var idx []int
		for i := range pk.vers {
			if (base[p]>>uint(i))&1 == 1 {
				idx = append(idx, i)
			}
		}
		sort.Slice(idx, func(x, y int) bool {
			return cmpVer(pk.vers[idx[x]].v, pk.vers[idx[y]].v) > 0
		})
		desc[p] = idx
	}
	isReq := make([]bool, n)
	for _, r := range reqs {
		isReq[r.pkg] = true
	}
	allMinus := make([]int, n)
	for i := range allMinus {
		allMinus[i] = -1
	}
	if !check(len(reqs), allMinus) {
		for i := 1; i <= len(reqs); i++ {
			if !check(i, allMinus) {
				fmt.Fprintf(out, "conflict %s\n", pkgs[reqs[i-1].pkg].name)
				return
			}
		}
		return
	}
	order := []int{}
	for _, r := range reqs {
		order = append(order, r.pkg)
	}
	others := []int{}
	for p := 0; p < n; p++ {
		if !isReq[p] {
			others = append(others, p)
		}
	}
	sort.Slice(others, func(a, b int) bool {
		return pkgs[others[a]].name < pkgs[others[b]].name
	})
	order = append(order, others...)

	fixed := append([]int(nil), allMinus...)
	for _, p := range order {
		pk := pkgs[p]
		var vals []int
		if !isReq[p] {
			vals = append(vals, -2)
		}
		usedInst := -1
		if !upgrade && pk.inst >= 0 && (base[p]>>uint(pk.inst))&1 == 1 {
			vals = append(vals, pk.inst)
			usedInst = pk.inst
		}
		for _, i := range desc[p] {
			if i != usedInst {
				vals = append(vals, i)
			}
		}
		found := false
		for _, v := range vals {
			fixed[p] = v
			if check(len(reqs), fixed) {
				found = true
				break
			}
		}
		if !found {
			fixed[p] = -2
		}
	}
	newInst := make([]int, n)
	cnt := 0
	for p := 0; p < n; p++ {
		if fixed[p] >= 0 {
			newInst[p] = fixed[p]
			cnt++
		} else {
			newInst[p] = -1
		}
	}
	byName := make([]int, n)
	for i := range byName {
		byName[i] = i
	}
	sort.Slice(byName, func(a, b int) bool {
		return pkgs[byName[a]].name < pkgs[byName[b]].name
	})
	var lines []string
	for _, p := range byName {
		old, nw := pkgs[p].inst, newInst[p]
		if old == nw {
			continue
		}
		name := pkgs[p].name
		switch {
		case old < 0:
			lines = append(lines, fmt.Sprintf("+ %s %s", name, pkgs[p].vers[nw].v.s))
		case nw < 0:
			lines = append(lines, fmt.Sprintf("- %s %s", name, pkgs[p].vers[old].v.s))
		default:
			lines = append(lines, fmt.Sprintf("~ %s %s -> %s", name, pkgs[p].vers[old].v.s, pkgs[p].vers[nw].v.s))
		}
	}
	fmt.Fprintf(out, "ok %d\n", cnt)
	for _, l := range lines {
		fmt.Fprintln(out, l)
	}
	for p := 0; p < n; p++ {
		pkgs[p].inst = newInst[p]
	}
}

func doList(out *bufio.Writer) {
	var inst []int
	for p := range pkgs {
		if pkgs[p].inst >= 0 {
			inst = append(inst, p)
		}
	}
	if len(inst) == 0 {
		fmt.Fprintln(out, "nothing installed")
		return
	}
	sort.Slice(inst, func(a, b int) bool {
		return pkgs[inst[a]].name < pkgs[inst[b]].name
	})
	for _, p := range inst {
		pk := pkgs[p]
		iv := pk.vers[pk.inst]
		var who []string
		for _, r := range reqs {
			if r.pkg == p {
				who = append(who, "project")
				break
			}
		}
		for _, q := range inst {
			qk := pkgs[q]
			for _, d := range qk.vers[qk.inst].deps {
				if d.pkg == p {
					nm := qk.name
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
		line := fmt.Sprintf("%s %s by %s", pk.name, iv.v.s, w)
		best := -1
		for j, pv := range pk.vers {
			if pv.yanked || pv.v.tag != tagNone || cmpVer(pv.v, iv.v) <= 0 {
				continue
			}
			if best < 0 || cmpVer(pv.v, pk.vers[best].v) > 0 {
				best = j
			}
		}
		if best >= 0 {
			line += fmt.Sprintf(" (%s available)", pk.vers[best].v.s)
		}
		fmt.Fprintln(out, line)
	}
}

func main() {
	sc := bufio.NewScanner(os.Stdin)
	sc.Buffer(make([]byte, 1<<20), 1<<20)
	out := bufio.NewWriter(os.Stdout)
	defer out.Flush()

	for sc.Scan() {
		f := strings.Fields(sc.Text())
		if len(f) == 0 {
			continue
		}
		switch f[0] {
		case "publish":
			name := f[1]
			v, _ := parseVer(f[2])
			exists := false
			if pid, ok := ids[name]; ok {
				for _, pv := range pkgs[pid].vers {
					if cmpVer(pv.v, v) == 0 {
						exists = true
						break
					}
				}
			}
			if exists {
				fmt.Fprintf(out, "error: %s %s exists\n", name, f[2])
				break
			}
			pid := getPkg(name)
			pv := PV{v: v}
			for _, d := range f[3:] {
				i := strings.IndexByte(d, '@')
				dn := d[:i]
				opt := false
				if strings.HasSuffix(dn, "?") {
					opt = true
					dn = dn[:len(dn)-1]
				}
				cons := parseCons(d[i+1:])
				pv.deps = append(pv.deps, Dep{pkg: getPkg(dn), cons: cons, opt: opt})
			}
			pkgs[pid].vers = append(pkgs[pid].vers, pv)
		case "yank":
			pid, ok := ids[f[1]]
			v, _ := parseVer(f[2])
			idx := -1
			if ok {
				for i, pv := range pkgs[pid].vers {
					if cmpVer(pv.v, v) == 0 {
						idx = i
						break
					}
				}
			}
			if idx < 0 {
				fmt.Fprintf(out, "error: no %s %s\n", f[1], f[2])
			} else if pkgs[pid].vers[idx].yanked {
				fmt.Fprintf(out, "error: %s %s is yanked\n", f[1], f[2])
			} else {
				pkgs[pid].vers[idx].yanked = true
			}
		case "require":
			pid := getPkg(f[1])
			cons := parseCons(f[2])
			found := false
			for i := range reqs {
				if reqs[i].pkg == pid {
					reqs[i].cons = cons
					found = true
				}
			}
			if !found {
				reqs = append(reqs, Req{pkg: pid, cons: cons})
			}
		case "drop":
			pid, ok := ids[f[1]]
			idx := -1
			if ok {
				for i, r := range reqs {
					if r.pkg == pid {
						idx = i
					}
				}
			}
			if idx < 0 {
				fmt.Fprintf(out, "error: %s is not required\n", f[1])
			} else {
				reqs = append(reqs[:idx], reqs[idx+1:]...)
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