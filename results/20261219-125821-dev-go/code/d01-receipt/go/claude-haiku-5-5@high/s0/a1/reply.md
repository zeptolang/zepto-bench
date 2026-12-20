```go
package main

import (
	"bufio"
	"fmt"
	"os"
	"strconv"
	"strings"
)

func money(c int64) string {
	neg := c < 0
	u := c
	if neg {
		u = -u
	}
	units := u / 100
	frac := u % 100
	s := strconv.FormatInt(units, 10)
	var b []byte
	for i := 0; i < len(s); i++ {
		if i > 0 && (len(s)-i)%3 == 0 {
			b = append(b, ',')
		}
		b = append(b, s[i])
	}
	res := string(b) + "." + fmt.Sprintf("%02d", frac)
	if neg {
		res = "-" + res
	}
	return res
}

func absI(x int64) int64 {
	if x < 0 {
		return -x
	}
	return x
}

func summary(label, amt string) string {
	pad := 50 - len(label) - len(amt)
	if pad < 1 {
		pad = 1
	}
	return label + strings.Repeat(" ", pad) + amt
}

func main() {
	sc := bufio.NewScanner(os.Stdin)
	sc.Buffer(make([]byte, 1<<20), 1<<20)
	var lines []string
	for sc.Scan() {
		l := strings.TrimRight(sc.Text(), " \r\t")
		l = strings.TrimLeft(l, "\r\t")
		if l == "" {
			continue
		}
		lines = append(lines, l)
	}
	if len(lines) == 0 {
		return
	}
	n, _ := strconv.Atoi(strings.TrimSpace(lines[0]))
	out := bufio.NewWriter(os.Stdout)
	defer out.Flush()

	var subtotal int64
	for i := 0; i < n && 1+i < len(lines); i++ {
		s := lines[1+i]
		p := strings.IndexByte(s, ' ')
		qty, _ := strconv.ParseInt(s[:p], 10, 64)
		rest := s[p+1:]
		q := strings.IndexByte(rest, ' ')
		price, _ := strconv.ParseInt(rest[:q], 10, 64)
		name := rest[q+1:]
		if len(name) > 18 {
			name = name[:17] + "~"
		}
		lt := qty * price
		subtotal += lt
		fmt.Fprintf(out, "%-18s%5d%11s%16s\n", name, qty, money(price), money(lt))
	}
	fmt.Fprintln(out, strings.Repeat("-", 50))

	var D, A int64
	if 1+n < len(lines) {
		f := strings.Fields(lines[1+n])
		if len(f) >= 2 {
			D, _ = strconv.ParseInt(f[0], 10, 64)
			A, _ = strconv.ParseInt(f[1], 10, 64)
		}
	}

	fmt.Fprintln(out, summary("Subtotal", money(subtotal)))

	// discount = subtotal * D / 100 rounded half away from zero
	num := subtotal * D
	a := absI(num)
	qq := a / 100
	r := a % 100
	if r*2 >= 100 {
		qq++
	}
	if num < 0 {
		qq = -qq
	}
	disc := qq

	if D != 0 {
		fmt.Fprintln(out, summary(fmt.Sprintf("Discount %d%%", D), money(-disc)))
	}

	sign := "+"
	if A < 0 {
		sign = "-"
	}
	fmt.Fprintln(out, summary("Adjustment", sign+money(absI(A))))

	total := subtotal - disc + A
	fmt.Fprintln(out, summary("TOTAL", money(total)))
}
```