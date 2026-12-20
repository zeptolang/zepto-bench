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

type key struct {
	a uint32
	l int
}

type route struct {
	a   uint32
	l   int
	hop string
}

func mask(l int) uint32 {
	return ^uint32(0) << uint(32-l)
}

func allDigits(s string) bool {
	if len(s) == 0 {
		return false
	}
	for i := 0; i < len(s); i++ {
		if s[i] < '0' || s[i] > '9' {
			return false
		}
	}
	return true
}

func parseAddr(s string) (uint32, bool) {
	parts := strings.Split(s, ".")
	if len(parts) != 4 {
		return 0, false
	}
	var v uint32
	for _, p := range parts {
		if len(p) == 0 || len(p) > 3 {
			return 0, false
		}
		if !allDigits(p) {
			return 0, false
		}
		if len(p) > 1 && p[0] == '0' {
			return 0, false
		}
		n, _ := strconv.Atoi(p)
		if n > 255 {
			return 0, false
		}
		v = v<<8 | uint32(n)
	}
	return v, true
}

func parseNet(s string) (uint32, int, string) {
	if strings.Count(s, "/") != 1 {
		return 0, 0, "bad network"
	}
	i := strings.IndexByte(s, '/')
	x, y := s[:i], s[i+1:]
	if !allDigits(y) {
		return 0, 0, "bad network"
	}
	a, ok := parseAddr(x)
	if !ok {
		return 0, 0, "bad address"
	}
	if (len(y) > 1 && y[0] == '0') || len(y) > 2 {
		return 0, 0, "bad length"
	}
	l, _ := strconv.Atoi(y)
	if l > 32 {
		return 0, 0, "bad length"
	}
	if a&^mask(l) != 0 {
		return 0, 0, "host bits set"
	}
	return a, l, ""
}

func formatNet(a uint32, l int) string {
	return fmt.Sprintf("%d.%d.%d.%d/%d", a>>24, (a>>16)&255, (a>>8)&255, a&255, l)
}

func main() {
	reader := bufio.NewScanner(os.Stdin)
	reader.Buffer(make([]byte, 1024*1024), 1024*1024)
	w := bufio.NewWriter(os.Stdout)
	defer w.Flush()

	routes := make(map[key]string)

	for reader.Scan() {
		line := strings.TrimRight(reader.Text(), "\r")
		fields := strings.Fields(line)
		if len(fields) == 0 {
			continue
		}
		switch fields[0] {
		case "add":
			if len(fields) < 3 {
				continue
			}
			a, l, e := parseNet(fields[1])
			if e != "" {
				fmt.Fprintln(w, e)
				continue
			}
			k := key{a, l}
			if old, ok := routes[k]; ok {
				fmt.Fprintf(w, "replaced %s\n", old)
			}
			routes[k] = fields[2]
		case "del":
			if len(fields) < 2 {
				continue
			}
			a, l, e := parseNet(fields[1])
			if e != "" {
				fmt.Fprintln(w, e)
				continue
			}
			k := key{a, l}
			if _, ok := routes[k]; !ok {
				fmt.Fprintln(w, "no route")
			} else {
				delete(routes, k)
			}
		case "get":
			if len(fields) < 2 {
				continue
			}
			a, ok := parseAddr(fields[1])
			if !ok {
				fmt.Fprintln(w, "bad address")
				continue
			}
			found := false
			for l := 32; l >= 0; l-- {
				k := key{a & mask(l), l}
				if hop, ok := routes[k]; ok {
					fmt.Fprintf(w, "%s %s\n", formatNet(k.a, k.l), hop)
					found = true
					break
				}
			}
			if !found {
				fmt.Fprintln(w, "unreachable")
			}
		case "split":
			if len(fields) < 2 {
				continue
			}
			a, l, e := parseNet(fields[1])
			if e != "" {
				fmt.Fprintln(w, e)
				continue
			}
			k := key{a, l}
			hop, ok := routes[k]
			if !ok {
				fmt.Fprintln(w, "no route")
				continue
			}
			if l == 32 {
				fmt.Fprintln(w, "cannot split")
				continue
			}
			delete(routes, k)
			lo := key{a, l + 1}
			hi := key{a | (uint32(1) << uint(31-l)), l + 1}
			if _, ok := routes[lo]; !ok {
				routes[lo] = hop
			}
			if _, ok := routes[hi]; !ok {
				routes[hi] = hop
			}
		case "list":
			list := make([]route, 0, len(routes))
			for k, h := range routes {
				list = append(list, route{k.a, k.l, h})
			}
			sort.Slice(list, func(i, j int) bool {
				if list[i].a != list[j].a {
					return list[i].a < list[j].a
				}
				return list[i].l < list[j].l
			})
			for _, r := range list {
				fmt.Fprintf(w, "%s %s\n", formatNet(r.a, r.l), r.hop)
			}
			fmt.Fprintf(w, "total %d\n", len(list))
		}
	}
}
```