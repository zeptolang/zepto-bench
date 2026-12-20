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

func fmtNum(v float64) string {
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
	next := func() string {
		if !sc.Scan() {
			return ""
		}
		return sc.Text()
	}
	nextF := func() float64 {
		v, _ := strconv.ParseFloat(next(), 64)
		return v
	}

	n := int(nextF())
	T := make([]float64, n)
	X := make([]float64, n)
	Y := make([]float64, n)
	for i := 0; i < n; i++ {
		T[i] = nextF()
		X[i] = nextF()
		Y[i] = nextF()
	}
	L := make([]float64, n)
	seg := make([]float64, n-1)
	for i := 0; i < n-1; i++ {
		dx := X[i+1] - X[i]
		dy := Y[i+1] - Y[i]
		seg[i] = math.Sqrt(dx*dx + dy*dy)
		L[i+1] = L[i] + seg[i]
	}

	// locate idx and frac for t in [T0, Tlast]
	locate := func(t float64) (int, float64) {
		idx := sort.Search(n, func(k int) bool { return T[k] > t }) - 1
		if idx >= n-1 {
			return n - 1, 0
		}
		if idx < 0 {
			idx = 0
		}
		frac := (t - T[idx]) / (T[idx+1] - T[idx])
		return idx, frac
	}

	pathAt := func(t float64) float64 {
		if t <= T[0] {
			return 0
		}
		if t >= T[n-1] {
			return L[n-1]
		}
		idx, frac := locate(t)
		return L[idx] + frac*seg[idx]
	}

	q := int(nextF())
	w := bufio.NewWriter(os.Stdout)
	defer w.Flush()

	for ; q > 0; q-- {
		cmd := next()
		switch cmd {
		case "at":
			t := nextF()
			if t < T[0] || t > T[n-1] {
				fmt.Fprintln(w, "outside")
				continue
			}
			idx, frac := locate(t)
			var x, y float64
			if idx == n-1 {
				x, y = X[n-1], Y[n-1]
			} else {
				x = X[idx] + frac*(X[idx+1]-X[idx])
				y = Y[idx] + frac*(Y[idx+1]-Y[idx])
			}
			fmt.Fprintln(w, fmtNum(x)+" "+fmtNum(y))
		case "travel":
			t1 := nextF()
			t2 := nextF()
			d := pathAt(t2) - pathAt(t1)
			fmt.Fprintln(w, fmtNum(d))
		case "after":
			d := nextF()
			if d <= 0 {
				fmt.Fprintln(w, fmtNum(T[0]))
				continue
			}
			if d > L[n-1] {
				fmt.Fprintln(w, "never")
				continue
			}
			j := sort.Search(n, func(k int) bool { return L[k] >= d })
			if j < 1 {
				j = 1
			}
			s := seg[j-1]
			var t float64
			if s <= 0 {
				t = T[j]
			} else {
				frac := (d - L[j-1]) / s
				t = T[j-1] + frac*(T[j]-T[j-1])
			}
			fmt.Fprintln(w, fmtNum(t))
		case "near":
			px := nextF()
			py := nextF()
			best := math.Inf(1)
			for i := 0; i < n-1; i++ {
				ax, ay := X[i], Y[i]
				bx, by := X[i+1], Y[i+1]
				dx := bx - ax
				dy := by - ay
				l2 := dx*dx + dy*dy
				var dist float64
				if l2 == 0 {
					dist = math.Hypot(px-ax, py-ay)
				} else {
					t := ((px-ax)*dx + (py-ay)*dy) / l2
					if t < 0 {
						t = 0
					}
					if t > 1 {
						t = 1
					}
					cx := ax + t*dx
					cy := ay + t*dy
					dist = math.Hypot(px-cx, py-cy)
				}
				if dist < best {
					best = dist
				}
			}
			fmt.Fprintln(w, fmtNum(best))
		case "speed":
			dur := T[n-1] - T[0]
			v := L[n-1] / dur
			fmt.Fprintln(w, fmtNum(v))
		default:
			// unknown command; skip
		}
	}
}
```