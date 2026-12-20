The program reads the items, computes each line total, and prints the columns. It rounds the discount with integer arithmetic (half away from zero), then prints the summary lines right-aligned in 50 columns. I haven't compiled or run it.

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
	if neg {
		c = -c
	}
	units := c / 100
	frac := c % 100
	s := strconv.FormatInt(units, 10)
	var b []byte
	for i := 0; i < len(s); i++ {
		if i > 0 && (len(s)-i)%3 == 0 {
			b = append(b, ',')
		}
		b = append(b, s[i])
	}
	res := fmt.Sprintf("%s.%02d", string(b), frac)
	if neg {
		res = "-" + res
	}
	return res
}

func main() {
	reader := bufio.NewReaderSize(os.Stdin, 1<<20)
	writer := bufio.NewWriter(os.Stdout)
	defer writer.Flush()

	var lines []string
	for {
		line, err := reader.ReadString('\n')
		t := strings.TrimSpace(line)
		if t != "" {
			lines = append(lines, t)
		}
		if err != nil {
			break
		}
	}

	if len(lines) == 0 {
		return
	}
	n, _ := strconv.Atoi(strings.TrimSpace(lines[0]))
	idx := 1

	var subtotal int64
	for i := 0; i < n; i++ {
		line := lines[idx]
		idx++
		parts := strings.SplitN(line, " ", 3)
		qty, _ := strconv.ParseInt(parts[0], 10, 64)
		price, _ := strconv.ParseInt(parts[1], 10, 64)
		name := ""
		if len(parts) > 2 {
			name = parts[2]
		}
		if len(name) > 18 {
			name = name[:17] + "~"
		}
		total := qty * price
		subtotal += total
		fmt.Fprintf(writer, "%-18s%5d%11s%16s\n", name, qty, money(price), money(total))
	}

	fmt.Fprintln(writer, strings.Repeat("-", 50))

	var D, A int64
	if idx < len(lines) {
		f := strings.Fields(lines[idx])
		if len(f) >= 1 {
			D, _ = strconv.ParseInt(f[0], 10, 64)
		}
		if len(f) >= 2 {
			A, _ = strconv.ParseInt(f[1], 10, 64)
		}
	}

	printRight := func(label, amt string) {
		fmt.Fprintf(writer, "%s%*s\n", label, 50-len(label), amt)
	}

	printRight("Subtotal", money(subtotal))

	var disc int64
	num := subtotal * D
	if num >= 0 {
		disc = (num + 50) / 100
	} else {
		disc = -((-num + 50) / 100)
	}
	if D != 0 {
		printRight("Discount "+strconv.FormatInt(D, 10)+"%", money(-disc))
	}

	adjSign := "+"
	a := A
	if A < 0 {
		adjSign = "-"
		a = -A
	}
	printRight("Adjustment", adjSign+money(a))

	total := subtotal - disc + A
	printRight("TOTAL", money(total))
}
```