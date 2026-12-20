The program reads the items, computes each line total and the subtotal in int64 cents, and rounds the discount half away from zero. It then prints the aligned columns, the separator, and the summary lines.

```go
package main

import (
	"bufio"
	"fmt"
	"io"
	"os"
	"strconv"
	"strings"
)

func money(c int64) string {
	neg := c < 0
	u := c
	if neg {
		u = -c
	}
	units := u / 100
	frac := u % 100
	s := strconv.FormatInt(units, 10)
	var b strings.Builder
	for i := 0; i < len(s); i++ {
		if i > 0 && (len(s)-i)%3 == 0 {
			b.WriteByte(',')
		}
		b.WriteByte(s[i])
	}
	res := fmt.Sprintf("%s.%02d", b.String(), frac)
	if neg {
		return "-" + res
	}
	return res
}

func summaryLine(label, amt string) string {
	sp := 50 - len(label) - len(amt)
	if sp < 1 {
		sp = 1
	}
	return label + strings.Repeat(" ", sp) + amt
}

func main() {
	data, _ := io.ReadAll(os.Stdin)
	rawLines := strings.Split(string(data), "\n")
	lines := make([]string, 0, len(rawLines))
	for _, l := range rawLines {
		l = strings.TrimRight(l, "\r")
		if strings.TrimSpace(l) == "" {
			continue
		}
		lines = append(lines, l)
	}
	w := bufio.NewWriter(os.Stdout)
	defer w.Flush()

	idx := 0
	n, _ := strconv.Atoi(strings.TrimSpace(lines[idx]))
	idx++

	var subtotal int64
	for i := 0; i < n; i++ {
		line := lines[idx]
		idx++
		i1 := strings.IndexByte(line, ' ')
		qtyS := line[:i1]
		rest := line[i1+1:]
		i2 := strings.IndexByte(rest, ' ')
		priceS := rest[:i2]
		name := rest[i2+1:]

		qty, _ := strconv.ParseInt(qtyS, 10, 64)
		price, _ := strconv.ParseInt(priceS, 10, 64)
		total := qty * price
		subtotal += total

		nm := name
		if len(nm) > 18 {
			nm = nm[:17] + "~"
		}
		fmt.Fprintf(w, "%-18s%5d%11s%16s\n", nm, qty, money(price), money(total))
	}
	fmt.Fprintln(w, strings.Repeat("-", 50))

	var D, A int64
	if idx < len(lines) {
		f := strings.Fields(lines[idx])
		if len(f) >= 2 {
			D, _ = strconv.ParseInt(f[0], 10, 64)
			A, _ = strconv.ParseInt(f[1], 10, 64)
		}
	}

	// discount = subtotal * D / 100, rounded half away from zero
	num := subtotal * D
	q := num / 100
	r := num % 100
	if r < 0 {
		r = -r
	}
	if 2*r >= 100 {
		if num > 0 {
			q++
		} else if num < 0 {
			q--
		}
	}
	disc := q

	fmt.Fprintln(w, summaryLine("Subtotal", money(subtotal)))
	if D != 0 {
		fmt.Fprintln(w, summaryLine("Discount "+strconv.FormatInt(D, 10)+"%", money(-disc)))
	}
	var adj string
	if A >= 0 {
		adj = "+" + money(A)
	} else {
		adj = money(A)
	}
	fmt.Fprintln(w, summaryLine("Adjustment", adj))
	total := subtotal - disc + A
	fmt.Fprintln(w, summaryLine("TOTAL", money(total)))
}
```