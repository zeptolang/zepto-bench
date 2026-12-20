This change adds optional dependencies (`DEP?@CONSTRAINT`) to the resolver. The edits are:

- **Parsing:** `publish` strips a trailing `?` from the dependency name and records it on the `Dep` struct.
- **Solver:** an optional dependency filters the candidate versions of its package but never marks it as needed. If that package ends up in the set, its version must fit. The reachability check only follows non-optional dependencies.
- **`list`:** optional dependents are shown with a `?` suffix in WHO, in the usual name order.

I traced the example's `resolve`, `require theme *` and `require theme >=2.0.0` steps by hand against this logic, but I have not compiled or run the program.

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

type V struct{ a, b, c, tag, n int }

func ci(x, y int) int {
	if x < y {
		return -1
	}
	if x > y {
		return 1
	}
	return 0
}

func cmpV(x, y V) int {
	if r := ci(x.a, y.a); r != 0 {
		return r
	}
	if r := ci(x.b, y.b); r != 0 {
		return r
	}
	if r := ci(x.c, y.c); r != 0 {
		return r
	}
	if r := ci(x.tag, y.tag); r != 0 {
		return r
	}
	return ci(x.n, y.n)
}

func (v V) prev() bool { return v.tag < 3 }

func atoi(s string) int {
	n, _ := strconv.Atoi(s)
	return n
}

func parseV(s string) V {
	var v V
	main := s
	v.tag = 3
	if i := strings.IndexByte(s, '-'); i >= 0 {
		main = s[:i]
		rest := s[i+1:]
		j := strings.IndexByte(rest, '.')
		switch rest[:j] {
		case "alpha":
			v.tag = 0
		case "beta":
			v.tag = 1
		case "rc":
			v.tag = 2
		}
		v.n = atoi(rest[j+1:])
	}
	p := strings.Split(main, ".")
	v.a = atoi(p[0])
	v.b = atoi(p[1])
	v.c = atoi(p[2])
	return v
}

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

type Cond struct {
	op    int
	v, up V
}

type Constraint struct {
	alts   [][]Cond
	fitGen int
	fit    []bool
}

var opPrefixes = []struct {
	pfx string
	op  int
}{
	{"!=", opNe}, {"<=", opLe}, {">=", opGe}, {"=", opEq},
	{"<", opLt}, {">", opGt}, {"~", opTilde}, {"^", opCaret},
}

func parseCond(s string) Cond {
	if s == "*" {
		return Cond{op: opAny}
	}
	for _, p := range opPrefixes {
		if strings.HasPrefix(s, p.pfx) {
			v := parseV(s[len(p.pfx):])
			cd := Cond{op: p.op, v: v}
			if p.op == opTilde {
				cd.up = V{v.a, v.b + 1, 0, 3, 0}
			} else if p.op == opCaret {
				if v.a > 0 {
					cd.up = V{v.a + 1, 0, 0, 3, 0}
				} else if v.b > 0 {
					cd.up = V{0, v.b + 1, 0, 3, 0}
				} else {
					cd.up = V{0, 0, v.c + 1, 3, 0}
				}
			}
			return cd
		}
	}
	return Cond{op: opAny}
}

func parseConstraint(s string) *Constraint {
	c := &Constraint{}
	for _, a := range strings.Split(s, "||") {
		var alt []Cond
		for _, cs := range strings.Split(a, ",") {
			alt = append(alt, parseCond(cs))
		}
		c.alts = append(c.alts, alt)
	}
	return c
}

func condTrue(x V, cd Cond) bool {
	switch cd.op {
	case opAny:
		return true
	case opEq:
		return cmpV(x, cd.v) == 0
	case opNe:
		return cmpV(x, cd.v) != 0
	case opLt:
		return cmpV(x, cd.v) < 0
	case opLe:
		return cmpV(x, cd.v) <= 0
	case opGt:
		return cmpV(x, cd.v) > 0
	case opGe:
		return cmpV(x, cd.v) >= 0
	case opTilde, opCaret:
		return cmpV(x, cd.v) >= 0 && cmpV(x, cd.up) < 0
	}
	return false
}

func fitsAlt(x V, alt []Cond) bool {
	for _, cd := range alt {
		if !condTrue(x, cd) {
			return false
		}
	}
	if x.prev() {
		ok := false
		for _, cd := range alt {
			if cd.op != opAny && cd.v.prev() && cd.v.a == x.a && cd.v.b == x.b && cd.v.c == x.c {
				ok = true
				break
			}
		}
		if !ok {
			return false
		}
	}
	return true
}

func fitsC(x V, c *Constraint) bool {
	for _, alt := range c.alts {
		if fitsAlt(x, alt) {
			return true
		}
	}
	return false
}

type Dep struct {
	pid int
	c   *Constraint
	opt bool
}

type Ver struct {
	v      V
	str    string
	yanked bool
	deps   []Dep
}

type Pkg struct {
	name string
	vers []*Ver
}

type Req struct {
	pid int
	c   *Constraint
}

var (
	out       *bufio.Writer
	pkgs      []*Pkg
	pidOf     = map[string]int{}
	reqs      []Req
	installed = map[int]*Ver{}
	gen       int
	dec       []int
	inst      []int
	resMode   bool
)

func getPid(name string) int {
	if id, ok := pidOf[name]; ok {
		return id
	}
	pkgs = append(pkgs, &Pkg{name: name})
	pidOf[name] = len(pkgs) - 1
	return len(pkgs) - 1
}

func ensureFit(c *Constraint, p *Pkg) {
	if c.fitGen == gen {
		return
	}
	c.fitGen = gen
	c.fit = make([]bool, len(p.vers))
	for i, v := range p.vers {
		c.fit[i] = fitsC(v.v, c)
	}
}

func doPublish(tok []string) {
	name, vs := tok[1], tok[2]
	pid := getPid(name)
	v := parseV(vs)
	for _, x := range pkgs[pid].vers {
		if cmpV(x.v, v) == 0 {
			fmt.Fprintf(out, "error: %s %s exists\n", name, vs)
			return
		}
	}
	ver := &Ver{v: v, str: vs}
	for _, t := range tok[3:] {
		i := strings.IndexByte(t, '@')
		nm := t[:i]
		opt := false
		if strings.HasSuffix(nm, "?") {
			opt = true
			nm = nm[:len(nm)-1]
		}
		dp := getPid(nm)
		ver.deps = append(ver.deps, Dep{pid: dp, c: parseConstraint(t[i+1:]), opt: opt})
	}
	vers := pkgs[pid].vers
	idx := sort.Search(len(vers), func(i int) bool { return cmpV(vers[i].v, v) > 0 })
	vers = append(vers, nil)
	copy(vers[idx+1:], vers[idx:])
	vers[idx] = ver
	pkgs[pid].vers = vers
}

func doYank(name, vs string) {
	v := parseV(vs)
	if pid, ok := pidOf[name]; ok {
		for _, x := range pkgs[pid].vers {
			if cmpV(x.v, v) == 0 {
				if x.yanked {
					fmt.Fprintf(out, "error: %s %s is yanked\n", name, vs)
				} else {
					x.yanked = true
				}
				return
			}
		}
	}
	fmt.Fprintf(out, "error: no %s %s\n", name, vs)
}

func doRequire(name, cs string) {
	pid := getPid(name)
	c := parseConstraint(cs)
	for i := range reqs {
		if reqs[i].pid == pid {
			reqs[i].c = c
			return
		}
	}
	reqs = append(reqs, Req{pid, c})
}

func doDrop(name string) {
	if pid, ok := pidOf[name]; ok {
		for i, r := range reqs {
			if r.pid == pid {
				reqs = append(reqs[:i], reqs[i+1:]...)
				return
			}
		}
	}
	fmt.Fprintf(out, "error: %s is not required\n", name)
}

func baseCands(p int) []int {
	d := dec[p]
	if d == -1 {
		return nil
	}
	vers := pkgs[p].vers
	var outc []int
	if d >= 0 {
		if !vers[d].yanked || (resMode && inst[p] == d) {
			outc = []int{d}
		}
		return outc
	}
	for v := range vers {
		if !vers[v].yanked || (resMode && inst[p] == v) {
			outc = append(outc, v)
		}
	}
	return outc
}

type state struct {
	cand   [][]int
	needed []bool
	asg    []int
}

func dfs(st *state) (bool, []int) {
	np := len(st.asg)
	bestP := -1
	for p := 0; p < np; p++ {
		if st.needed[p] && st.asg[p] < 0 {
			if len(st.cand[p]) == 0 {
				return false, nil
			}
			if bestP < 0 || len(st.cand[p]) < len(st.cand[bestP]) {
				bestP = p
			}
		}
	}
	pot := make([]bool, np)
	var queue []int
	for p := 0; p < np; p++ {
		if st.needed[p] {
			pot[p] = true
			queue = append(queue, p)
		}
	}
	for qi := 0; qi < len(queue); qi++ {
		q := queue[qi]
		var vs []int
		if st.asg[q] >= 0 {
			vs = []int{st.asg[q]}
		} else {
			vs = st.cand[q]
		}
		for _, v := range vs {
			for _, d := range pkgs[q].vers[v].deps {
				if d.opt {
					continue
				}
				if !pot[d.pid] {
					pot[d.pid] = true
					queue = append(queue, d.pid)
				}
			}
		}
	}
	for p := 0; p < np; p++ {
		if dec[p] >= 0 && !pot[p] {
			return false, nil
		}
	}
	if bestP < 0 {
		return true, st.asg
	}
	cands := st.cand[bestP]
	for i := len(cands) - 1; i >= 0; i-- {
		v := cands[i]
		ch := &state{
			cand:   append([][]int(nil), st.cand...),
			needed: append([]bool(nil), st.needed...),
			asg:    append([]int(nil), st.asg...),
		}
		ch.asg[bestP] = v
		ch.cand[bestP] = []int{v}
		dead := false
		for _, d := range pkgs[bestP].vers[v].deps {
			ensureFit(d.c, pkgs[d.pid])
			var nl []int
			for _, u := range ch.cand[d.pid] {
				if d.c.fit[u] {
					nl = append(nl, u)
				}
			}
			ch.cand[d.pid] = nl
			if d.opt {
				if len(nl) == 0 && ch.asg[d.pid] >= 0 {
					dead = true
				}
				continue
			}
			ch.needed[d.pid] = true
			if len(nl) == 0 {
				dead = true
			}
		}
		if dead {
			continue
		}
		if ok, r := dfs(ch); ok {
			return true, r
		}
	}
	return false, nil
}

func feasible(k int) (bool, []int) {
	np := len(pkgs)
	st := &state{cand: make([][]int, np), needed: make([]bool, np), asg: make([]int, np)}
	for p := 0; p < np; p++ {
		st.asg[p] = -1
		st.cand[p] = baseCands(p)
	}
	for i := 0; i < k; i++ {
		p := reqs[i].pid
		st.needed[p] = true
		ensureFit(reqs[i].c, pkgs[p])
		var nl []int
		for _, u := range st.cand[p] {
			if reqs[i].c.fit[u] {
				nl = append(nl, u)
			}
		}
		st.cand[p] = nl
	}
	return dfs(st)
}

func doResolve(upgrade bool) {
	gen++
	resMode = !upgrade
	np := len(pkgs)
	inst = make([]int, np)
	for p := 0; p < np; p++ {
		inst[p] = -1
		if iv, ok := installed[p]; ok {
			for i, v := range pkgs[p].vers {
				if v == iv {
					inst[p] = i
					break
				}
			}
		}
	}
	dec = make([]int, np)
	for i := range dec {
		dec[i] = -2
	}
	ok, sol := feasible(len(reqs))
	if !ok {
		for k := 1; k <= len(reqs); k++ {
			if o, _ := feasible(k); !o {
				fmt.Fprintf(out, "conflict %s\n", pkgs[reqs[k-1].pid].name)
				return
			}
		}
		return
	}

	isReq := make([]bool, np)
	for _, r := range reqs {
		isReq[r.pid] = true
	}
	inClo := make([]bool, np)
	var stack []int
	for _, r := range reqs {
		if !inClo[r.pid] {
			inClo[r.pid] = true
			stack = append(stack, r.pid)
		}
	}
	for len(stack) > 0 {
		p := stack[len(stack)-1]
		stack = stack[:len(stack)-1]
		for _, v := range pkgs[p].vers {
			for _, d := range v.deps {
				if !inClo[d.pid] {
					inClo[d.pid] = true
					stack = append(stack, d.pid)
				}
			}
		}
	}
	var order []int
	for _, r := range reqs {
		order = append(order, r.pid)
	}
	var others []int
	for p := 0; p < np; p++ {
		if inClo[p] && !isReq[p] {
			others = append(others, p)
		}
	}
	sort.Slice(others, func(i, j int) bool { return pkgs[others[i]].name < pkgs[others[j]].name })
	order = append(order, others...)

	for _, p := range order {
		var pref []int
		if !isReq[p] {
			pref = append(pref, -1)
		}
		if resMode && inst[p] >= 0 {
			pref = append(pref, inst[p])
		}
		vers := pkgs[p].vers
		for v := len(vers) - 1; v >= 0; v-- {
			if resMode && v == inst[p] {
				continue
			}
			if vers[v].yanked {
				continue
			}
			pref = append(pref, v)
		}
		for _, val := range pref {
			if sol[p] == val {
				dec[p] = val
				break
			}
			dec[p] = val
			if o, s := feasible(len(reqs)); o {
				sol = s
				break
			}
			dec[p] = -2
		}
	}

	newInst := map[int]*Ver{}
	for p := 0; p < np; p++ {
		if sol[p] >= 0 {
			newInst[p] = pkgs[p].vers[sol[p]]
		}
	}
	var all []int
	seen := map[int]bool{}
	for p := range installed {
		if !seen[p] {
			seen[p] = true
			all = append(all, p)
		}
	}
	for p := range newInst {
		if !seen[p] {
			seen[p] = true
			all = append(all, p)
		}
	}
	sort.Slice(all, func(i, j int) bool { return pkgs[all[i]].name < pkgs[all[j]].name })
	var lines []string
	for _, p := range all {
		o, hadO := installed[p]
		n, hasN := newInst[p]
		name := pkgs[p].name
		switch {
		case !hadO && hasN:
			lines = append(lines, fmt.Sprintf("+ %s %s", name, n.str))
		case hadO && !hasN:
			lines = append(lines, fmt.Sprintf("- %s %s", name, o.str))
		case hadO && hasN && o != n:
			lines = append(lines, fmt.Sprintf("~ %s %s -> %s", name, o.str, n.str))
		}
	}
	fmt.Fprintf(out, "ok %d\n", len(newInst))
	for _, l := range lines {
		fmt.Fprintln(out, l)
	}
	installed = newInst
}

func doList() {
	if len(installed) == 0 {
		fmt.Fprintln(out, "nothing installed")
		return
	}
	var pids []int
	for p := range installed {
		pids = append(pids, p)
	}
	sort.Slice(pids, func(i, j int) bool { return pkgs[pids[i]].name < pkgs[pids[j]].name })
	isReq := map[int]bool{}
	for _, r := range reqs {
		isReq[r.pid] = true
	}
	for _, p := range pids {
		iv := installed[p]
		var who []string
		if isReq[p] {
			who = append(who, "project")
		}
		for _, q := range pids {
			for _, d := range installed[q].deps {
				if d.pid == p {
					s := pkgs[q].name
					if d.opt {
						s += "?"
					}
					who = append(who, s)
					break
				}
			}
		}
		w := "-"
		if len(who) > 0 {
			w = strings.Join(who, ",")
		}
		line := fmt.Sprintf("%s %s by %s", pkgs[p].name, iv.str, w)
		vers := pkgs[p].vers
		for i := len(vers) - 1; i >= 0; i-- {
			v := vers[i]
			if !v.yanked && !v.v.prev() && cmpV(v.v, iv.v) > 0 {
				line += fmt.Sprintf(" (%s available)", v.str)
				break
			}
		}
		fmt.Fprintln(out, line)
	}
}

func main() {
	sc := bufio.NewScanner(os.Stdin)
	sc.Buffer(make([]byte, 1<<20), 1<<20)
	out = bufio.NewWriter(os.Stdout)
	defer out.Flush()
	for sc.Scan() {
		tok := strings.Fields(sc.Text())
		if len(tok) == 0 {
			continue
		}
		switch tok[0] {
		case "publish":
			doPublish(tok)
		case "yank":
			doYank(tok[1], tok[2])
		case "require":
			doRequire(tok[1], tok[2])
		case "drop":
			doDrop(tok[1])
		case "resolve":
			doResolve(false)
		case "upgrade":
			doResolve(true)
		case "list":
			doList()
		}
	}
}
```