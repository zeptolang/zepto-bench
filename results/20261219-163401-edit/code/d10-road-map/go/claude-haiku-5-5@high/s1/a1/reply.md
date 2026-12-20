```go
package main

import (
	"bufio"
	"container/heap"
	"fmt"
	"math"
	"os"
	"sort"
	"strconv"
	"strings"
)

type edge struct {
	w     int64
	toll  bool
	open  bool
	limit int64 // 0 means no limit
}

type item struct {
	d  int64
	st int
}

type pq []item

func (h pq) Len() int            { return len(h) }
func (h pq) Less(i, j int) bool  { return h[i].d < h[j].d }
func (h pq) Swap(i, j int)       { h[i], h[j] = h[j], h[i] }
func (h *pq) Push(x interface{}) { *h = append(*h, x.(item)) }
func (h *pq) Pop() interface{} {
	old := *h
	n := len(old)
	x := old[n-1]
	*h = old[:n-1]
	return x
}

var names []string
var idx = map[string]int{}
var adj []map[int]*edge

func getTown(s string) int {
	if i, ok := idx[s]; ok {
		return i
	}
	i := len(names)
	names = append(names, s)
	idx[s] = i
	adj = append(adj, map[int]*edge{})
	return i
}

func getEdge(a, b string) *edge {
	ia, oka := idx[a]
	ib, okb := idx[b]
	if !oka || !okb {
		return nil
	}
	if e, ok := adj[ia][ib]; ok {
		return e
	}
	return nil
}

// usable reports whether the road can be used with the given load (0 = no load).
func usable(e *edge, load int64) bool {
	return e.open && (e.limit == 0 || e.limit >= load)
}

// splitLoad removes a trailing load=W token, returning the rest and W (0 if absent).
func splitLoad(f []string) ([]string, int64) {
	if n := len(f); n > 0 && strings.HasPrefix(f[n-1], "load=") {
		w, _ := strconv.ParseInt(f[n-1][5:], 10, 64)
		return f[:n-1], w
	}
	return f, 0
}

func findRoute(a, b int, K int, unlimited bool, load int64) (int64, []string, bool) {
	L := K + 1
	if unlimited {
		L = 1
	}
	n := len(names)
	g := make([]int64, n*L)
	for i := range g {
		g[i] = math.MaxInt64
	}
	h := &pq{}
	for s := 0; s < L; s++ {
		g[b*L+s] = 0
		*h = append(*h, item{0, b*L + s})
	}
	heap.Init(h)
	cost := func(e *edge) int {
		if e.toll && !unlimited {
			return 1
		}
		return 0
	}
	for h.Len() > 0 {
		it := heap.Pop(h).(item)
		if it.d > g[it.st] {
			continue
		}
		v := it.st / L
		s := it.st % L
		for x, e := range adj[v] {
			if !usable(e, load) {
				continue
			}
			ns := s + cost(e)
			if ns >= L {
				continue
			}
			st := x*L + ns
			nd := it.d + e.w
			if nd < g[st] {
				g[st] = nd
				heap.Push(h, item{nd, st})
			}
		}
	}
	start := a*L + (L - 1)
	if g[start] == math.MaxInt64 {
		return 0, nil, false
	}
	cur := g[start]
	total := cur
	path := []string{names[a]}
	v, s := a, L-1
	for v != b {
		best := -1
		bestS := 0
		var bestW int64
		for x, e := range adj[v] {
			if !usable(e, load) {
				continue
			}
			t := cost(e)
			if t > s {
				continue
			}
			ns := s - t
			gx := g[x*L+ns]
			if gx == math.MaxInt64 {
				continue
			}
			if e.w+gx == cur {
				if best == -1 || names[x] < names[best] {
					best = x
					bestS = ns
					bestW = e.w
				}
			}
		}
		if best == -1 {
			break
		}
		cur -= bestW
		v = best
		s = bestS
		path = append(path, names[v])
	}
	return total, path, true
}

func distFrom(a int, load int64) []int64 {
	n := len(names)
	d := make([]int64, n)
	for i := range d {
		d[i] = math.MaxInt64
	}
	d[a] = 0
	h := &pq{{0, a}}
	for h.Len() > 0 {
		it := heap.Pop(h).(item)
		if it.d > d[it.st] {
			continue
		}
		for x, e := range adj[it.st] {
			if !usable(e, load) {
				continue
			}
			nd := it.d + e.w
			if nd < d[x] {
				d[x] = nd
				heap.Push(h, item{nd, x})
			}
		}
	}
	return d
}

func find(p []int, x int) int {
	for p[x] != x {
		p[x] = p[p[x]]
		x = p[x]
	}
	return x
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
		case "town":
			if _, ok := idx[f[1]]; ok {
				fmt.Fprintf(out, "error: town %s exists\n", f[1])
			} else {
				getTown(f[1])
			}
		case "road":
			A, B := f[1], f[2]
			if A == B {
				fmt.Fprintln(out, "error: same town")
				continue
			}
			if getEdge(A, B) != nil {
				fmt.Fprintf(out, "error: road %s %s exists\n", A, B)
				continue
			}
			ln, _ := strconv.ParseInt(f[3], 10, 64)
			toll := false
			var lim int64
			for _, t := range f[4:] {
				if t == "toll" {
					toll = true
				} else if strings.HasPrefix(t, "limit=") {
					lim, _ = strconv.ParseInt(t[6:], 10, 64)
				}
			}
			ia := getTown(A)
			ib := getTown(B)
			e := &edge{w: ln, toll: toll, open: true, limit: lim}
			adj[ia][ib] = e
			adj[ib][ia] = e
		case "limit":
			e := getEdge(f[1], f[2])
			if e == nil {
				fmt.Fprintf(out, "error: no road %s %s\n", f[1], f[2])
				continue
			}
			if f[3] == "none" {
				e.limit = 0
			} else {
				w, _ := strconv.ParseInt(f[3], 10, 64)
				e.limit = w
			}
		case "remove":
			ia, oka := idx[f[1]]
			ib, okb := idx[f[2]]
			if !oka || !okb || getEdge(f[1], f[2]) == nil {
				fmt.Fprintf(out, "error: no road %s %s\n", f[1], f[2])
				continue
			}
			delete(adj[ia], ib)
			delete(adj[ib], ia)
		case "close":
			e := getEdge(f[1], f[2])
			if e == nil {
				fmt.Fprintf(out, "error: no road %s %s\n", f[1], f[2])
				continue
			}
			if !e.open {
				fmt.Fprintf(out, "error: road %s %s is closed\n", f[1], f[2])
				continue
			}
			e.open = false
		case "open":
			e := getEdge(f[1], f[2])
			if e == nil {
				fmt.Fprintf(out, "error: no road %s %s\n", f[1], f[2])
				continue
			}
			if e.open {
				fmt.Fprintf(out, "error: road %s %s is open\n", f[1], f[2])
				continue
			}
			e.open = true
		case "route":
			f, load := splitLoad(f)
			ia, oka := idx[f[1]]
			if !oka {
				fmt.Fprintf(out, "error: unknown town %s\n", f[1])
				continue
			}
			ib, okb := idx[f[2]]
			if !okb {
				fmt.Fprintf(out, "error: unknown town %s\n", f[2])
				continue
			}
			K := 0
			unl := true
			if len(f) > 3 {
				K, _ = strconv.Atoi(f[3])
				unl = false
			}
			if ia == ib {
				fmt.Fprintf(out, "0: %s\n", f[1])
				continue
			}
			total, path, ok := findRoute(ia, ib, K, unl, load)
			if !ok {
				fmt.Fprintln(out, "no route")
			} else {
				fmt.Fprintf(out, "%d: %s\n", total, strings.Join(path, " > "))
			}
		case "near":
			f, load := splitLoad(f)
			ia, oka := idx[f[1]]
			if !oka {
				fmt.Fprintf(out, "error: unknown town %s\n", f[1])
				continue
			}
			D, _ := strconv.ParseInt(f[2], 10, 64)
			dist := distFrom(ia, load)
			type nd struct {
				name string
				d    int64
			}
			var list []nd
			for i := range names {
				if i == ia || dist[i] == math.MaxInt64 || dist[i] > D {
					continue
				}
				list = append(list, nd{names[i], dist[i]})
			}
			sort.Slice(list, func(i, j int) bool {
				if list[i].d != list[j].d {
					return list[i].d < list[j].d
				}
				return list[i].name < list[j].name
			})
			if len(list) == 0 {
				fmt.Fprintln(out, "none")
			} else {
				parts := make([]string, len(list))
				for i, x := range list {
					parts[i] = fmt.Sprintf("%s=%d", x.name, x.d)
				}
				fmt.Fprintln(out, strings.Join(parts, " "))
			}
		case "regions":
			_, load := splitLoad(f)
			n := len(names)
			if n == 0 {
				fmt.Fprintln(out, "regions 0:")
				continue
			}
			comp := make([]int, n)
			for i := range comp {
				comp[i] = -1
			}
			type reg struct {
				size int
				name string
			}
			var regs []reg
			for i := 0; i < n; i++ {
				if comp[i] != -1 {
					continue
				}
				id := len(regs)
				comp[i] = id
				stack := []int{i}
				size := 0
				minName := names[i]
				for len(stack) > 0 {
					v := stack[len(stack)-1]
					stack = stack[:len(stack)-1]
					size++
					if names[v] < minName {
						minName = names[v]
					}
					for u, e := range adj[v] {
						if !usable(e, load) || comp[u] != -1 {
							continue
						}
						comp[u] = id
						stack = append(stack, u)
					}
				}
				regs = append(regs, reg{size, minName})
			}
			sort.Slice(regs, func(i, j int) bool {
				if regs[i].size != regs[j].size {
					return regs[i].size > regs[j].size
				}
				return regs[i].name < regs[j].name
			})
			var sb strings.Builder
			fmt.Fprintf(&sb, "regions %d:", len(regs))
			for _, r := range regs {
				fmt.Fprintf(&sb, " %d/%s", r.size, r.name)
			}
			fmt.Fprintln(out, sb.String())
		case "critical":
			_, load := splitLoad(f)
			n := len(names)
			tin := make([]int, n)
			low := make([]int, n)
			timer := 0
			type pr struct{ a, b string }
			var bridges []pr
			var dfs func(v, p int)
			dfs = func(v, p int) {
				timer++
				tin[v] = timer
				low[v] = timer
				for u, e := range adj[v] {
					if !usable(e, load) || u == p {
						continue
					}
					if tin[u] != 0 {
						if tin[u] < low[v] {
							low[v] = tin[u]
						}
					} else {
						dfs(u, v)
						if low[u] < low[v] {
							low[v] = low[u]
						}
						if low[u] > tin[v] {
							a, b := names[v], names[u]
							if b < a {
								a, b = b, a
							}
							bridges = append(bridges, pr{a, b})
						}
					}
				}
			}
			for v := 0; v < n; v++ {
				if tin[v] == 0 {
					dfs(v, -1)
				}
			}
			sort.Slice(bridges, func(i, j int) bool {
				if bridges[i].a != bridges[j].a {
					return bridges[i].a < bridges[j].a
				}
				return bridges[i].b < bridges[j].b
			})
			if len(bridges) == 0 {
				fmt.Fprintln(out, "none")
			} else {
				parts := make([]string, len(bridges))
				for i, p := range bridges {
					parts[i] = p.a + "-" + p.b
				}
				fmt.Fprintln(out, strings.Join(parts, " "))
			}
		case "network":
			_, load := splitLoad(f)
			n := len(names)
			type ed struct {
				w    int64
				a, b int
			}
			var eds []ed
			for v := 0; v < n; v++ {
				for u, e := range adj[v] {
					if usable(e, load) && v < u {
						eds = append(eds, ed{e.w, v, u})
					}
				}
			}
			sort.Slice(eds, func(i, j int) bool {
				return eds[i].w < eds[j].w
			})
			p := make([]int, n)
			for i := range p {
				p[i] = i
			}
			var total int64
			cnt := 0
			for _, x := range eds {
				ra := find(p, x.a)
				rb := find(p, x.b)
				if ra != rb {
					p[ra] = rb
					total += x.w
					cnt++
				}
			}
			fmt.Fprintf(out, "network %d %d\n", cnt, total)
		}
	}
}
```