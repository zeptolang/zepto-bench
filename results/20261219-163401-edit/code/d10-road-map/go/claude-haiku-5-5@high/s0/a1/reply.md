The change adds an optional weight limit to roads and a `load=W` filter to the five questions. A road is usable when it is open and either has no limit or its limit is at least the load. I did this by setting a global `curLoad` in `main` (0 when no `load=` token is given) and checking a `usable` helper wherever the old code checked `closed`. I traced the second example by hand and it matches the expected output.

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

type Edge struct {
	length int64
	toll   bool
	closed bool
	limit  int64 // 0 means no limit
}

var (
	ids     = map[string]int{}
	names   []string
	adj     []map[int]*Edge
	tin     []int
	low     []int
	timer   int
	bridge  [][2]string
	curLoad int64 // 0 when no load given
)

const inf = int64(math.MaxInt64)

// usable reports whether the road can be used for the current query.
func usable(e *Edge) bool {
	return !e.closed && (e.limit == 0 || e.limit >= curLoad)
}

func addTown(s string) int {
	id := len(names)
	ids[s] = id
	names = append(names, s)
	adj = append(adj, map[int]*Edge{})
	return id
}

type item struct {
	d int64
	s int
}

func push(h *[]item, it item) {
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

func pop(h *[]item) item {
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
		m := l
		if r := l + 1; r < n && a[r].d < a[l].d {
			m = r
		}
		if a[i].d <= a[m].d {
			break
		}
		a[i], a[m] = a[m], a[i]
		i = m
	}
	*h = a
	return top
}

func route(a, b, K int) string {
	if a == b {
		return "0: " + names[a]
	}
	limited := K >= 0
	layers := 1
	if limited {
		layers = K + 1
	}
	N := len(names) * layers
	D := make([]int64, N)
	for i := range D {
		D[i] = inf
	}
	var h []item
	for s := 0; s < layers; s++ {
		D[b*layers+s] = 0
		push(&h, item{0, b*layers + s})
	}
	for len(h) > 0 {
		it := pop(&h)
		if it.d > D[it.s] {
			continue
		}
		u := it.s / layers
		s := it.s % layers
		for v, e := range adj[u] {
			if !usable(e) {
				continue
			}
			x := 0
			if limited && e.toll {
				x = 1
			}
			t := s - x
			if t < 0 {
				continue
			}
			if e.length > inf-it.d {
				continue
			}
			nd := it.d + e.length
			idx := v*layers + t
			if nd < D[idx] {
				D[idx] = nd
				push(&h, item{nd, idx})
			}
		}
	}
	if D[a*layers] == inf {
		return "no route"
	}
	total := D[a*layers]
	path := []string{names[a]}
	v, t := a, 0
	for v != b {
		cur := D[v*layers+t]
		best, bt := -1, 0
		for u, e := range adj[v] {
			if !usable(e) {
				continue
			}
			x := 0
			if limited && e.toll {
				x = 1
			}
			nt := t + x
			if nt >= layers {
				continue
			}
			du := D[u*layers+nt]
			if du == inf || du > cur {
				continue
			}
			if e.length != cur-du {
				continue
			}
			if best == -1 || names[u] < names[best] {
				best = u
				bt = nt
			}
		}
		if best == -1 {
			break
		}
		v, t = best, bt
		path = append(path, names[v])
	}
	return fmt.Sprintf("%d: %s", total, strings.Join(path, " > "))
}

func near(a int, lim int64) string {
	n := len(names)
	dist := make([]int64, n)
	for i := range dist {
		dist[i] = inf
	}
	dist[a] = 0
	h := []item{{0, a}}
	for len(h) > 0 {
		it := pop(&h)
		if it.d > dist[it.s] {
			continue
		}
		if it.d > lim {
			break
		}
		for v, e := range adj[it.s] {
			if !usable(e) {
				continue
			}
			nd := it.d + e.length
			if nd < dist[v] {
				dist[v] = nd
				push(&h, item{nd, v})
			}
		}
	}
	type rec struct {
		d    int64
		name string
	}
	var res []rec
	for v := 0; v < n; v++ {
		if v != a && dist[v] <= lim {
			res = append(res, rec{dist[v], names[v]})
		}
	}
	if len(res) == 0 {
		return "none"
	}
	sort.Slice(res, func(i, j int) bool {
		if res[i].d != res[j].d {
			return res[i].d < res[j].d
		}
		return res[i].name < res[j].name
	})
	parts := make([]string, len(res))
	for i, r := range res {
		parts[i] = fmt.Sprintf("%s=%d", r.name, r.d)
	}
	return strings.Join(parts, " ")
}

func regions() string {
	n := len(names)
	comp := make([]int, n)
	for i := range comp {
		comp[i] = -1
	}
	type cinfo struct {
		size int
		min  int
	}
	var comps []cinfo
	for s := 0; s < n; s++ {
		if comp[s] != -1 {
			continue
		}
		id := len(comps)
		info := cinfo{0, s}
		queue := []int{s}
		comp[s] = id
		for len(queue) > 0 {
			u := queue[len(queue)-1]
			queue = queue[:len(queue)-1]
			info.size++
			if names[u] < names[info.min] {
				info.min = u
			}
			for v, e := range adj[u] {
				if !usable(e) || comp[v] != -1 {
					continue
				}
				comp[v] = id
				queue = append(queue, v)
			}
		}
		comps = append(comps, info)
	}
	sort.Slice(comps, func(i, j int) bool {
		if comps[i].size != comps[j].size {
			return comps[i].size > comps[j].size
		}
		return names[comps[i].min] < names[comps[j].min]
	})
	var sb strings.Builder
	fmt.Fprintf(&sb, "regions %d:", len(comps))
	for _, c := range comps {
		fmt.Fprintf(&sb, " %d/%s", c.size, names[c.min])
	}
	return sb.String()
}

func dfs(u, p int) {
	tin[u] = timer
	low[u] = timer
	timer++
	for v, e := range adj[u] {
		if !usable(e) || v == p {
			continue
		}
		if tin[v] >= 0 {
			if tin[v] < low[u] {
				low[u] = tin[v]
			}
		} else {
			dfs(v, u)
			if low[v] < low[u] {
				low[u] = low[v]
			}
			if low[v] > tin[u] {
				x, y := names[u], names[v]
				if x > y {
					x, y = y, x
				}
				bridge = append(bridge, [2]string{x, y})
			}
		}
	}
}

func critical() string {
	n := len(names)
	tin = make([]int, n)
	low = make([]int, n)
	for i := range tin {
		tin[i] = -1
	}
	timer = 0
	bridge = nil
	for s := 0; s < n; s++ {
		if tin[s] == -1 {
			dfs(s, -1)
		}
	}
	if len(bridge) == 0 {
		return "none"
	}
	sort.Slice(bridge, func(i, j int) bool {
		if bridge[i][0] != bridge[j][0] {
			return bridge[i][0] < bridge[j][0]
		}
		return bridge[i][1] < bridge[j][1]
	})
	parts := make([]string, len(bridge))
	for i, b := range bridge {
		parts[i] = b[0] + "-" + b[1]
	}
	return strings.Join(parts, " ")
}

type kedge struct {
	l    int64
	u, v int
}

var par []int

func find(x int) int {
	for par[x] != x {
		par[x] = par[par[x]]
		x = par[x]
	}
	return x
}

func network() string {
	n := len(names)
	var edges []kedge
	for u := 0; u < n; u++ {
		for v, e := range adj[u] {
			if u < v && usable(e) {
				edges = append(edges, kedge{e.length, u, v})
			}
		}
	}
	sort.Slice(edges, func(i, j int) bool {
		return edges[i].l < edges[j].l
	})
	par = make([]int, n)
	for i := range par {
		par[i] = i
	}
	cnt := 0
	var sum int64
	for _, e := range edges {
		ru, rv := find(e.u), find(e.v)
		if ru != rv {
			par[ru] = rv
			cnt++
			sum += e.l
		}
	}
	return fmt.Sprintf("network %d %d", cnt, sum)
}

func lookup(a, b string) (int, int, *Edge) {
	ia, ok1 := ids[a]
	ib, ok2 := ids[b]
	if !ok1 || !ok2 {
		return 0, 0, nil
	}
	return ia, ib, adj[ia][ib]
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
		curLoad = 0
		if n := len(f); n > 0 && strings.HasPrefix(f[n-1], "load=") {
			curLoad, _ = strconv.ParseInt(f[n-1][5:], 10, 64)
			f = f[:n-1]
		}
		switch f[0] {
		case "town":
			if _, ok := ids[f[1]]; ok {
				fmt.Fprintf(w, "error: town %s exists\n", f[1])
			} else {
				addTown(f[1])
			}
		case "road":
			a, b := f[1], f[2]
			if a == b {
				fmt.Fprintln(w, "error: same town")
				continue
			}
			ia, oka := ids[a]
			ib, okb := ids[b]
			if oka && okb {
				if _, ex := adj[ia][ib]; ex {
					fmt.Fprintf(w, "error: road %s %s exists\n", a, b)
					continue
				}
			}
			if !oka {
				ia = addTown(a)
			}
			if !okb {
				ib = addTown(b)
			}
			l, _ := strconv.ParseInt(f[3], 10, 64)
			e := &Edge{length: l}
			for _, t := range f[4:] {
				if t == "toll" {
					e.toll = true
				} else if strings.HasPrefix(t, "limit=") {
					e.limit, _ = strconv.ParseInt(t[6:], 10, 64)
				}
			}
			adj[ia][ib] = e
			adj[ib][ia] = e
		case "remove":
			ia, ib, e := lookup(f[1], f[2])
			if e == nil {
				fmt.Fprintf(w, "error: no road %s %s\n", f[1], f[2])
				continue
			}
			delete(adj[ia], ib)
			delete(adj[ib], ia)
		case "close":
			_, _, e := lookup(f[1], f[2])
			if e == nil {
				fmt.Fprintf(w, "error: no road %s %s\n", f[1], f[2])
				continue
			}
			if e.closed {
				fmt.Fprintf(w, "error: road %s %s is closed\n", f[1], f[2])
				continue
			}
			e.closed = true
		case "open":
			_, _, e := lookup(f[1], f[2])
			if e == nil {
				fmt.Fprintf(w, "error: no road %s %s\n", f[1], f[2])
				continue
			}
			if !e.closed {
				fmt.Fprintf(w, "error: road %s %s is open\n", f[1], f[2])
				continue
			}
			e.closed = false
		case "limit":
			_, _, e := lookup(f[1], f[2])
			if e == nil {
				fmt.Fprintf(w, "error: no road %s %s\n", f[1], f[2])
				continue
			}
			if f[3] == "none" {
				e.limit = 0
			} else {
				e.limit, _ = strconv.ParseInt(f[3], 10, 64)
			}
		case "route":
			ia, ok := ids[f[1]]
			if !ok {
				fmt.Fprintf(w, "error: unknown town %s\n", f[1])
				continue
			}
			ib, ok2 := ids[f[2]]
			if !ok2 {
				fmt.Fprintf(w, "error: unknown town %s\n", f[2])
				continue
			}
			K := -1
			if len(f) >= 4 {
				K, _ = strconv.Atoi(f[3])
			}
			fmt.Fprintln(w, route(ia, ib, K))
		case "near":
			ia, ok := ids[f[1]]
			if !ok {
				fmt.Fprintf(w, "error: unknown town %s\n", f[1])
				continue
			}
			D, _ := strconv.ParseInt(f[2], 10, 64)
			fmt.Fprintln(w, near(ia, D))
		case "regions":
			fmt.Fprintln(w, regions())
		case "critical":
			fmt.Fprintln(w, critical())
		case "network":
			fmt.Fprintln(w, network())
		}
	}
}
```