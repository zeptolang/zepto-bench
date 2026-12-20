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

var tt, xs, ys, cum, seg []float64
var n int

func f3(v float64) string {
	s := fmt.Sprintf("%.3f", v)
	if s == "-0.000" {
		return "0.000"
	}
	return s
}

// index k in [0,n-2] such that tt[k] <= t <= tt[k+1], assumes tt[0] <= t <= tt[n-1]
func segIndex(t float64) int {
	idx := sort.Search(n, func(i int) bool { return tt[i] > t }) - 1
	if idx > n-2 {
		idx = n - 2
	}
	if idx < 0 {
		idx = 0
	}
	return idx
}

func distAt(t float64) float64 {
	if t <= tt[0] {
		return 0
	}
	if t >= tt[n-1] {
		return cum[n-1]
	}
	k := segIndex(t)
	dt := tt[k+1] - tt[k]
	return cum[k] + seg[k]*(t-tt[k])/dt
}

func main() {
	reader := bufio.NewReaderSize(os.Stdin, 1<<20)
	writer := bufio.NewWriterSize(os.Stdout, 1<<20)
	defer writer.Flush()

	var tok = func() string {
		var s string
		_, err := fmt.Fscan(reader, &s)
		if err != nil {
			return ""
		}
		return s
	}
	var num = func() float64 {
		s := tok()
		v, _ := strconv.ParseFloat(s, 64)
		return v
	}

	n = int(num())
	tt = make([]float64, n)
	xs = make([]float64, n)
	ys = make([]float64, n)
	for i := 0; i < n; i++ {
		tt[i] = num()
		xs[i] = num()
		ys[i] = num()
	}
	cum = make([]float64, n)
	seg = make([]float64, n)
	for i := 0; i+1 < n; i++ {
		dx := xs[i+1] - xs[i]
		dy := ys[i+1] - ys[i]
		seg[i] = math.Sqrt(dx*dx + dy*dy)
		cum[i+1] = cum[i] + seg[i]
	}

	q := int(num())
	for ; q > 0; q-- {
		op := tok()
		switch op {
		case "at":
			t := num()
			if t < tt[0] || t > tt[n-1] {
				fmt.Fprintln(writer, "outside")
				continue
			}
			k := segIndex(t)
			dt := tt[k+1] - tt[k]
			f := (t - tt[k]) / dt
			x := xs[k] + (xs[k+1]-xs[k])*f
			y := ys[k] + (ys[k+1]-ys[k])*f
			fmt.Fprintf(writer, "%s %s\n", f3(x), f3(y))
		case "travel":
			t1 := num()
			t2 := num()
			a := distAt(t1)
			b := distAt(t2)
			fmt.Fprintln(writer, f3(b-a))
		case "after":
			d := num()
			total := cum[n-1]
			if d > total {
				fmt.Fprintln(writer, "never")
				continue
			}
			if d <= 0 {
				fmt.Fprintln(writer, f3(tt[0]))
				continue
			}
			j := sort.Search(n, func(i int) bool { return cum[i] >= d })
			if j == 0 {
				fmt.Fprintln(writer, f3(tt[0]))
				continue
			}
			if j >= n {
				fmt.Fprintln(writer, "never")
				continue
			}
			k := j - 1
			L := seg[k]
			var t float64
			if L <= 0 {
				t = tt[j]
			} else {
				t = tt[k] + (d-cum[k])/L*(tt[k+1]-tt[k])
			}
			fmt.Fprintln(writer, f3(t))
		case "near":
			px := num()
			py := num()
			best := math.Inf(1)
			for i := 0; i+1 < n; i++ {
				ax, ay := xs[i], ys[i]
				dx := xs[i+1] - ax
				dy := ys[i+1] - ay
				l2 := dx*dx + dy*dy
				var dist float64
				if l2 == 0 {
					ex := px - ax
					ey := py - ay
					dist = math.Sqrt(ex*ex + ey*ey)
				} else {
					s := ((px-ax)*dx + (py-ay)*dy) / l2
					if s < 0 {
						s = 0
					}
					if s > 1 {
						s = 1
					}
					qx := ax + s*dx - px
					qy := ay + s*dy - py
					dist = math.Sqrt(qx*qx + qy*qy)
				}
				if dist < best {
					best = dist
				}
			}
			if n == 1 {
				ex := px - xs[0]
				ey := py - ys[0]
				best = math.Sqrt(ex*ex + ey*ey)
			}
			fmt.Fprintln(writer, f3(best))
		case "speed":
			total := cum[n-1]
			dt := tt[n-1] - tt[0]
			fmt.Fprintln(writer, f3(total/dt))
		default:
			// unknown or empty token; stop if input ended
			if op == "" {
				return
			}
		}
	}
}
```