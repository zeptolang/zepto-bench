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

var parent []int

func find(x int) int {
	r := x
	for parent[r] != r {
		r = parent[r]
	}
	for parent[x] != r {
		nx := parent[x]
		parent[x] = r
		x = nx
	}
	return r
}

func union(a, b int) {
	ra := find(a)
	rb := find(b)
	if ra != rb {
		if ra < rb {
			parent[rb] = ra
		} else {
			parent[ra] = rb
		}
	}
}

func simplify(s string) string {
	s = strings.ToLower(s)
	at := strings.LastIndexByte(s, '@')
	if at < 0 {
		return s
	}
	local := s[:at]
	domain := s[at+1:]
	if i := strings.IndexByte(local, '+'); i >= 0 {
		local = local[:i]
	}
	if domain == "mail.example" {
		local = strings.ReplaceAll(local, ".", "")
	}
	return local + "@" + domain
}

func splitAddr(s string) (string, string) {
	at := strings.IndexByte(s, '@')
	if at < 0 {
		return s, ""
	}
	return s[:at], s[at+1:]
}

func main() {
	sc := bufio.NewScanner(os.Stdin)
	sc.Buffer(make([]byte, 1<<20), 1<<24)
	w := bufio.NewWriter(os.Stdout)
	defer w.Flush()

	n := 0
	for sc.Scan() {
		t := strings.TrimSpace(sc.Text())
		if t == "" {
			continue
		}
		n, _ = strconv.Atoi(t)
		break
	}
	names := make([]string, n)
	addrs := make([][]string, n)
	for i := 0; i < n; i++ {
		if !sc.Scan() {
			break
		}
		line := strings.TrimRight(sc.Text(), "\r\n")
		idx := strings.IndexByte(line, ':')
		var nm, rest string
		if idx < 0 {
			nm = strings.TrimSpace(line)
		} else {
			nm = strings.TrimSpace(line[:idx])
			rest = strings.TrimSpace(line[idx+1:])
		}
		names[i] = nm
		if rest != "" {
			for _, p := range strings.Split(rest, ",") {
				p = strings.TrimSpace(p)
				if p == "" {
					continue
				}
				addrs[i] = append(addrs[i], simplify(p))
			}
		}
	}

	parent = make([]int, n)
	for i := range parent {
		parent[i] = i
	}
	owner := make(map[string]int)
	for i := 0; i < n; i++ {
		for _, a := range addrs[i] {
			if o, ok := owner[a]; ok {
				union(o, i)
			} else {
				owner[a] = i
			}
		}
	}

	groups := make(map[int][]int)
	for i := 0; i < n; i++ {
		r := find(i)
		groups[r] = append(groups[r], i)
	}
	type grp struct {
		members []int
	}
	var gl []grp
	for _, m := range groups {
		gl = append(gl, grp{m})
	}
	sort.Slice(gl, func(i, j int) bool {
		a, b := gl[i].members, gl[j].members
		if len(a) != len(b) {
			return len(a) > len(b)
		}
		return a[0] < b[0]
	})

	for _, g := range gl {
		mem := g.members
		cnt := make(map[string]int)
		for _, m := range mem {
			cnt[names[m]]++
		}
		best := ""
		bestC := -1
		for nm, c := range cnt {
			better := false
			if c > bestC {
				better = true
			} else if c == bestC {
				if len(nm) > len(best) {
					better = true
				} else if len(nm) == len(best) && nm < best {
					better = true
				}
			}
			if better {
				best = nm
				bestC = c
			}
		}

		// records string
		var parts []string
		i := 0
		for i < len(mem) {
			j := i
			for j+1 < len(mem) && mem[j+1] == mem[j]+1 {
				j++
			}
			runLen := j - i + 1
			if runLen >= 3 {
				parts = append(parts, fmt.Sprintf("%d-%d", mem[i]+1, mem[j]+1))
			} else {
				for k := i; k <= j; k++ {
					parts = append(parts, strconv.Itoa(mem[k]+1))
				}
			}
			i = j + 1
		}
		recStr := strings.Join(parts, ",")

		aset := make(map[string]bool)
		for _, m := range mem {
			for _, a := range addrs[m] {
				aset[a] = true
			}
		}
		alist := make([]string, 0, len(aset))
		for a := range aset {
			alist = append(alist, a)
		}
		sort.Slice(alist, func(i, j int) bool {
			li, di := splitAddr(alist[i])
			lj, dj := splitAddr(alist[j])
			if di != dj {
				return di < dj
			}
			return li < lj
		})

		fmt.Fprintf(w, "%s [%s]\n", best, recStr)
		if len(alist) == 0 {
			fmt.Fprintln(w, "  -")
		} else {
			fmt.Fprintf(w, "  %s\n", strings.Join(alist, " "))
		}
	}
	fmt.Fprintf(w, "%d persons\n", len(gl))
}
```