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

type client struct {
	n      int
	acc    int
	s      []int64
	P      []int64
	head   int
	banned int64
}

func max64(a, b int64) int64 {
	if a > b {
		return a
	}
	return b
}

func main() {
	data, _ := io.ReadAll(os.Stdin)
	w := bufio.NewWriter(os.Stdout)
	defer w.Flush()

	lines := strings.Split(string(data), "\n")
	idx := 0
	var L, W, PEN int64
	found := false
	for idx < len(lines) {
		f := strings.Fields(lines[idx])
		idx++
		if len(f) == 0 {
			continue
		}
		L, _ = strconv.ParseInt(f[0], 10, 64)
		W, _ = strconv.ParseInt(f[1], 10, 64)
		PEN, _ = strconv.ParseInt(f[2], 10, 64)
		found = true
		break
	}
	if !found {
		return
	}

	clients := make(map[string]*client)
	for ; idx < len(lines); idx++ {
		f := strings.Fields(lines[idx])
		if len(f) < 3 {
			continue
		}
		t, _ := strconv.ParseInt(f[0], 10, 64)
		name := f[1]
		c, _ := strconv.ParseInt(f[2], 10, 64)

		cli, ok := clients[name]
		if !ok {
			cli = &client{P: []int64{0}}
			clients[name] = cli
		}
		cli.n++

		if t < cli.banned {
			w.WriteString("banned " + strconv.FormatInt(cli.banned, 10) + "\n")
			continue
		}

		n := len(cli.s)
		for cli.head < n && cli.s[cli.head]+W <= t {
			cli.head++
		}
		used := cli.P[n] - cli.P[cli.head]
		if used+c <= L {
			cli.s = append(cli.s, t)
			cli.P = append(cli.P, cli.P[n]+c)
			cli.acc++
			w.WriteString("ok " + strconv.FormatInt(L-used-c, 10) + "\n")
			continue
		}
		if c > L {
			w.WriteString("too big\n")
			continue
		}
		target := cli.P[n] - (L - c)
		head := cli.head
		j := head + sort.Search(n+1-head, func(i int) bool {
			return cli.P[head+i] >= target
		})
		e := t
		if j > 0 {
			e = max64(t, cli.s[j-1]+W)
		}
		B := max64(t+PEN, e)
		cli.banned = B
		w.WriteString("limit " + strconv.FormatInt(B, 10) + "\n")
	}

	names := make([]string, 0, len(clients))
	for k := range clients {
		names = append(names, k)
	}
	sort.Strings(names)
	for _, name := range names {
		cli := clients[name]
		total := cli.P[len(cli.P)-1]
		w.WriteString(name + " " + strconv.Itoa(cli.acc) + "/" + strconv.Itoa(cli.n) + " " + strconv.FormatInt(total, 10) + "\n")
	}
}
```