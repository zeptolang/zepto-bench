```go
package main

import (
	"bufio"
	"fmt"
	"os"
	"sort"
	"strings"
)

type key struct {
	addr uint32
	l    int
}

func mask(l int) uint32 {
	if l == 0 {
		return 0
	}
	return ^uint32(0) << uint(32-l)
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
		if len(p) > 1 && p[0] == '0' {
			return 0, false
		}
		n := 0
		for i := 0; i < len(p); i++ {
			c := p[i]
			if c < '0' || c > '9' {
				return 0, false
			}
			n = n*10 + int(c-'0')
		}
		if n > 255 {
			return 0, false
		}
		v = v<<8 | uint32(n)
	}
	return v, true
}

// parseNet returns addr, length and an error message ("" if ok).
func parseNet(s string) (uint32, int, string) {
	i := strings.IndexByte(s, '/')
	if i < 0 {
		return 0, 0, "bad network"
	}
	xs := s[:i]
	ys := s[i+1:]
	if len(ys) == 0 {
		return 0, 0, "bad network"
	}
	for j := 0; j < len(ys); j++ {
		if ys[j] < '0' || ys[j] > '9' {
			return 0, 0, "bad network"
		}
	}
	addr, ok := parseAddr(xs)
	if !ok {
		return 0, 0, "bad address"
	}
	if len(ys) > 1 && ys[0] == '0' {
		return 0, 0, "bad length"
	}
	if len(ys) > 2 {
		return 0, 0, "bad length"
	}
	l := 0
	for j := 0; j < len(ys); j++ {
		l = l*10 + int(ys[j]-'0')
	}
	if l > 32 {
		return 0, 0, "bad length"
	}
	if addr&^mask(l) != 0 {
		return 0, 0, "host bits set"
	}
	return addr, l, ""
}

func formatNet(addr uint32, l int) string {
	return fmt.Sprintf("%d.%d.%d.%d/%d",
		(addr>>24)&255, (addr>>16)&255, (addr>>8)&255, addr&255, l)
}

func main() {
	reader := bufio.NewScanner(os.Stdin)
	reader.Buffer(make([]byte, 1024*1024), 1024*1024)
	w := bufio.NewWriter(os.Stdout)
	defer w.Flush()

	routes := make(map[key]string)

	for reader.Scan() {
		line := strings.TrimRight(reader.Text(), "\r")
		f := strings.Fields(line)
		if len(f) == 0 {
			continue
		}
		switch f[0] {
		case "add":
			if len(f) < 3 {
				continue
			}
			addr, l, em := parseNet(f[1])
			if em != "" {
				fmt.Fprintln(w, em)
				continue
			}
			k := key{addr, l}
			if old, ok := routes[k]; ok {
				fmt.Fprintf(w, "replaced %s\n", old)
			}
			routes[k] = f[2]
		case "del":
			if len(f) < 2 {
				continue
			}
			addr, l, em := parseNet(f[1])
			if em != "" {
				fmt.Fprintln(w, em)
				continue
			}
			k := key{addr, l}
			if _, ok := routes[k]; !ok {
				fmt.Fprintln(w, "no route")
				continue
			}
			delete(routes, k)
		case "get":
			if len(f) < 2 {
				continue
			}
			a, ok := parseAddr(f[1])
			if !ok {
				fmt.Fprintln(w, "bad address")
				continue
			}
			found := false
			for l := 32; l >= 0; l-- {
				k := key{a & mask(l), l}
				if hop, ok := routes[k]; ok {
					fmt.Fprintf(w, "%s %s\n", formatNet(k.addr, k.l), hop)
					found = true
					break
				}
			}
			if !found {
				fmt.Fprintln(w, "unreachable")
			}
		case "split":
			if len(f) < 2 {
				continue
			}
			addr, l, em := parseNet(f[1])
			if em != "" {
				fmt.Fprintln(w, em)
				continue
			}
			k := key{addr, l}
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
			left := key{addr, l + 1}
			right := key{addr | (uint32(1) << uint(31-l)), l + 1}
			if _, ex := routes[left]; !ex {
				routes[left] = hop
			}
			if _, ex := routes[right]; !ex {
				routes[right] = hop
			}
		case "list":
			keys := make([]key, 0, len(routes))
			for k := range routes {
				keys = append(keys, k)
			}
			sort.Slice(keys, func(i, j int) bool {
				if keys[i].addr != keys[j].addr {
					return keys[i].addr < keys[j].addr
				}
				return keys[i].l < keys[j].l
			})
			for _, k := range keys {
				fmt.Fprintf(w, "%s %s\n", formatNet(k.addr, k.l), routes[k])
			}
			fmt.Fprintf(w, "total %d\n", len(keys))
		}
	}
}
```