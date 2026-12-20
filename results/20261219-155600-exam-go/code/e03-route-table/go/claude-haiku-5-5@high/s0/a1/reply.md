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
	a uint32
	l int
}

func isDigits(s string) bool {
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
		if !isDigits(p) || len(p) > 3 {
			return 0, false
		}
		if len(p) > 1 && p[0] == '0' {
			return 0, false
		}
		n := 0
		for i := 0; i < len(p); i++ {
			n = n*10 + int(p[i]-'0')
		}
		if n > 255 {
			return 0, false
		}
		v = v<<8 | uint32(n)
	}
	return v, true
}

// parseNet returns addr, length, and an error message ("" if ok).
func parseNet(s string) (uint32, int, string) {
	if strings.Count(s, "/") != 1 {
		return 0, 0, "bad network"
	}
	i := strings.IndexByte(s, '/')
	x := s[:i]
	y := s[i+1:]
	if !isDigits(y) {
		return 0, 0, "bad network"
	}
	a, ok := parseAddr(x)
	if !ok {
		return 0, 0, "bad address"
	}
	if len(y) > 1 && y[0] == '0' {
		return 0, 0, "bad length"
	}
	if len(y) > 2 {
		return 0, 0, "bad length"
	}
	n := 0
	for i := 0; i < len(y); i++ {
		n = n*10 + int(y[i]-'0')
	}
	if n > 32 {
		return 0, 0, "bad length"
	}
	mask := ^uint32(0) << uint(32-n)
	if a&^mask != 0 {
		return 0, 0, "host bits set"
	}
	return a, n, ""
}

func fmtNet(k key) string {
	a := k.a
	return fmt.Sprintf("%d.%d.%d.%d/%d", a>>24, (a>>16)&255, (a>>8)&255, a&255, k.l)
}

func main() {
	reader := bufio.NewReaderSize(os.Stdin, 1<<20)
	writer := bufio.NewWriterSize(os.Stdout, 1<<20)
	defer writer.Flush()

	routes := make(map[key]string)

	for {
		line, err := reader.ReadString('\n')
		if len(line) > 0 || err == nil {
			f := strings.Fields(line)
			if len(f) > 0 {
				switch f[0] {
				case "add":
					if len(f) >= 3 {
						a, l, e := parseNet(f[1])
						if e != "" {
							fmt.Fprintln(writer, e)
						} else {
							k := key{a, l}
							if old, ok := routes[k]; ok {
								fmt.Fprintf(writer, "replaced %s\n", old)
							}
							routes[k] = f[2]
						}
					}
				case "del":
					if len(f) >= 2 {
						a, l, e := parseNet(f[1])
						if e != "" {
							fmt.Fprintln(writer, e)
						} else {
							k := key{a, l}
							if _, ok := routes[k]; ok {
								delete(routes, k)
							} else {
								fmt.Fprintln(writer, "no route")
							}
						}
					}
				case "get":
					if len(f) >= 2 {
						a, ok := parseAddr(f[1])
						if !ok {
							fmt.Fprintln(writer, "bad address")
						} else {
							found := false
							for l := 32; l >= 0; l-- {
								mask := ^uint32(0) << uint(32-l)
								k := key{a & mask, l}
								if hop, ok := routes[k]; ok {
									fmt.Fprintf(writer, "%s %s\n", fmtNet(k), hop)
									found = true
									break
								}
							}
							if !found {
								fmt.Fprintln(writer, "unreachable")
							}
						}
					}
				case "split":
					if len(f) >= 2 {
						a, l, e := parseNet(f[1])
						if e != "" {
							fmt.Fprintln(writer, e)
						} else {
							k := key{a, l}
							hop, ok := routes[k]
							if !ok {
								fmt.Fprintln(writer, "no route")
							} else if l == 32 {
								fmt.Fprintln(writer, "cannot split")
							} else {
								delete(routes, k)
								left := key{a, l + 1}
								right := key{a | (uint32(1) << uint(31-l)), l + 1}
								if _, ex := routes[left]; !ex {
									routes[left] = hop
								}
								if _, ex := routes[right]; !ex {
									routes[right] = hop
								}
							}
						}
					}
				case "list":
					keys := make([]key, 0, len(routes))
					for k := range routes {
						keys = append(keys, k)
					}
					sort.Slice(keys, func(i, j int) bool {
						if keys[i].a != keys[j].a {
							return keys[i].a < keys[j].a
						}
						return keys[i].l < keys[j].l
					})
					for _, k := range keys {
						fmt.Fprintf(writer, "%s %s\n", fmtNet(k), routes[k])
					}
					fmt.Fprintf(writer, "total %d\n", len(keys))
				}
			}
		}
		if err != nil {
			break
		}
	}
}
```