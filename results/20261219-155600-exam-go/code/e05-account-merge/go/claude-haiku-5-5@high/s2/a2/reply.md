The bug is in the record numbers: I stored records 0-based, but the output must use 1-based record numbers. I now add 1 before formatting the record list. Nothing else changes.

```go
package main

import (
	"bufio"
	"io"
	"os"
	"sort"
	"strconv"
	"strings"
)

var parent []int

func find(x int) int {
	for parent[x] != x {
		parent[x] = parent[parent[x]]
		x = parent[x]
	}
	return x
}

func union(a, b int) {
	ra := find(a)
	rb := find(b)
	if ra != rb {
		parent[ra] = rb
	}
}

type akey struct {
	local  string
	domain string
}

func main() {
	data, _ := io.ReadAll(os.Stdin)
	lines := strings.Split(string(data), "\n")
	li := 0
	n := 0
	if len(lines) > 0 {
		first := strings.TrimSpace(lines[0])
		li = 1
		if first != "" {
			v, err := strconv.Atoi(first)
			if err == nil {
				n = v
			}
		}
	}

	names := make([]string, n)
	recAddrs := make([][]int, n)
	addrIndex := make(map[string]int)
	var addrKeys []akey

	for i := 0; i < n; i++ {
		line := ""
		if li < len(lines) {
			line = lines[li]
			li++
		}
		line = strings.TrimRight(line, "\r")
		idx := strings.IndexByte(line, ':')
		var name, rest string
		if idx < 0 {
			name = strings.TrimSpace(line)
			rest = ""
		} else {
			name = strings.TrimSpace(line[:idx])
			rest = line[idx+1:]
		}
		names[i] = name
		for _, part := range strings.Split(rest, ",") {
			p := strings.TrimSpace(part)
			if p == "" {
				continue
			}
			p = strings.ToLower(p)
			local, domain, ok := strings.Cut(p, "@")
			if !ok {
				continue
			}
			if k := strings.IndexByte(local, '+'); k >= 0 {
				local = local[:k]
			}
			if domain == "mail.example" {
				local = strings.ReplaceAll(local, ".", "")
			}
			simp := local + "@" + domain
			id, exists := addrIndex[simp]
			if !exists {
				id = len(addrKeys)
				addrIndex[simp] = id
				addrKeys = append(addrKeys, akey{local, domain})
			}
			recAddrs[i] = append(recAddrs[i], id)
		}
	}

	m := len(addrKeys)
	parent = make([]int, n+m)
	for i := range parent {
		parent[i] = i
	}
	for i := 0; i < n; i++ {
		for _, a := range recAddrs[i] {
			union(i, n+a)
		}
	}

	groups := make(map[int][]int)
	for i := 0; i < n; i++ {
		r := find(i)
		groups[r] = append(groups[r], i)
	}
	addrsOf := make(map[int][]int)
	for j := 0; j < m; j++ {
		r := find(n + j)
		addrsOf[r] = append(addrsOf[r], j)
	}

	type person struct {
		recs  []int
		addrs []int
	}
	var persons []person
	for r, recs := range groups {
		persons = append(persons, person{recs: recs, addrs: addrsOf[r]})
	}
	sort.Slice(persons, func(a, b int) bool {
		pa, pb := persons[a], persons[b]
		if len(pa.recs) != len(pb.recs) {
			return len(pa.recs) > len(pb.recs)
		}
		return pa.recs[0] < pb.recs[0]
	})

	w := bufio.NewWriter(os.Stdout)
	defer w.Flush()

	for _, p := range persons {
		// name selection
		cnt := make(map[string]int)
		for _, r := range p.recs {
			cnt[names[r]]++
		}
		bestName := ""
		bestCnt := -1
		for nm, c := range cnt {
			better := false
			if c > bestCnt {
				better = true
			} else if c == bestCnt {
				if len(nm) > len(bestName) {
					better = true
				} else if len(nm) == len(bestName) && nm < bestName {
					better = true
				}
			}
			if better {
				bestName = nm
				bestCnt = c
			}
		}

		// records formatting (1-based record numbers)
		nums := make([]int, len(p.recs))
		for k, r := range p.recs {
			nums[k] = r + 1
		}
		sort.Ints(nums)

		var sb strings.Builder
		sb.WriteString(bestName)
		sb.WriteString(" [")
		first := true
		i := 0
		for i < len(nums) {
			j := i
			for j+1 < len(nums) && nums[j+1] == nums[j]+1 {
				j++
			}
			if !first {
				sb.WriteString(",")
			}
			first = false
			if j-i+1 >= 3 {
				sb.WriteString(strconv.Itoa(nums[i]))
				sb.WriteString("-")
				sb.WriteString(strconv.Itoa(nums[j]))
			} else {
				for k := i; k <= j; k++ {
					if k > i {
						sb.WriteString(",")
					}
					sb.WriteString(strconv.Itoa(nums[k]))
				}
			}
			i = j + 1
		}
		sb.WriteString("]")
		w.WriteString(sb.String())
		w.WriteString("\n")

		// addresses
		addrs := make([]int, len(p.addrs))
		copy(addrs, p.addrs)
		sort.Slice(addrs, func(a, b int) bool {
			ka := addrKeys[addrs[a]]
			kb := addrKeys[addrs[b]]
			if ka.domain != kb.domain {
				return ka.domain < kb.domain
			}
			return ka.local < kb.local
		})
		if len(addrs) == 0 {
			w.WriteString("  -\n")
		} else {
			w.WriteString("  ")
			for k, a := range addrs {
				if k > 0 {
					w.WriteString(" ")
				}
				w.WriteString(addrKeys[a].local)
				w.WriteString("@")
				w.WriteString(addrKeys[a].domain)
			}
			w.WriteString("\n")
		}
	}

	w.WriteString(strconv.Itoa(len(persons)))
	w.WriteString(" persons\n")
}
```