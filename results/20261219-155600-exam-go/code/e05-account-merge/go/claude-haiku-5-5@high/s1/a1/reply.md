```go
package main

import (
	"bufio"
	"fmt"
	"io"
	"os"
	"sort"
	"strconv"
	"strings"
)

type addrKey struct {
	local  string
	domain string
}

var parent []int

func find(x int) int {
	for parent[x] != x {
		parent[x] = parent[parent[x]]
		x = parent[x]
	}
	return x
}

func union(a, b int) {
	ra, rb := find(a), find(b)
	if ra != rb {
		if ra < rb {
			parent[rb] = ra
		} else {
			parent[ra] = rb
		}
	}
}

func simplify(addr string) addrKey {
	lower := strings.ToLower(addr)
	at := strings.IndexByte(lower, '@')
	local := lower[:at]
	domain := lower[at+1:]
	if p := strings.IndexByte(local, '+'); p >= 0 {
		local = local[:p]
	}
	if domain == "mail.example" {
		local = strings.ReplaceAll(local, ".", "")
	}
	return addrKey{local, domain}
}

type person struct {
	records []int
}

func formatRecords(recs []int) string {
	var parts []string
	i := 0
	for i < len(recs) {
		j := i
		for j+1 < len(recs) && recs[j+1] == recs[j]+1 {
			j++
		}
		if j-i+1 >= 3 {
			parts = append(parts, strconv.Itoa(recs[i])+"-"+strconv.Itoa(recs[j]))
		} else {
			for k := i; k <= j; k++ {
				parts = append(parts, strconv.Itoa(recs[k]))
			}
		}
		i = j + 1
	}
	return strings.Join(parts, ",")
}

func main() {
	reader := bufio.NewReaderSize(os.Stdin, 1<<20)
	data, _ := io.ReadAll(reader)
	text := strings.ReplaceAll(string(data), "\r", "")
	lines := strings.Split(text, "\n")

	idx := 0
	// skip leading empty lines to find n
	for idx < len(lines) && strings.TrimSpace(lines[idx]) == "" {
		idx++
	}
	n := 0
	if idx < len(lines) {
		n, _ = strconv.Atoi(strings.TrimSpace(lines[idx]))
		idx++
	}

	names := make([]string, n)
	recAddrs := make([][]addrKey, n)
	parent = make([]int, n)
	for i := range parent {
		parent[i] = i
	}
	owner := make(map[addrKey]int)

	for i := 0; i < n; i++ {
		line := ""
		if idx < len(lines) {
			line = lines[idx]
		}
		idx++
		colon := strings.IndexByte(line, ':')
		var name, rest string
		if colon >= 0 {
			name = strings.TrimSpace(line[:colon])
			rest = line[colon+1:]
		} else {
			name = strings.TrimSpace(line)
			rest = ""
		}
		names[i] = name
		for _, piece := range strings.Split(rest, ",") {
			a := strings.TrimSpace(piece)
			if a == "" || !strings.Contains(a, "@") {
				continue
			}
			k := simplify(a)
			recAddrs[i] = append(recAddrs[i], k)
			if j, ok := owner[k]; ok {
				union(i, j)
			} else {
				owner[k] = i
			}
		}
	}

	groups := make(map[int]*person)
	var roots []int
	for i := 0; i < n; i++ {
		r := find(i)
		p, ok := groups[r]
		if !ok {
			p = &person{}
			groups[r] = p
			roots = append(roots, r)
		}
		p.records = append(p.records, i+1)
	}

	persons := make([]*person, 0, len(groups))
	for _, r := range roots {
		persons = append(persons, groups[r])
	}
	sort.Slice(persons, func(a, b int) bool {
		pa, pb := persons[a], persons[b]
		if len(pa.records) != len(pb.records) {
			return len(pa.records) > len(pb.records)
		}
		return pa.records[0] < pb.records[0]
	})

	w := bufio.NewWriter(os.Stdout)
	defer w.Flush()

	for _, p := range persons {
		// name selection
		cnt := make(map[string]int)
		addrSet := make(map[addrKey]bool)
		for _, rn := range p.records {
			i := rn - 1
			cnt[names[i]]++
			for _, k := range recAddrs[i] {
				addrSet[k] = true
			}
		}
		bestName := ""
		bestCnt := -1
		for nm, c := range cnt {
			better := false
			if bestCnt < 0 || c > bestCnt {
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

		addrs := make([]addrKey, 0, len(addrSet))
		for k := range addrSet {
			addrs = append(addrs, k)
		}
		sort.Slice(addrs, func(a, b int) bool {
			if addrs[a].domain != addrs[b].domain {
				return addrs[a].domain < addrs[b].domain
			}
			return addrs[a].local < addrs[b].local
		})

		fmt.Fprintf(w, "%s [%s]\n", bestName, formatRecords(p.records))
		if len(addrs) == 0 {
			fmt.Fprintln(w, "  -")
		} else {
			strs := make([]string, len(addrs))
			for i, k := range addrs {
				strs[i] = k.local + "@" + k.domain
			}
			fmt.Fprintf(w, "  %s\n", strings.Join(strs, " "))
		}
	}
	fmt.Fprintf(w, "%d persons\n", len(persons))
}
```