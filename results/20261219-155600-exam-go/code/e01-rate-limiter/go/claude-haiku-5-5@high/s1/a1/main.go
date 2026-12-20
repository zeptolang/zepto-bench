package main

import (
	"bufio"
	"io"
	"os"
	"sort"
	"strconv"
	"strings"
)

type client struct {
	times  []int64
	pref   []int64
	banned int64
	acc    int
	n      int
	cost   int64
}

func main() {
	data, _ := io.ReadAll(os.Stdin)
	tokens := strings.Fields(string(data))
	w := bufio.NewWriter(os.Stdout)
	defer w.Flush()

	if len(tokens) < 3 {
		return
	}
	L, _ := strconv.ParseInt(tokens[0], 10, 64)
	W, _ := strconv.ParseInt(tokens[1], 10, 64)
	P, _ := strconv.ParseInt(tokens[2], 10, 64)

	clients := make(map[string]*client)
	idx := 3
	for idx+2 < len(tokens) {
		t, _ := strconv.ParseInt(tokens[idx], 10, 64)
		name := tokens[idx+1]
		cost, _ := strconv.ParseInt(tokens[idx+2], 10, 64)
		idx += 3

		c, ok := clients[name]
		if !ok {
			c = &client{pref: []int64{0}}
			clients[name] = c
		}
		c.n++

		if t < c.banned {
			w.WriteString("banned ")
			w.WriteString(strconv.FormatInt(c.banned, 10))
			w.WriteString("\n")
			continue
		}

		m := len(c.times)
		thr := t - W
		k := sort.Search(m, func(i int) bool { return c.times[i] > thr })
		used := c.pref[m] - c.pref[k]

		if used+cost <= L {
			c.times = append(c.times, t)
			c.pref = append(c.pref, c.pref[m]+cost)
			c.acc++
			c.cost += cost
			w.WriteString("ok ")
			w.WriteString(strconv.FormatInt(L-used-cost, 10))
			w.WriteString("\n")
		} else if cost > L {
			w.WriteString("too big\n")
		} else {
			lp := L - cost
			total := c.pref[m]
			j := sort.Search(m+1, func(i int) bool { return total-c.pref[i] <= lp })
			var e int64
			if j == 0 {
				e = t
			} else {
				e = c.times[j-1] + W
				if e < t {
					e = t
				}
			}
			B := t + P
			if e > B {
				B = e
			}
			c.banned = B
			w.WriteString("limit ")
			w.WriteString(strconv.FormatInt(B, 10))
			w.WriteString("\n")
		}
	}

	names := make([]string, 0, len(clients))
	for name := range clients {
		names = append(names, name)
	}
	sort.Strings(names)
	for _, name := range names {
		c := clients[name]
		w.WriteString(name)
		w.WriteString(" ")
		w.WriteString(strconv.Itoa(c.acc))
		w.WriteString("/")
		w.WriteString(strconv.Itoa(c.n))
		w.WriteString(" ")
		w.WriteString(strconv.FormatInt(c.cost, 10))
		w.WriteString("\n")
	}
}
