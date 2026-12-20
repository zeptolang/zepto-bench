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

const INF = int64(1) << 62

type Edge struct {
	a, b int
	w    int64
	toll bool
	open bool
}

var names []string
var ids = map[string]int{}
var adj [][]*Edge
var emap = map[int64]*Edge{}

func key(a, b int) int64 {
	if a > b {
		a, b = b, a
	}
	return int64(a)<<32 | int64(b)
}

func addTown(name string) int {
	id := len(names)
	names = append(names, name)
	ids[name] = id
	adj = append(adj, nil)
	return id
}

func other(e *Edge, u int) int {
	if e.a == u {
		return e.b
	}
	return e.a
}

func removeFrom(u int, e *Edge) {
	s := adj[u]
	for i, x := range s {
		if x == e {
			s[i] = s[len(s)-1]
			adj[u] = s[:len(s)-1]
			return
		}
	}
}

type item struct {
	d int64
	s int
}

type heapT []item

func (h *heapT) push(it item) {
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

func (h *heapT) pop() item {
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

// dijkstra over states (node, tolls used), L layers; unl means tolls ignored.
func dijkstra(src, L int, unl bool) []int64 {
	N := len(names)
	dist := make([]int64, N*L)
	for i := range dist {
		dist[i] = INF
	}
	dist[src*L] = 0
	h := &heapT{}
	h.push(item{0, src * L})
	for len(*h) > 0 {
		it := h.pop()
		if it.d > dist[it.s] {
			continue
		}
		u := it.s / L
		s := it.s % L
		for _, e := range adj[u] {
			if !e.open {
				continue
			}
			v := other(e, u)
			t := 0
			if !unl && e.toll {
				t = 1
			}
			ns := s + t
			if ns >= L {
				continue
			}
			nd := it.d + e.w
			idx := v*L + ns
			if nd < dist[idx] {
				dist[idx] = nd
				h.push(item{nd, idx})
			}
		}
	}
	return dist
}

var parent []int

func find(x int) int {
	for parent[x] != x {
		parent[x] = parent[parent[x]]
		x = parent[x]
	}
	return x
}

func main() {
	w := bufio.NewWriter(os.Stdout)
	defer w.Flush()
	sc := bufio.NewScanner(os.Stdin)
	sc.Buffer(make([]byte, 1<<20), 1<<20)
	for sc.Scan() {
		f := strings.Fields(sc.Text())
		if len(f) == 0 {
			continue
		}
		switch f[0] {
		case "town":
			if len(f) < 2 {
				continue
			}
			name := f[1]
			if _, ok := ids[name]; ok {
				fmt.Fprintf(w, "error: town %s exists\n", name)
			} else {
				addTown(name)
			}
		case "road":
			if len(f) < 4 {
				continue
			}
			A, B := f[1], f[2]
			if A == B {
				fmt.Fprintf(w, "error: same town\n")
				continue
			}
			ia, oka := ids[A]
			ib, okb := ids[B]
			if oka && okb {
				if _, ex := emap[key(ia, ib)]; ex {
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
			wt, _ := strconv.ParseInt(f[3], 10, 64)
			toll := len(f) >= 5 && f[4] == "toll"
			e := &Edge{a: ia, b: ib, w: wt, toll: toll, open: true}
			emap[key(ia, ib)] = e
			adj[ia] = append(adj[ia], e)
			adj[ib] = append(adj[ib], e)
		case "remove", "close", "open":
			if len(f) < 3 {
				continue
			}
			A, B := f[1], f[2]
			ia, oka := ids[A]
			ib, okb := ids[B]
			var e *Edge
			if oka && okb {
				e = emap[key(ia, ib)]
			}
			if e == nil {
				fmt.Fprintf(w, "error: no road %s %s\n", A, B)
				continue
			}
			switch f[0] {
			case "remove":
				delete(emap, key(ia, ib))
				removeFrom(ia, e)
				removeFrom(ib, e)
			case "close":
				if !e.open {
					fmt.Fprintf(w, "error: road %s %s is closed\n", A, B)
				} else {
					e.open = false
				}
			case "open":
				if e.open {
					fmt.Fprintf(w, "error: road %s %s is open\n", A, B)
				} else {
					e.open = true
				}
			}
		case "route":
			if len(f) < 3 {
				continue
			}
			A, B := f[1], f[2]
			ia, oka := ids[A]
			ib, okb := ids[B]
			if !oka {
				fmt.Fprintf(w, "error: unknown town %s\n", A)
				continue
			}
			if !okb {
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
			unl := K < 0
			L := 1
			if !unl {
				L = K + 1
			}
			dist := dijkstra(ib, L, unl)
			if !unl {
				for v := 0; v < len(names); v++ {
					base := v * L
					for j := 1; j < L; j++ {
						if dist[base+j-1] < dist[base+j] {
							dist[base+j] = dist[base+j-1]
						}
					}
				}
			}
			D := dist[ia*L+L-1]
			if D >= INF {
				fmt.Fprintf(w, "no route\n")
				continue
			}
			cur := ia
			j := L - 1
			path := []string{names[cur]}
			for cur != ib {
				best := -1
				bj := 0
				cd := dist[cur*L+j]
				for _, e := range adj[cur] {
					if !e.open {
						continue
					}
					v := other(e, cur)
					t := 0
					if !unl && e.toll {
						t = 1
					}
					if t > j {
						continue
					}
					fv := dist[v*L+j-t]
					if fv >= INF {
						continue
					}
					if fv+e.w == cd && (best < 0 || names[v] < names[best]) {
						best = v
						bj = j - t
					}
				}
				if best < 0 {
					break
				}
				cur = best
				j = bj
				path = append(path, names[cur])
			}
			fmt.Fprintf(w, "%d: %s\n", D, strings.Join(path, " > "))
		case "near":
			if len(f) < 3 {
				continue
			}
			A := f[1]
			ia, oka := ids[A]
			if !oka {
				fmt.Fprintf(w, "error: unknown town %s\n", A)
				continue
			}
			Dl, _ := strconv.ParseInt(f[2], 10, 64)
			dist := dijkstra(ia, 1, true)
			type pr struct {
				d    int64
				name string
			}
			var res []pr
			for v := range names {
				if v == ia {
					continue
				}
				if dist[v] < INF && dist[v] <= Dl {
					res = append(res, pr{dist[v], names[v]})
				}
			}
			if len(res) == 0 {
				fmt.Fprintf(w, "none\n")
				continue
			}
			sort.Slice(res, func(i, j int) bool {
				if res[i].d != res[j].d {
					return res[i].d < res[j].d
				}
				return res[i].name < res[j].name
			})
			parts := make([]string, len(res))
			for i, p := range res {
				parts[i] = fmt.Sprintf("%s=%d", p.name, p.d)
			}
			fmt.Fprintf(w, "%s\n", strings.Join(parts, " "))
		case "regions":
			N := len(names)
			parent = make([]int, N)
			for i := range parent {
				parent[i] = i
			}
			for _, e := range emap {
				if e.open {
					ra, rb := find(e.a), find(e.b)
					if ra != rb {
						parent[ra] = rb
					}
				}
			}
			size := make([]int, N)
			minName := make([]string, N)
			for i := 0; i < N; i++ {
				r := find(i)
				size[r]++
				if minName[r] == "" || names[i] < minName[r] {
					minName[r] = names[i]
				}
			}
			type reg struct {
				sz   int
				name string
			}
			var regs []reg
			for i := 0; i < N; i++ {
				if find(i) == i {
					regs = append(regs, reg{size[i], minName[i]})
				}
			}
			sort.Slice(regs, func(i, j int) bool {
				if regs[i].sz != regs[j].sz {
					return regs[i].sz > regs[j].sz
				}
				return regs[i].name < regs[j].name
			})
			var sb strings.Builder
			sb.WriteString(fmt.Sprintf("regions %d:", len(regs)))
			for _, r := range regs {
				sb.WriteString(fmt.Sprintf(" %d/%s", r.sz, r.name))
			}
			fmt.Fprintf(w, "%s\n", sb.String())
		case "critical":
			N := len(names)
			tin := make([]int, N)
			low := make([]int, N)
			timer := 0
			type pair struct{ lo, hi string }
			var bridges []pair
			var dfs func(u int, pe *Edge)
			dfs = func(u int, pe *Edge) {
				timer++
				tin[u] = timer
				low[u] = timer
				for _, e := range adj[u] {
					if !e.open || e == pe {
						continue
					}
					v := other(e, u)
					if tin[v] != 0 {
						if tin[v] < low[u] {
							low[u] = tin[v]
						}
					} else {
						dfs(v, e)
						if low[v] < low[u] {
							low[u] = low[v]
						}
						if low[v] > tin[u] {
							a, b := names[e.a], names[e.b]
							if b < a {
								a, b = b, a
							}
							bridges = append(bridges, pair{a, b})
						}
					}
				}
			}
			for i := 0; i < N; i++ {
				if tin[i] == 0 {
					dfs(i, nil)
				}
			}
			if len(bridges) == 0 {
				fmt.Fprintf(w, "none\n")
				continue
			}
			sort.Slice(bridges, func(i, j int) bool {
				if bridges[i].lo != bridges[j].lo {
					return bridges[i].lo < bridges[j].lo
				}
				return bridges[i].hi < bridges[j].hi
			})
			parts := make([]string, len(bridges))
			for i, p := range bridges {
				parts[i] = p.lo + "-" + p.hi
			}
			fmt.Fprintf(w, "%s\n", strings.Join(parts, " "))
		case "network":
			N := len(names)
			var open []*Edge
			for _, e := range emap {
				if e.open {
					open = append(open, e)
				}
			}
			sort.Slice(open, func(i, j int) bool {
				return open[i].w < open[j].w
			})
			parent = make([]int, N)
			for i := range parent {
				parent[i] = i
			}
			cnt := 0
			var total int64
			for _, e := range open {
				ra, rb := find(e.a), find(e.b)
				if ra != rb {
					parent[ra] = rb
					cnt++
					total += e.w
				}
			}
			fmt.Fprintf(w, "network %d %d\n", cnt, total)
		}
	}
}
```