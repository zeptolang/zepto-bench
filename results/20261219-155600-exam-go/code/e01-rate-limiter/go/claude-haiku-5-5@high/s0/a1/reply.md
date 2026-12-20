## Approach

Each client keeps its accepted requests in time order, a `head` index for the start of the current window, and the running `used` sum. Since request times never decrease, the head only moves forward, so each accepted request is removed from the window at most once.

For the refusal case, computing `e` means simulating the window without new requests. Starting from the current `used`, I repeatedly drop the earliest in-window accepted entry. Dropping an entry with time `s` happens at time `s + WINDOW`. The first time the remaining sum plus `COST` fits under `LIMIT` gives `e`. Because every accepted cost is at least 1 and the in-window sum never exceeds `LIMIT`, there are at most about 1000 in-window entries, so this scan is cheap enough for 50 000 requests.

I checked the rules by hand against the example. The outputs match: `limit 10`, `banned 10`, `ok 0`, `limit 20`, `banned 20`, `ok 0`, `limit 30`, and the final summaries `Bob 1/3 5` and `ann 3/7 7`.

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
```