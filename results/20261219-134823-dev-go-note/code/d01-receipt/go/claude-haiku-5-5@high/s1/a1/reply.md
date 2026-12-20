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

// money formats an amount in cents as units with two decimals and
// comma-grouped integer part, with a leading '-' if negative.
func money(v int64) string {
	neg := v < 0
	if neg {
		v = -v
	}
	u := v / 100
	c := v % 100
	s := strconv.FormatInt(u, 10)
	var b []byte
	for i := 0; i < len(s); i++ {
		if i > 0 && (len(s)-i)%3 == 0 {
			b = append(b, ',')
		}
		b = append(b, s[i])
	}
	res := fmt.Sprintf("%s.%02d", string(b), c)
	if neg {
		return "-" + res
	}
	return res
}

func summaryLine(label, amt string) string {
	pad := 50 - len(label) - len(amt)
	if pad < 1 {
		pad = 1
	}
	return label + strings.Repeat(" ", pad) + amt
}

func main() {
	data, _ := io.ReadAll(os.Stdin)
	raw := strings.Split(string(data), "\n")
	var lines []string
	for _, l := range raw {
		l = strings.TrimRight(l, "\r")
		if strings.TrimSpace(l) == "" {
			continue
		}
		lines = append(lines, l)
	}

	w := bufio.NewWriter(os.Stdout)
	defer w.Flush()

	n, _ := strconv.Atoi(strings.TrimSpace(lines[0]))

	var sub int64
	for k := 1; k <= n; k++ {
		line := lines[k]
		i := strings.IndexByte(line, ' ')
		qty, _ := strconv.Atoi(line[:i])
		rest := line[i+1:]
		j := strings.IndexByte(rest, ' ')
		price, _ := strconv.ParseInt(rest[:j], 10, 64)
		name := rest[j+1:]
		total := int64(qty) * price
		sub += total
		disp := name
		if len(name) > 18 {
			disp = name[:17] + "~"
		}
		fmt.Fprintf(w, "%-18s%5d%11s%16s\n", disp, qty, money(price), money(total))
	}

	fmt.Fprintln(w, strings.Repeat("-", 50))

	fields := strings.Fields(lines[n+1])
	D, _ := strconv.ParseInt(fields[0], 10, 64)
	A, _ := strconv.ParseInt(fields[1], 10, 64)

	// discount = sub * D / 100, rounded half away from zero
	num := sub * D
	abs := num
	if abs < 0 {
		abs = -abs
	}
	q := abs / 100
	r := abs % 100
	if r*2 >= 100 {
		q++
	}
	if num < 0 {
		q = -q
	}
	disc := q

	fmt.Fprintln(w, summaryLine("Subtotal", money(sub)))
	if D != 0 {
		fmt.Fprintln(w, summaryLine("Discount "+strconv.FormatInt(D, 10)+"%", money(-disc)))
	}
	var adj string
	if A >= 0 {
		adj = "+" + money(A)
	} else {
		adj = "-" + money(-A)
	}
	fmt.Fprintln(w, summaryLine("Adjustment", adj))
	total := sub - disc + A
	fmt.Fprintln(w, summaryLine("TOTAL", money(total)))
}
```