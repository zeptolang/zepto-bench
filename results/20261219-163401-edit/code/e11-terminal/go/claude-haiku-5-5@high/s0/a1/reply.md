```go
package main

import (
	"bufio"
	"bytes"
	"fmt"
	"io"
	"os"
	"strconv"
	"strings"
)

type Style struct {
	bold, under, rev bool
	fg, bg           int
}

type Cell struct {
	ch byte
	st Style
}

var defStyle = Style{fg: -1, bg: -1}

type Term struct {
	W, H     int
	grid     [][]Cell
	cx, cy   int
	wrap     bool
	cur      Style
	top, bot int
	sx, sy   int
	swrap    bool
	sst      Style
	autowrap bool
	visible  bool
	hist     []string
	bells    int
	tabs     []bool

	alt     bool
	altGrid [][]Cell
	altCX   int
	altCY   int
	altWrap bool
	altCur  Style
}

func (t *Term) blank() Cell {
	return Cell{' ', Style{fg: -1, bg: t.cur.bg}}
}

func (t *Term) reset() {
	if t.grid == nil {
		t.grid = make([][]Cell, t.H)
		for y := range t.grid {
			t.grid[y] = make([]Cell, t.W)
		}
	}
	for y := 0; y < t.H; y++ {
		for x := 0; x < t.W; x++ {
			t.grid[y][x] = Cell{' ', defStyle}
		}
	}
	if t.tabs == nil {
		t.tabs = make([]bool, t.W)
	}
	for x := range t.tabs {
		t.tabs[x] = x%8 == 0
	}
	t.alt = false
	t.altGrid = nil
	t.cx, t.cy = 0, 0
	t.wrap = false
	t.cur = defStyle
	t.top = 0
	t.bot = t.H - 1
	t.sx, t.sy = 0, 0
	t.swrap = false
	t.sst = defStyle
	t.autowrap = true
	t.visible = true
}

func rowString(row []Cell) string {
	b := make([]byte, len(row))
	for i, c := range row {
		b[i] = c.ch
	}
	return string(b)
}

func (t *Term) fill(y, x0, x1 int) {
	b := t.blank()
	for x := x0; x < x1; x++ {
		t.grid[y][x] = b
	}
}

func (t *Term) scroll(top, bot, k int, up, hist bool) {
	size := bot - top + 1
	if k > size {
		k = size
	}
	if k <= 0 {
		return
	}
	if up {
		if hist && !t.alt {
			for i := 0; i < k; i++ {
				t.hist = append(t.hist, rowString(t.grid[top+i]))
			}
		}
		removed := make([][]Cell, k)
		copy(removed, t.grid[top:top+k])
		copy(t.grid[top:bot+1], t.grid[top+k:bot+1])
		for i := 0; i < k; i++ {
			r := removed[i]
			b := t.blank()
			for x := range r {
				r[x] = b
			}
			t.grid[bot-k+1+i] = r
		}
	} else {
		removed := make([][]Cell, k)
		copy(removed, t.grid[bot-k+1:bot+1])
		copy(t.grid[top+k:bot+1], t.grid[top:bot+1-k])
		for i := 0; i < k; i++ {
			r := removed[i]
			b := t.blank()
			for x := range r {
				r[x] = b
			}
			t.grid[top+i] = r
		}
	}
}

func (t *Term) lineDown() {
	if t.cy == t.bot {
		t.scroll(t.top, t.bot, 1, true, t.top == 0)
	} else if t.cy != t.H-1 {
		t.cy++
	}
}

func (t *Term) lineUp() {
	if t.cy == t.top {
		t.scroll(t.top, t.bot, 1, false, false)
	} else if t.cy != 0 {
		t.cy--
	}
}

func (t *Term) put(c byte) {
	if t.wrap {
		t.cx = 0
		t.lineDown()
		t.wrap = false
	}
	t.grid[t.cy][t.cx] = Cell{c, t.cur}
	if t.cx != t.W-1 {
		t.cx++
	} else if t.autowrap {
		t.wrap = true
	}
}

func parseNums(p []byte) []int {
	var res []int
	cur := 0
	for _, c := range p {
		if c == ';' {
			res = append(res, cur)
			cur = 0
		} else {
			cur = cur*10 + int(c-'0')
		}
	}
	res = append(res, cur)
	return res
}

func (t *Term) sgr(nums []int) {
	for i := 0; i < len(nums); i++ {
		v := nums[i]
		switch {
		case v == 0:
			t.cur = defStyle
		case v == 1:
			t.cur.bold = true
		case v == 4:
			t.cur.under = true
		case v == 7:
			t.cur.rev = true
		case v == 22:
			t.cur.bold = false
		case v == 24:
			t.cur.under = false
		case v == 27:
			t.cur.rev = false
		case v >= 30 && v <= 37:
			t.cur.fg = v - 30
		case v >= 90 && v <= 97:
			t.cur.fg = v - 82
		case v == 39:
			t.cur.fg = -1
		case v >= 40 && v <= 47:
			t.cur.bg = v - 40
		case v >= 100 && v <= 107:
			t.cur.bg = v - 92
		case v == 49:
			t.cur.bg = -1
		case v == 38 || v == 48:
			if i+2 >= len(nums) || nums[i+1] != 5 {
				return
			}
			c := nums[i+2]
			if c <= 255 {
				if v == 38 {
					t.cur.fg = c
				} else {
					t.cur.bg = c
				}
			}
			i += 2
		}
	}
}

func (t *Term) newBlankGrid() [][]Cell {
	g := make([][]Cell, t.H)
	for y := range g {
		g[y] = make([]Cell, t.W)
	}
	return g
}

func (t *Term) csi(p []byte, cmd byte) {
	priv := false
	if len(p) > 0 && p[0] == '?' {
		priv = true
		p = p[1:]
	}
	for _, c := range p {
		if !((c >= '0' && c <= '9') || c == ';') {
			return
		}
	}
	nums := parseNums(p)
	get := func(i int) int {
		if i < len(nums) {
			return nums[i]
		}
		return 0
	}
	one := func(i int) int {
		v := get(i)
		if v == 0 {
			return 1
		}
		return v
	}
	W, H := t.W, t.H
	if priv {
		if cmd == 'h' || cmd == 'l' {
			on := cmd == 'h'
			for _, v := range nums {
				switch v {
				case 7:
					t.autowrap = on
					if !on {
						t.wrap = false
					}
				case 25:
					t.visible = on
				case 1049:
					if on && !t.alt {
						t.alt = true
						t.altGrid = t.grid
						t.altCX, t.altCY, t.altWrap, t.altCur = t.cx, t.cy, t.wrap, t.cur
						t.grid = t.newBlankGrid()
						for y := 0; y < t.H; y++ {
							t.fill(y, 0, t.W)
						}
					} else if !on && t.alt {
						t.alt = false
						t.grid = t.altGrid
						t.cx, t.cy, t.wrap, t.cur = t.altCX, t.altCY, t.altWrap, t.altCur
						t.altGrid = nil
					}
				}
			}
		}
		return
	}
	switch cmd {
	case 'A':
		n := one(0)
		t.wrap = false
		lim := 0
		if t.cy >= t.top {
			lim = t.top
		}
		t.cy = max(t.cy-n, lim)
	case 'B':
		n := one(0)
		t.wrap = false
		lim := H - 1
		if t.cy <= t.bot {
			lim = t.bot
		}
		t.cy = min(t.cy+n, lim)
	case 'C':
		t.cx = min(t.cx+one(0), W-1)
		t.wrap = false
	case 'D':
		t.cx = max(t.cx-one(0), 0)
		t.wrap = false
	case 'E':
		n := one(0)
		t.wrap = false
		lim := H - 1
		if t.cy <= t.bot {
			lim = t.bot
		}
		t.cy = min(t.cy+n, lim)
		t.cx = 0
	case 'F':
		n := one(0)
		t.wrap = false
		lim := 0
		if t.cy >= t.top {
			lim = t.top
		}
		t.cy = max(t.cy-n, lim)
		t.cx = 0
	case 'G':
		t.cx = min(one(0)-1, W-1)
		t.wrap = false
	case 'd':
		t.cy = min(one(0)-1, H-1)
		t.wrap = false
	case 'H', 'f':
		t.cy = min(one(0)-1, H-1)
		t.cx = min(one(1)-1, W-1)
		t.wrap = false
	case 'g':
		switch get(0) {
		case 0:
			t.tabs[t.cx] = false
		case 3:
			for i := range t.tabs {
				t.tabs[i] = false
			}
		}
	case '@':
		n := one(0)
		row := t.grid[t.cy]
		k := min(n, W-t.cx)
		for j := W - 1; j >= t.cx+k; j-- {
			row[j] = row[j-k]
		}
		b := t.blank()
		for j := t.cx; j < t.cx+k; j++ {
			row[j] = b
		}
	case 'P':
		n := one(0)
		row := t.grid[t.cy]
		k := min(n, W-t.cx)
		for j := t.cx; j+k < W; j++ {
			row[j] = row[j+k]
		}
		b := t.blank()
		for j := W - k; j < W; j++ {
			row[j] = b
		}
	case 'X':
		n := one(0)
		t.fill(t.cy, t.cx, min(t.cx+n, W))
	case 'L':
		if t.cy >= t.top && t.cy <= t.bot {
			t.scroll(t.cy, t.bot, one(0), false, false)
			t.cx = 0
			t.wrap = false
		}
	case 'M':
		if t.cy >= t.top && t.cy <= t.bot {
			t.scroll(t.cy, t.bot, one(0), true, false)
			t.cx = 0
			t.wrap = false
		}
	case 'S':
		t.scroll(t.top, t.bot, one(0), true, t.top == 0)
	case 'T':
		t.scroll(t.top, t.bot, one(0), false, false)
	case 'J':
		switch get(0) {
		case 0:
			t.fill(t.cy, t.cx, W)
			for y := t.cy + 1; y < H; y++ {
				t.fill(y, 0, W)
			}
		case 1:
			for y := 0; y < t.cy; y++ {
				t.fill(y, 0, W)
			}
			t.fill(t.cy, 0, t.cx+1)
		case 2:
			for y := 0; y < H; y++ {
				t.fill(y, 0, W)
			}
		}
	case 'K':
		switch get(0) {
		case 0:
			t.fill(t.cy, t.cx, W)
		case 1:
			t.fill(t.cy, 0, t.cx+1)
		case 2:
			t.fill(t.cy, 0, W)
		}
	case 'r':
		newTop := one(0) - 1
		b := get(1)
		if b == 0 || b > H {
			b = H
		}
		newBot := b - 1
		if newTop < newBot {
			t.top = newTop
			t.bot = newBot
			t.cx = 0
			t.cy = 0
			t.wrap = false
		}
	case 'm':
		t.sgr(nums)
	}
}

func (t *Term) escape(s []byte, i int) int {
	n := len(s)
	if i+1 >= n {
		return n
	}
	d := s[i+1]
	if d == '[' {
		j := i + 2
		for j < n && s[j] >= 32 && s[j] <= 63 {
			j++
		}
		if j >= n {
			return n
		}
		if s[j] < 64 || s[j] > 126 {
			return j
		}
		t.csi(s[i+2:j], s[j])
		return j + 1
	}
	if d < 32 || d == 127 {
		return i + 1
	}
	switch d {
	case '7':
		t.sx, t.sy, t.swrap, t.sst = t.cx, t.cy, t.wrap, t.cur
	case '8':
		t.cx, t.cy, t.wrap, t.cur = t.sx, t.sy, t.swrap, t.sst
	case 'D':
		t.lineDown()
		t.wrap = false
	case 'M':
		t.lineUp()
		t.wrap = false
	case 'E':
		t.cx = 0
		t.lineDown()
		t.wrap = false
	case 'H':
		t.tabs[t.cx] = true
	case 'c':
		t.reset()
	}
	return i + 2
}

func (t *Term) process(s []byte) {
	n := len(s)
	i := 0
	for i < n {
		c := s[i]
		switch c {
		case 27:
			i = t.escape(s, i)
		case 13:
			t.cx = 0
			t.wrap = false
			i++
		case 10:
			t.lineDown()
			t.wrap = false
			i++
		case 8:
			if t.cx > 0 {
				t.cx--
			}
			t.wrap = false
			i++
		case 9:
			nx := t.W - 1
			for x := t.cx + 1; x < t.W; x++ {
				if t.tabs[x] {
					nx = x
					break
				}
			}
			t.cx = nx
			t.wrap = false
			i++
		case 7:
			t.bells++
			i++
		default:
			t.put(c)
			i++
		}
	}
}

func decode(rest []byte) []byte {
	out := make([]byte, 0, len(rest))
	for i := 0; i < len(rest); i++ {
		c := rest[i]
		if c == '\n' || c == '\r' {
			continue
		}
		if c == '\\' && i+1 < len(rest) {
			d := rest[i+1]
			mapped := true
			switch d {
			case 'e':
				out = append(out, 27)
			case 'n':
				out = append(out, 10)
			case 'r':
				out = append(out, 13)
			case 'b':
				out = append(out, 8)
			case 't':
				out = append(out, 9)
			case 'a':
				out = append(out, 7)
			case '\\':
				out = append(out, '\\')
			default:
				mapped = false
			}
			if mapped {
				i++
				continue
			}
		}
		out = append(out, c)
	}
	return out
}

func main() {
	data, _ := io.ReadAll(os.Stdin)
	idx := bytes.IndexByte(data, '\n')
	var header string
	var rest []byte
	if idx < 0 {
		header = string(data)
	} else {
		header = string(data[:idx])
		rest = data[idx+1:]
	}
	f := strings.Fields(header)
	W, _ := strconv.Atoi(f[0])
	H, _ := strconv.Atoi(f[1])

	s := decode(rest)
	t := &Term{W: W, H: H}
	t.reset()
	t.process(s)

	w := bufio.NewWriter(os.Stdout)
	defer w.Flush()

	vis := "hidden"
	if t.visible {
		vis = "visible"
	}
	fmt.Fprintf(w, "cursor %d %d %s", t.cx, t.cy, vis)
	if t.wrap {
		fmt.Fprint(w, " wrap")
	}
	if t.alt {
		fmt.Fprint(w, " alt")
	}
	fmt.Fprintln(w)
	fmt.Fprintf(w, "bells %d\n", t.bells)
	fmt.Fprintf(w, "history %d\n", len(t.hist))
	for _, line := range t.hist {
		fmt.Fprintf(w, "|%s|\n", line)
	}
	fmt.Fprintln(w, "screen")
	for y := 0; y < H; y++ {
		fmt.Fprintf(w, "|%s|\n", rowString(t.grid[y]))
	}
	fmt.Fprintln(w, "styles")
	for y := 0; y < H; y++ {
		x := 0
		for x < W {
			st := t.grid[y][x].st
			x1 := x
			for x1+1 < W && t.grid[y][x1+1].st == st {
				x1++
			}
			if st != defStyle {
				var words []string
				if st.bold {
					words = append(words, "bold")
				}
				if st.under {
					words = append(words, "underline")
				}
				if st.rev {
					words = append(words, "reverse")
				}
				if st.fg >= 0 {
					words = append(words, fmt.Sprintf("fg=%d", st.fg))
				}
				if st.bg >= 0 {
					words = append(words, fmt.Sprintf("bg=%d", st.bg))
				}
				fmt.Fprintf(w, "%d %d-%d:", y, x, x1)
				for _, wd := range words {
					fmt.Fprint(w, " "+wd)
				}
				fmt.Fprintln(w)
			}
			x = x1 + 1
		}
	}
}
```