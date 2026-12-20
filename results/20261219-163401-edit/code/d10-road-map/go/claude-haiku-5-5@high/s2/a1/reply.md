```go
package main

import (
	"bufio"
	"fmt"
	"math"
	"os"
	"sort"
	"strconv"
	"strings"
)

const INF int64 = math.MaxInt64

type Road struct {
	a, b  int
	l     int64
	toll  bool
	open  bool
	limit int64 // 0 means no limit
}

type adjE struct {
	to int
	r  *Road
}

type item struct {
	d int64
	v int
}

type hp []item

func (h *hp) push(it item) {
	*h = append(*h, it)
	a := *h
	i := len(a) - 1
	for i > 0 {
		p := (i - 1) / 2
		if a[p].d <= a[i].d {
			break
		}
		a[p], a[i] = a[i], a[p]
		i = p
	}
}

func (h *hp) pop() item {
	a := *h
	top := a[0]
	n := len(a) - 1
	a[0] = a[n]
	a = a[:n]
	i := 0
	for {
		l := 2*i + 1
		if l >= n {
			break
		}
		sm := l
		if r := l + 1; r < n && a[r].d < a[l].d {
			sm = r
		}
		if a[i].d <= a[sm].d {
			break
		}
		a[i], a[sm] = a[sm], a[i]
		i = sm
	}
	*h = a
	return top
}

var names []string
var idx = map[string]int{}
var adj [][]adjE
var roads = map[[2]int]*Road{}
var par []int
var tin, low []int
var timer int
var bridges [][2]int

// gLoad is the load of the current question (0 = no load given)
var gLoad int64

type pair struct{ a, b string }

func key(a, b int) [2]int {
	if a > b {
		a, b = b, a
	}
	return [2]int{a, b}
}

// usable reports whether a road can be used with the current load.
func usable(r *Road) bool {
	return r.open && (r.limit == 0 || r.limit >= gLoad)
}

// splitLoad removes a trailing load=W token and returns it.
func splitLoad(f []string) ([]string, int64) {
	n := len(f)
	if n > 0 && strings.HasPrefix(f[n-1], "load=") {
		v, _ := strconv.ParseInt(f[n-1][5:], 10, 64)
		return f[:n-1], v
	}
	return f, 0
}

func addTown(s string) int {
	id := len(names)
	names = append(names, s)
	idx[s] = id
	adj = append(adj, nil)
	return id
}

func removeAdj(v, to int) {
	list := adj[v]
	for i := range list {
		if list[i].to == to {
			list[i] = list[len(list)-1]
			adj[v] = list[:len(list)-1]
			return
		}
	}
}

func find(x int) int {
	for par[x] != x {
		par[x] = par[par[x]]
		x = par[x]
	}
	return x
}

func union(a, b int) {
	a = find(a)
	b = find(b)
	if a != b {
		par[a] = b
	}
}

func routeCmd(w *bufio.Writer, A, B string, K int, unlimited bool) {
	ia, oka := idx[A]
	ib, okb := idx[B]
	if !oka {
		fmt.Fprintf(w, "error: unknown town %s\n", A)
		return
	}
	if !okb {
		fmt.Fprintf(w, "error: unknown town %s\n", B)
		return
	}
	if ia == ib {
		fmt.Fprintf(w, "0: %s\n", A)
		return
	}
	KK := K
	if unlimited {
		KK = 0
	}
	lay := KK + 1
	n := len(names) * lay
	D := make([]int64, n)
	for i := range D {
		D[i] = INF
	}
	fin := make([]bool, n)
	wOf := func(r *Road) int {
		if unlimited || !r.toll {
			return 0
		}
		return 1
	}
	h := hp{}
	for t := 0; t <= KK; t++ {
		s := ib*lay + t
		D[s] = 0
		h.push(item{0, s})
	}
	start := ia*lay + KK
	L := INF
	for len(h) > 0 {
		if h[0].d > L {
			break
		}
		it := h.pop()
		s := it.v
		if fin[s] || it.d != D[s] {
			continue
		}
		fin[s] = true
		if s == start {
			L = it.d
		}
		u := s / lay
		t := s % lay
		for _, e := range adj[u] {
			if !usable(e.r) {
				continue
			}
			nt := t + wOf(e.r)
			if nt > KK {
				continue
			}
			if e.r.l > INF-it.d {
				continue
			}
			nd := it.d + e.r.l
			ns := e.to*lay + nt
			if nd < D[ns] {
				D[ns] = nd
				h.push(item{nd, ns})
			}
		}
	}
	if L == INF {
		fmt.Fprintln(w, "no route")
		return
	}
	path := []string{A}
	v, t, d := ia, KK, L
	for v != ib {
		best, bestT, bestL := -1, 0, int64(0)
		for _, e := range adj[v] {
			if !usable(e.r) {
				continue
			}
			wt := wOf(e.r)
			if wt > t {
				continue
			}
			if e.r.l > d {
				continue
			}
			nt := t - wt
			ns := e.to*lay + nt
			if D[ns] != d-e.r.l {
				continue
			}
			if best == -1 || names[e.to] < names[best] {
				best, bestT, bestL = e.to, nt, e.r.l
			}
		}
		if best == -1 {
			break
		}
		path = append(path, names[best])
		v, t, d = best, bestT, d-bestL
	}
	fmt.Fprintf(w, "%d: %s\n", L, strings.Join(path, " > "))
}

func nearCmd(w *bufio.Writer, A string, lim int64) {
	ia, ok := idx[A]
	if !ok {
		fmt.Fprintf(w, "error: unknown town %s\n", A)
		return
	}
	n := len(names)
	dist := make([]int64, n)
	for i := range dist {
		dist[i] = INF
	}
	dist[ia] = 0
	h := hp{}
	h.push(item{0, ia})
	for len(h) > 0 {
		it := h.pop()
		if it.d != dist[it.v] {
			continue
		}
		for _, e := range adj[it.v] {
			if !usable(e.r) {
				continue
			}
			if e.r.l > lim-it.d {
				continue
			}
			nd := it.d + e.r.l
			if nd < dist[e.to] {
				dist[e.to] = nd
				h.push(item{nd, e.to})
			}
		}
	}
	type nd struct {
		name string
		d    int64
	}
	var res []nd
	for j := 0; j < n; j++ {
		if j != ia && dist[j] <= lim {
			res = append(res, nd{names[j], dist[j]})
		}
	}
	sort.Slice(res, func(i, j int) bool {
		if res[i].d != res[j].d {
			return res[i].d < res[j].d
		}
		return res[i].name < res[j].name
	})
	if len(res) == 0 {
		fmt.Fprintln(w, "none")
		return
	}
	parts := make([]string, len(res))
	for i, x := range res {
		parts[i] = fmt.Sprintf("%s=%d", x.name, x.d)
	}
	fmt.Fprintln(w, strings.Join(parts, " "))
}

func regionsCmd(w *bufio.Writer) {
	n := len(names)
	par = make([]int, n)
	for i := range par {
		par[i] = i
	}
	for _, r := range roads {
		if usable(r) {
			union(r.a, r.b)
		}
	}
	size := make([]int, n)
	minName := make([]string, n)
	for i := 0; i < n; i++ {
		r := find(i)
		size[r]++
		if minName[r] == "" || names[i] < minName[r] {
			minName[r] = names[i]
		}
	}
	type comp struct {
		size int
		name string
	}
	var cs []comp
	for i := 0; i < n; i++ {
		if find(i) == i {
			cs = append(cs, comp{size[i], minName[i]})
		}
	}
	sort.Slice(cs, func(i, j int) bool {
		if cs[i].size != cs[j].size {
			return cs[i].size > cs[j].size
		}
		return cs[i].name < cs[j].name
	})
	fmt.Fprintf(w, "regions %d:", len(cs))
	for _, c := range cs {
		fmt.Fprintf(w, " %d/%s", c.size, c.name)
	}
	fmt.Fprintln(w)
}

func dfs(u, p int) {
	timer++
	tin[u] = timer
	low[u] = timer
	for _, e := range adj[u] {
		if !usable(e.r) {
			continue
		}
		v := e.to
		if v == p {
			continue
		}
		if tin[v] != 0 {
			if tin[v] < low[u] {
				low[u] = tin[v]
			}
		} else {
			dfs(v, u)
			if low[v] < low[u] {
				low[u] = low[v]
			}
			if low[v] > tin[u] {
				bridges = append(bridges, [2]int{u, v})
			}
		}
	}
}

func criticalCmd(w *bufio.Writer) {
	n := len(names)
	tin = make([]int, n)
	low = make([]int, n)
	timer = 0
	bridges = nil
	for i := 0; i < n; i++ {
		if tin[i] == 0 {
			dfs(i, -1)
		}
	}
	var ps []pair
	for _, b := range bridges {
		a, c := names[b[0]], names[b[1]]
		if a > c {
			a, c = c, a
		}
		ps = append(ps, pair{a, c})
	}
	sort.Slice(ps, func(i, j int) bool {
		if ps[i].a != ps[j].a {
			return ps[i].a < ps[j].a
		}
		return ps[i].b < ps[j].b
	})
	if len(ps) == 0 {
		fmt.Fprintln(w, "none")
		return
	}
	parts := make([]string, len(ps))
	for i, p := range ps {
		parts[i] = p.a + "-" + p.b
	}
	fmt.Fprintln(w, strings.Join(parts, " "))
}

func networkCmd(w *bufio.Writer) {
	n := len(names)
	type rr struct {
		a, b int
		l    int64
	}
	var list []rr
	for _, r := range roads {
		if usable(r) {
			list = append(list, rr{r.a, r.b, r.l})
		}
	}
	sort.Slice(list, func(i, j int) bool { return list[i].l < list[j].l })
	par = make([]int, n)
	for i := range par {
		par[i] = i
	}
	var total int64
	cnt := 0
	for _, x := range list {
		if find(x.a) != find(x.b) {
			union(x.a, x.b)
			total += x.l
			cnt++
		}
	}
	fmt.Fprintf(w, "network %d %d\n", cnt, total)
}

func main() {
	sc := bufio.NewScanner(os.Stdin)
	sc.Buffer(make([]byte, 1<<20), 1<<20)
	w := bufio.NewWriter(os.Stdout)
	defer w.Flush()
	for sc.Scan() {
		f := strings.Fields(sc.Text())
		if len(f) == 0 {
			continue
		}
		gLoad = 0
		switch f[0] {
		case "town":
			if len(f) < 2 {
				continue
			}
			if _, ok := idx[f[1]]; ok {
				fmt.Fprintf(w, "error: town %s exists\n", f[1])
			} else {
				addTown(f[1])
			}
		case "road":
			if len(f) < 4 {
				continue
			}
			A, B := f[1], f[2]
			l, err := strconv.ParseInt(f[3], 10, 64)
			if err != nil {
				continue
			}
			toll := false
			var limit int64
			for _, t := range f[4:] {
				if t == "toll" {
					toll = true
				} else if strings.HasPrefix(t, "limit=") {
					if v, err := strconv.ParseInt(t[6:], 10, 64); err == nil {
						limit = v
					}
				}
			}
			if A == B {
				fmt.Fprintln(w, "error: same town")
				continue
			}
			ia, oka := idx[A]
			ib, okb := idx[B]
			if oka && okb {
				if _, ex := roads[key(ia, ib)]; ex {
					fmt.Fprintf(w, "error: road %s %s exists\n", A, B)
					continue
				}
			}
			if !oka {
				ia = addTown(A)
			}
			if !okb {
				ib = addTown(B)
			}
			r := &Road{a: ia, b: ib, l: l, toll: toll, open: true, limit: limit}
			roads[key(ia, ib)] = r
			adj[ia] = append(adj[ia], adjE{ib, r})
			adj[ib] = append(adj[ib], adjE{ia, r})
		case "limit":
			if len(f) < 4 {
				continue
			}
			A, B := f[1], f[2]
			ia, oka := idx[A]
			ib, okb := idx[B]
			var r *Road
			if oka && okb {
				r = roads[key(ia, ib)]
			}
			if r == nil {
				fmt.Fprintf(w, "error: no road %s %s\n", A, B)
				continue
			}
			if f[3] == "none" {
				r.limit = 0
			} else {
				v, err := strconv.ParseInt(f[3], 10, 64)
				if err != nil {
					continue
				}
				r.limit = v
			}
		case "remove", "close", "open":
			if len(f) < 3 {
				continue
			}
			A, B := f[1], f[2]
			ia, oka := idx[A]
			ib, okb := idx[B]
			var r *Road
			if oka && okb {
				r = roads[key(ia, ib)]
			}
			if r == nil {
				fmt.Fprintf(w, "error: no road %s %s\n", A, B)
				continue
			}
			switch f[0] {
			case "remove":
				delete(roads, key(ia, ib))
				removeAdj(ia, ib)
				removeAdj(ib, ia)
			case "close":
				if !r.open {
					fmt.Fprintf(w, "error: road %s %s is closed\n", A, B)
				} else {
					r.open = false
				}
			case "open":
				if r.open {
					fmt.Fprintf(w, "error: road %s %s is open\n", A, B)
				} else {
					r.open = true
				}
			}
		case "route":
			f, gLoad = splitLoad(f)
			if len(f) < 3 {
				continue
			}
			if len(f) == 3 {
				routeCmd(w, f[1], f[2], 0, true)
			} else {
				K, _ := strconv.Atoi(f[3])
				routeCmd(w, f[1], f[2], K, false)
			}
		case "near":
			f, gLoad = splitLoad(f)
			if len(f) < 3 {
				continue
			}
			lim, _ := strconv.ParseInt(f[2], 10, 64)
			nearCmd(w, f[1], lim)
		case "regions":
			f, gLoad = splitLoad(f)
			regionsCmd(w)
		case "critical":
			f, gLoad = splitLoad(f)
			criticalCmd(w)
		case "network":
			f, gLoad = splitLoad(f)
			networkCmd(w)
		}
	}
}
```