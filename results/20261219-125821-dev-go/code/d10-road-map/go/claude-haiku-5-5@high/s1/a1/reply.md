```go
package main

import (
	"bufio"
	"container/heap"
	"fmt"
	"os"
	"sort"
	"strconv"
	"strings"
)

const INF int64 = 1<<63 - 1

type Road struct {
	a, b int
	w    int64
	toll bool
	open bool
}

type item struct {
	d int64
	v int
}

type pq []item

func (p pq) Len() int            { return len(p) }
func (p pq) Less(i, j int) bool  { return p[i].d < p[j].d }
func (p pq) Swap(i, j int)       { p[i], p[j] = p[j], p[i] }
func (p *pq) Push(x any)         { *p = append(*p, x.(item)) }
func (p *pq) Pop() any           { old := *p; n := len(old); x := old[n-1]; *p = old[:n-1]; return x }

var (
	names   []string
	idx     = map[string]int{}
	adj     [][]*Road
	roads   = map[[2]int]*Road{}
	disc    []int
	low     []int
	timer   int
	bridges []*Road
)

func addTown(s string) int {
	i := len(names)
	names = append(names, s)
	idx[s] = i
	adj = append(adj, nil)
	return i
}

func other(r *Road, v int) int {
	if r.a == v {
		return r.b
	}
	return r.a
}

func rkey(a, b int) [2]int {
	if a > b {
		a, b = b, a
	}
	return [2]int{a, b}
}

func removeAdj(v int, r *Road) {
	s := adj[v]
	for i, x := range s {
		if x == r {
			s[i] = s[len(s)-1]
			adj[v] = s[:len(s)-1]
			return
		}
	}
}

func findRoad(A, B string) *Road {
	ia, ok1 := idx[A]
	ib, ok2 := idx[B]
	if !ok1 || !ok2 {
		return nil
	}
	return roads[rkey(ia, ib)]
}

// dijkstra over current distances; all=true uses toll edges too.
func dijkstra(d []int64, all bool) {
	h := &pq{}
	for v, x := range d {
		if x < INF {
			*h = append(*h, item{x, v})
		}
	}
	heap.Init(h)
	for h.Len() > 0 {
		it := heap.Pop(h).(item)
		if it.d != d[it.v] {
			continue
		}
		for _, r := range adj[it.v] {
			if !r.open || (!all && r.toll) {
				continue
			}
			u := other(r, it.v)
			nd := it.d + r.w
			if nd < d[u] {
				d[u] = nd
				heap.Push(h, item{nd, u})
			}
		}
	}
}

func computeLayers(src, K int, ignore bool) [][]int64 {
	n := len(names)
	g := make([][]int64, K+1)
	for k := 0; k <= K; k++ {
		d := make([]int64, n)
		for i := range d {
			d[i] = INF
		}
		if k > 0 {
			for v := 0; v < n; v++ {
				for _, r := range adj[v] {
					if !r.open || !r.toll {
						continue
					}
					u := other(r, v)
					if g[k-1][u] < INF {
						c := g[k-1][u] + r.w
						if c < d[v] {
							d[v] = c
						}
					}
				}
			}
		}
		d[src] = 0
		dijkstra(d, ignore)
		g[k] = d
	}
	return g
}

func dfsBridge(v int, par *Road) {
	timer++
	disc[v] = timer
	low[v] = timer
	for _, r := range adj[v] {
		if !r.open || r == par {
			continue
		}
		u := other(r, v)
		if disc[u] == 0 {
			dfsBridge(u, r)
			if low[u] < low[v] {
				low[v] = low[u]
			}
			if low[u] > disc[v] {
				bridges = append(bridges, r)
			}
		} else if disc[u] < low[v] {
			low[v] = disc[u]
		}
	}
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
		switch f[0] {
		case "town":
			if _, ok := idx[f[1]]; ok {
				fmt.Fprintf(w, "error: town %s exists\n", f[1])
			} else {
				addTown(f[1])
			}
		case "road":
			A, B := f[1], f[2]
			wl, _ := strconv.ParseInt(f[3], 10, 64)
			toll := len(f) >= 5 && f[4] == "toll"
			if A == B {
				fmt.Fprintln(w, "error: same town")
				continue
			}
			ia, oka := idx[A]
			ib, okb := idx[B]
			if oka && okb {
				if _, ok := roads[rkey(ia, ib)]; ok {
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
			r := &Road{a: ia, b: ib, w: wl, toll: toll, open: true}
			roads[rkey(ia, ib)] = r
			adj[ia] = append(adj[ia], r)
			adj[ib] = append(adj[ib], r)
		case "remove":
			A, B := f[1], f[2]
			r := findRoad(A, B)
			if r == nil {
				fmt.Fprintf(w, "error: no road %s %s\n", A, B)
				continue
			}
			delete(roads, rkey(r.a, r.b))
			removeAdj(r.a, r)
			removeAdj(r.b, r)
		case "close":
			A, B := f[1], f[2]
			r := findRoad(A, B)
			if r == nil {
				fmt.Fprintf(w, "error: no road %s %s\n", A, B)
			} else if !r.open {
				fmt.Fprintf(w, "error: road %s %s is closed\n", A, B)
			} else {
				r.open = false
			}
		case "open":
			A, B := f[1], f[2]
			r := findRoad(A, B)
			if r == nil {
				fmt.Fprintf(w, "error: no road %s %s\n", A, B)
			} else if r.open {
				fmt.Fprintf(w, "error: road %s %s is open\n", A, B)
			} else {
				r.open = true
			}
		case "route":
			A, B := f[1], f[2]
			ia, okA := idx[A]
			if !okA {
				fmt.Fprintf(w, "error: unknown town %s\n", A)
				continue
			}
			ib, okB := idx[B]
			if !okB {
				fmt.Fprintf(w, "error: unknown town %s\n", B)
				continue
			}
			if ia == ib {
				fmt.Fprintf(w, "0: %s\n", A)
				continue
			}
			K := -1
			if len(f) >= 4 {
				K, _ = strconv.Atoi(f[3])
			}
			ignore := K < 0
			Kl := K
			if ignore {
				Kl = 0
			}
			g := computeLayers(ib, Kl, ignore)
			total := g[Kl][ia]
			if total >= INF {
				fmt.Fprintln(w, "no route")
				continue
			}
			parts := []string{names[ia]}
			cur := ia
			k := Kl
			for cur != ib {
				best := -1
				bestK := 0
				for _, r := range adj[cur] {
					if !r.open {
						continue
					}
					u := other(r, cur)
					t := 0
					if !ignore && r.toll {
						t = 1
					}
					if t > k {
						continue
					}
					gu := g[k-t][u]
					if gu >= INF {
						continue
					}
					if gu+r.w != g[k][cur] {
						continue
					}
					if best == -1 || names[u] < names[best] {
						best = u
						bestK = k - t
					}
				}
				if best == -1 {
					break
				}
				cur = best
				k = bestK
				parts = append(parts, names[cur])
			}
			fmt.Fprintf(w, "%d: %s\n", total, strings.Join(parts, " > "))
		case "near":
			A := f[1]
			D, _ := strconv.ParseInt(f[2], 10, 64)
			ia, ok := idx[A]
			if !ok {
				fmt.Fprintf(w, "error: unknown town %s\n", A)
				continue
			}
			n := len(names)
			d := make([]int64, n)
			for i := range d {
				d[i] = INF
			}
			d[ia] = 0
			dijkstra(d, true)
			type nd struct {
				name string
				d    int64
			}
			var res []nd
			for v := 0; v < n; v++ {
				if v != ia && d[v] < INF && d[v] <= D {
					res = append(res, nd{names[v], d[v]})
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
			} else {
				parts := make([]string, len(res))
				for i, x := range res {
					parts[i] = fmt.Sprintf("%s=%d", x.name, x.d)
				}
				fmt.Fprintln(w, strings.Join(parts, " "))
			}
		case "regions":
			n := len(names)
			par := make([]int, n)
			for i := range par {
				par[i] = i
			}
			var find func(x int) int
			find = func(x int) int {
				for par[x] != x {
					par[x] = par[par[x]]
					x = par[x]
				}
				return x
			}
			for _, r := range roads {
				if r.open {
					ra, rb := find(r.a), find(r.b)
					if ra != rb {
						par[ra] = rb
					}
				}
			}
			size := make([]int, n)
			minv := make([]int, n)
			for i := range minv {
				minv[i] = -1
			}
			for v := 0; v < n; v++ {
				r := find(v)
				size[r]++
				if minv[r] == -1 || names[v] < names[minv[r]] {
					minv[r] = v
				}
			}
			type comp struct {
				size int
				name string
			}
			var comps []comp
			for v := 0; v < n; v++ {
				if find(v) == v {
					comps = append(comps, comp{size[v], names[minv[v]]})
				}
			}
			sort.Slice(comps, func(i, j int) bool {
				if comps[i].size != comps[j].size {
					return comps[i].size > comps[j].size
				}
				return comps[i].name < comps[j].name
			})
			var sb strings.Builder
			sb.WriteString(fmt.Sprintf("regions %d:", len(comps)))
			for _, c := range comps {
				sb.WriteString(fmt.Sprintf(" %d/%s", c.size, c.name))
			}
			fmt.Fprintln(w, sb.String())
		case "critical":
			n := len(names)
			disc = make([]int, n)
			low = make([]int, n)
			timer = 0
			bridges = nil
			for v := 0; v < n; v++ {
				if disc[v] == 0 {
					dfsBridge(v, nil)
				}
			}
			type pr struct{ x, y string }
			var prs []pr
			for _, r := range bridges {
				x, y := names[r.a], names[r.b]
				if x > y {
					x, y = y, x
				}
				prs = append(prs, pr{x, y})
			}
			sort.Slice(prs, func(i, j int) bool {
				if prs[i].x != prs[j].x {
					return prs[i].x < prs[j].x
				}
				return prs[i].y < prs[j].y
			})
			if len(prs) == 0 {
				fmt.Fprintln(w, "none")
			} else {
				parts := make([]string, len(prs))
				for i, p := range prs {
					parts[i] = p.x + "-" + p.y
				}
				fmt.Fprintln(w, strings.Join(parts, " "))
			}
		case "network":
			n := len(names)
			var list []*Road
			for _, r := range roads {
				if r.open {
					list = append(list, r)
				}
			}
			sort.Slice(list, func(i, j int) bool { return list[i].w < list[j].w })
			par := make([]int, n)
			for i := range par {
				par[i] = i
			}
			var find func(x int) int
			find = func(x int) int {
				for par[x] != x {
					par[x] = par[par[x]]
					x = par[x]
				}
				return x
			}
			var cnt int
			var sum int64
			for _, r := range list {
				ra, rb := find(r.a), find(r.b)
				if ra != rb {
					par[ra] = rb
					cnt++
					sum += r.w
				}
			}
			fmt.Fprintf(w, "network %d %d\n", cnt, sum)
		}
	}
}
```