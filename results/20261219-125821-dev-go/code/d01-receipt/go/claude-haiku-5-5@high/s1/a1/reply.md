```go
package main

import (
	"bufio"
	"fmt"
	"os"
	"strconv"
	"strings"
)

func money(v int64) string {
	neg := v < 0
	a := v
	if neg {
		a = -v
	}
	u := a / 100
	c := a % 100
	s := strconv.FormatInt(u, 10)
	var parts []string
	for len(s) > 3 {
		parts = append([]string{s[len(s)-3:]}, parts...)
		s = s[:len(s)-3]
	}
	parts = append([]string{s}, parts...)
	r := strings.Join(parts, ",") + fmt.Sprintf(".%02d", c)
	if neg {
		r = "-" + r
	}
	return r
}

func summary(label, amt string) string {
	pad := 50 - len(label) - len(amt)
	if pad < 1 {
		pad = 1
	}
	return label + strings.Repeat(" ", pad) + amt
}

func main() {
	reader := bufio.NewReaderSize(os.Stdin, 1<<20)
	writer := bufio.NewWriter(os.Stdout)
	defer writer.Flush()

	// readLine returns next non-empty line with \r\n trimmed
	readLine := func() (string, bool) {
		for {
			line, err := reader.ReadString('\n')
			if len(line) == 0 && err != nil {
				return "", false
			}
			line = strings.TrimRight(line, "\r\n")
			if strings.TrimSpace(line) != "" {
				return line, true
			}
			if err != nil {
				return "", false
			}
		}
	}

	nl, ok := readLine()
	if !ok {
		return
	}
	n, _ := strconv.Atoi(strings.TrimSpace(nl))

	var subtotal int64
	for i := 0; i < n; i++ {
		line, ok := readLine()
		if !ok {
			break
		}
		i1 := strings.IndexByte(line, ' ')
		qtyStr := line[:i1]
		rest := line[i1+1:]
		i2 := strings.IndexByte(rest, ' ')
		priceStr := rest[:i2]
		name := rest[i2+1:]

		qty, _ := strconv.ParseInt(qtyStr, 10, 64)
		price, _ := strconv.ParseInt(priceStr, 10, 64)
		total := qty * price
		subtotal += total

		var dn string
		if len(name) > 18 {
			dn = name[:17] + "~"
		} else {
			dn = name
		}
		fmt.Fprintf(writer, "%-18s%5s%11s%16s\n", dn, strconv.FormatInt(qty, 10), money(price), money(total))
	}

	fmt.Fprintln(writer, strings.Repeat("-", 50))

	var D, A int64
	last, _ := readLine()
	fields := strings.Fields(last)
	if len(fields) >= 2 {
		D, _ = strconv.ParseInt(fields[0], 10, 64)
		A, _ = strconv.ParseInt(fields[1], 10, 64)
	}

	fmt.Fprintln(writer, summary("Subtotal", money(subtotal)))

	// discount = round half away from zero of subtotal*D/100
	num := subtotal * D
	var disc int64
	if num >= 0 {
		disc = (num + 50) / 100
	} else {
		disc = -((-num + 50) / 100)
	}
	if D != 0 {
		label := "Discount " + strconv.FormatInt(D, 10) + "%"
		fmt.Fprintln(writer, summary(label, money(-disc)))
	}

	var adjStr string
	if A >= 0 {
		adjStr = "+" + money(A)
	} else {
		adjStr = "-" + money(-A)
	}
	fmt.Fprintln(writer, summary("Adjustment", adjStr))

	total := subtotal - disc + A
	fmt.Fprintln(writer, summary("TOTAL", money(total)))
}
```