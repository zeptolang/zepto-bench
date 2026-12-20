package main

import (
	"bufio"
	"fmt"
	"os"
	"sort"
	"strconv"
	"strings"
)

type entry struct {
	s, c int64
}

type client struct {
	acc       []entry
	head      int
	used      int64
	banUntil  int64
	A, N, C   int64
}

func main() {
	reader := bufio.NewReaderSize(os.Stdin, 1<<20)
	writer := bufio.NewWriterSize(os.Stdout, 1<<20)
	defer writer.Flush()

	var limit, window, penalty int64
	first := true
	clients := make(map[string]*client)

	for {
		line, err := reader.ReadString('\n')
		trimmed := strings.TrimSpace(line)
		if trimmed != "" {
			fields := strings.Fields(trimmed)
			if first {
				first = false
				limit, _ = strconv.ParseInt(fields[0], 10, 64)
				window, _ = strconv.ParseInt(fields[1], 10, 64)
				penalty, _ = strconv.ParseInt(fields[2], 10, 64)
			} else if len(fields) >= 3 {
				t, _ := strconv.ParseInt(fields[0], 10, 64)
				name := fields[1]
				cost, _ := strconv.ParseInt(fields[2], 10, 64)

				cl, ok := clients[name]
				if !ok {
					cl = &client{}
					clients[name] = cl
				}
				cl.N++

				if t < cl.banUntil {
					fmt.Fprintf(writer, "banned %d\n", cl.banUntil)
					continue
				}

				// advance window head
				for cl.head < len(cl.acc) && cl.acc[cl.head].s <= t-window {
					cl.used -= cl.acc[cl.head].c
					cl.head++
				}

				if cl.used+cost <= limit {
					cl.used += cost
					cl.acc = append(cl.acc, entry{t, cost})
					cl.A++
					cl.C += cost
					fmt.Fprintf(writer, "ok %d\n", limit-cl.used)
				} else if cost > limit {
					fmt.Fprintf(writer, "too big\n")
				} else {
					// compute e
					tot := cl.used
					j := cl.head
					var e int64 = t
					for tot+cost > limit {
						e = cl.acc[j].s + window
						tot -= cl.acc[j].c
						j++
					}
					B := t + penalty
					if e > B {
						B = e
					}
					cl.banUntil = B
					fmt.Fprintf(writer, "limit %d\n", B)
				}
			}
		}
		if err != nil {
			break
		}
	}

	names := make([]string, 0, len(clients))
	for name := range clients {
		names = append(names, name)
	}
	sort.Strings(names)
	for _, name := range names {
		cl := clients[name]
		fmt.Fprintf(writer, "%s %d/%d %d\n", name, cl.A, cl.N, cl.C)
	}
}
