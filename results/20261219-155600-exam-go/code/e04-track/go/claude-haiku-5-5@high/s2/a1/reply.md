```go
package main

import (
	"bufio"
	"fmt"
	"math"
	"os"
	"sort"
	"strconv"
)

func f3(v float64) string {
	s := fmt.Sprintf("%.3f", v)
	if s == "-0.000" {
		return "0.000"
	}
	return s
}

func main() {
	sc := bufio.NewScanner(os.Stdin)
	sc.Buffer(make([]byte, 1<<20), 1<<20)
	sc.Split(bufio.ScanWords)
	w := bufio.NewWriter(os.Stdout)
	defer w.Flush()

	next := func() string {
		sc.Scan()
		return sc.Text()
	}
	nf := func() float64 {
		v, _ := strconv.ParseFloat(next(), 64)
		return v
	}

	n := int(nf())
	t := make([]float64, n)
	x := make([]float64, n)
	y := make([]float64, n)
	for i := 0; i < n; i++ {
		t[i] = nf()
		x[i] = nf()
		y[i] = nf()
	}
	cum := make([]float64, n)
	seg := make([]float64, n)
	for i := 1; i < n; i++ {
		seg[i-1] = math.Hypot(x[i]-x[i-1], y[i]-y[i-1])
		cum[i] = cum[i-1] + seg[i-1]
	}
	total := cum[n-1]
	t0 := t[0]
	tn := t[n-1]

	F := func(T float64) float64 {
		if T <= t0 {
			return 0
		}
		if T >= tn {
			return total
		}
		i := sort.Search(n, func(k int) bool { return t[k] > T }) - 1
		if i < 0 {
			i = 0
		}
		if i > n-2 {
			i = n - 2
		}
		return cum[i] + seg[i]*(T-t[i])/(t[i+1]-t[i])
	}

	q := int(nf())
	for ; q > 0; q-- {
		cmd := next()
		switch cmd {
		case "at":
			T := nf()
			if T < t0 || T > tn {
				fmt.Fprintln(w, "outside")
				break
			}
			i := sort.Search(n, func(k int) bool { return t[k] > T }) - 1
			if i < 0 {
				i = 0
			}
			if i > n-2 {
				i = n - 2
			}
			frac := (T - t[i]) / (t[i+1] - t[i])
			px := x[i] + (x[i+1]-x[i])*frac
			py := y[i] + (y[i+1]-y[i])*frac
			fmt.Fprintln(w, f3(px)+" "+f3(py))
		case "travel":
			t1 := nf()
			t2 := nf()
			ans := F(t2) - F(t1)
			fmt.Fprintln(w, f3(ans))
		case "after":
			D := nf()
			if D > total {
				fmt.Fprintln(w, "never")
				break
			}
			if D <= 0 {
				fmt.Fprintln(w, f3(t0))
				break
			}
			k := sort.Search(n, func(j int) bool { return cum[j] >= D })
			if k < 1 {
				k = 1
			}
			if k > n-1 {
				k = n - 1
			}
			i := k - 1
			var tm float64
			if seg[i] > 0 {
				tm = t[i] + (D-cum[i])/seg[i]*(t[i+1]-t[i])
			} else {
				tm = t[i]
			}
			fmt.Fprintln(w, f3(tm))
		case "near":
			X := nf()
			Y := nf()
			best := math.Inf(1)
			for i := 0; i+1 < n; i++ {
				ax, ay := x[i], y[i]
				bx, by := x[i+1], y[i+1]
				dx, dy := bx-ax, by-ay
				l2 := dx*dx + dy*dy
				var d float64
				if l2 == 0 {
					d = math.Hypot(X-ax, Y-ay)
				} else {
					s := ((X-ax)*dx + (Y-ay)*dy) / l2
					if s < 0 {
						s = 0
					}
					if s > 1 {
						s = 1
					}
					px := ax + s*dx
					py := ay + s*dy
					d = math.Hypot(X-px, Y-py)
				}
				if d < best {
					best = d
				}
			}
			fmt.Fprintln(w, f3(best))
		case "speed":
			fmt.Fprintln(w, f3(total/(tn-t0)))
		default:
			// unknown command; nothing to output
		}
	}
}
```