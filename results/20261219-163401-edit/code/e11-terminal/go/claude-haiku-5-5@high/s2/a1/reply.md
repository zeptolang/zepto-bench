```go
package main

import (
	"bufio"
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

var (
	W, H     int
	grid     [][]Cell
	cx, cy   int
	wrap     bool
	cur      Style
	top, bot int
	svX, svY int
	svWrap   bool
	svStyle  Style
	autowrap bool
	visible  bool
	history  []string
	bells    int
	tmpl     []Cell
	tabs     []bool

	altActive bool
	altGrid   [][]Cell
	altCx     int
	altCy     int
	altWrap   bool
	altStyle  Style
)

func defStyle() Style { return Style{fg: -1, bg: -1} }

func fillTmpl() {
	if len(tmpl) != W {
		tmpl = make([]Cell, W)
	}
	c := Cell{' ', Style{fg: -1, bg: cur.bg}}
	for i := range tmpl {
		tmpl[i] = c
	}
}

func fillSpan(y, a, b int) {
	if a >= b {
		return
	}
	fillTmpl()
	copy(grid[y][a:b], tmpl[a:b])
}

func rowString(r []Cell) string {
	bs := make([]byte, len(r))
	for i, c := range r {
		bs[i] = c.ch
	}
	return string(bs)
}

func newGrid() [][]Cell {
	g := make([][]Cell, H)
	for y := range g {
		g[y] = make([]Cell, W)
	}
	return g
}

func resetAll() {
	cur = defStyle()
	grid = newGrid()
	for y := range grid {
		fillSpan(y, 0, W)
	}
	cx, cy = 0, 0
	wrap = false
	top, bot = 0, H-1
	svX, svY = 0, 0
	svWrap = false
	svStyle = defStyle()
	autowrap = true
	visible = true
	tabs = make([]bool, W)
	for i := range tabs {
		tabs[i] = i%8 == 0
	}
	altActive = false
	altGrid = nil
}

func enterAlt() {
	if altActive {
		return
	}
	altGrid = grid
	altCx, altCy = cx, cy
	altWrap = wrap
	altStyle = cur
	grid = newGrid()
	for y := range grid {
		fillSpan(y, 0, W)
	}
	altActive = true
}

func leaveAlt() {
	if !altActive {
		return
	}
	grid = altGrid
	cx, cy = altCx, altCy
	wrap = altWrap
	cur = altStyle
	altGrid = nil
	altActive = false
}

func scrollUp(k, t, b int, toHist bool) {
	size := b - t + 1
	if k > size {
		k = size
	}
	if k <= 0 {
		return
	}
	if toHist && t == 0 && !altActive {
		for i := 0; i < k; i++ {
			history = append(history, rowString(grid[i]))
		}
	}
	old := make([][]Cell, k)
	copy(old, grid[t:t+k])
	copy(grid[t:b+1-k], grid[t+k:b+1])
	fillTmpl()
	for i := 0; i < k; i++ {
		r := old[i]
		copy(r, tmpl)
		grid[b-k+1+i] = r
	}
}

func scrollDown(k, t, b int) {
	size := b - t + 1
	if k > size {
		k = size
	}
	if k <= 0 {
		return
	}
	old := make([][]Cell, k)
	copy(old, grid[b+1-k:b+1])
	copy(grid[t+k:b+1], grid[t:b+1-k])
	fillTmpl()
	for i := 0; i < k; i++ {
		r := old[i]
		copy(r, tmpl)
		grid[t+i] = r
	}
}

func lineDown() {
	if cy == bot {
		scrollUp(1, top, bot, true)
	} else if cy != H-1 {
		cy++
	}
}

func lineUp() {
	if cy == top {
		scrollDown(1, top, bot)
	} else if cy != 0 {
		cy--
	}
}

func putChar(c byte) {
	if wrap {
		cx = 0
		lineDown()
		wrap = false
	}
	grid[cy][cx] = Cell{c, cur}
	if cx != W-1 {
		cx++
	} else {
		wrap = autowrap
	}
}

func isCtl(c byte) bool {
	return c == 27 || c == 10 || c == 13 || c == 8 || c == 9 || c == 7
}

func ctl(c byte) {
	switch c {
	case 13:
		cx = 0
		wrap = false
	case 10:
		lineDown()
		wrap = false
	case 8:
		if cx > 0 {
			cx--
		}
		wrap = false
	case 9:
		nx := W - 1
		for x := cx + 1; x < W; x++ {
			if tabs[x] {
				nx = x
				break
			}
		}
		cx = nx
		wrap = false
	case 7:
		bells++
	}
}

func esc2(d byte) {
	switch d {
	case '7':
		svX, svY = cx, cy
		svWrap = wrap
		svStyle = cur
	case '8':
		cx, cy = svX, svY
		wrap = svWrap
		cur = svStyle
	case 'D':
		lineDown()
		wrap = false
	case 'M':
		lineUp()
		wrap = false
	case 'E':
		cx = 0
		lineDown()
		wrap = false
	case 'H':
		tabs[cx] = true
	case 'c':
		resetAll()
	}
}

func validChars(p []byte) bool {
	for _, b := range p {
		if !(b >= '0' && b <= '9') && b != ';' {
			return false
		}
	}
	return true
}

func parseList(p []byte) []int {
	res := []int{}
	v := 0
	for _, b := range p {
		if b == ';' {
			res = append(res, v)
			v = 0
		} else {
			if v < 1000000000000 {
				v = v*10 + int(b-'0')
			}
		}
	}
	res = append(res, v)
	return res
}

func cursorUp(n int) {
	lim := 0
	if cy >= top {
		lim = top
	}
	cy = max(cy-n, lim)
}

func cursorDown(n int) {
	lim := H - 1
	if cy <= bot {
		lim = bot
	}
	cy = min(cy+n, lim)
}

func sgr(nums []int) {
	for i := 0; i < len(nums); i++ {
		v := nums[i]
		switch {
		case v == 0:
			cur = defStyle()
		case v == 1:
			cur.bold = true
		case v == 4:
			cur.under = true
		case v == 7:
			cur.rev = true
		case v == 22:
			cur.bold = false
		case v == 24:
			cur.under = false
		case v == 27:
			cur.rev = false
		case v >= 30 && v <= 37:
			cur.fg = v - 30
		case v >= 90 && v <= 97:
			cur.fg = v - 82
		case v == 39:
			cur.fg = -1
		case v >= 40 && v <= 47:
			cur.bg = v - 40
		case v >= 100 && v <= 107:
			cur.bg = v - 92
		case v == 49:
			cur.bg = -1
		case v == 38 || v == 48:
			if i+1 >= len(nums) || nums[i+1] != 5 || i+2 >= len(nums) {
				return
			}
			c := nums[i+2]
			if c <= 255 {
				if v == 38 {
					cur.fg = c
				} else {
					cur.bg = c
				}
			}
			i += 2
		}
	}
}

func csi(p []byte, cmd byte) {
	if len(p) > 0 && p[0] == '?' {
		if cmd != 'h' && cmd != 'l' {
			return
		}
		rest := p[1:]
		if !validChars(rest) {
			return
		}
		for _, v := range parseList(rest) {
			if v == 7 {
				autowrap = cmd == 'h'
				if cmd == 'l' {
					wrap = false
				}
			} else if v == 25 {
				visible = cmd == 'h'
			} else if v == 1049 {
				if cmd == 'h' {
					enterAlt()
				} else {
					leaveAlt()
				}
			}
		}
		return
	}
	if !validChars(p) {
		return
	}
	nums := parseList(p)
	get := func(i int) int {
		if i < len(nums) {
			return nums[i]
		}
		return 0
	}
	n1, n2 := get(0), get(1)
	d1 := func(v int) int {
		if v == 0 {
			return 1
		}
		return v
	}
	switch cmd {
	case 'A':
		cursorUp(d1(n1))
		wrap = false
	case 'B':
		cursorDown(d1(n1))
		wrap = false
	case 'C':
		cx = min(cx+d1(n1), W-1)
		wrap = false
	case 'D':
		cx = max(cx-d1(n1), 0)
		wrap = false
	case 'E':
		cursorDown(d1(n1))
		cx = 0
		wrap = false
	case 'F':
		cursorUp(d1(n1))
		cx = 0
		wrap = false
	case 'G':
		cx = min(d1(n1)-1, W-1)
		wrap = false
	case 'd':
		cy = min(d1(n1)-1, H-1)
		wrap = false
	case 'H', 'f':
		cy = min(d1(n1)-1, H-1)
		cx = min(d1(n2)-1, W-1)
		wrap = false
	case '@':
		n := min(d1(n1), W-cx)
		row := grid[cy]
		copy(row[cx+n:W], row[cx:W-n])
		fillSpan(cy, cx, cx+n)
	case 'P':
		n := min(d1(n1), W-cx)
		row := grid[cy]
		copy(row[cx:W-n], row[cx+n:W])
		fillSpan(cy, W-n, W)
	case 'X':
		n := min(d1(n1), W-cx)
		fillSpan(cy, cx, cx+n)
	case 'L':
		if cy >= top && cy <= bot {
			scrollDown(d1(n1), cy, bot)
			cx = 0
			wrap = false
		}
	case 'M':
		if cy >= top && cy <= bot {
			scrollUp(d1(n1), cy, bot, false)
			cx = 0
			wrap = false
		}
	case 'S':
		scrollUp(d1(n1), top, bot, true)
	case 'T':
		scrollDown(d1(n1), top, bot)
	case 'J':
		switch n1 {
		case 0:
			fillSpan(cy, cx, W)
			for y := cy + 1; y < H; y++ {
				fillSpan(y, 0, W)
			}
		case 1:
			for y := 0; y < cy; y++ {
				fillSpan(y, 0, W)
			}
			fillSpan(cy, 0, cx+1)
		case 2:
			for y := 0; y < H; y++ {
				fillSpan(y, 0, W)
			}
		}
	case 'K':
		switch n1 {
		case 0:
			fillSpan(cy, cx, W)
		case 1:
			fillSpan(cy, 0, cx+1)
		case 2:
			fillSpan(cy, 0, W)
		}
	case 'g':
		if n1 == 0 {
			tabs[cx] = false
		} else if n1 == 3 {
			for i := range tabs {
				tabs[i] = false
			}
		}
	case 'r':
		nt := d1(n1) - 1
		nb := n2
		if nb == 0 || nb > H {
			nb = H
		}
		nb--
		if nt < nb {
			top = nt
			bot = nb
			cx = 0
			cy = 0
			wrap = false
		}
	case 'm':
		sgr(nums)
	}
}

func main() {
	data, _ := io.ReadAll(os.Stdin)
	text := string(data)
	idx := strings.IndexByte(text, '\n')
	var header, rest string
	if idx < 0 {
		header = text
	} else {
		header = text[:idx]
		rest = text[idx+1:]
	}
	f := strings.Fields(header)
	W, _ = strconv.Atoi(f[0])
	H, _ = strconv.Atoi(f[1])

	raw := make([]byte, 0, len(rest))
	for i := 0; i < len(rest); i++ {
		c := rest[i]
		if c == '\r' || c == '\n' {
			continue
		}
		if c == '\\' && i+1 < len(rest) {
			d := rest[i+1]
			mapped := true
			switch d {
			case 'e':
				raw = append(raw, 27)
			case 'n':
				raw = append(raw, 10)
			case 'r':
				raw = append(raw, 13)
			case 'b':
				raw = append(raw, 8)
			case 't':
				raw = append(raw, 9)
			case 'a':
				raw = append(raw, 7)
			case '\\':
				raw = append(raw, '\\')
			default:
				mapped = false
			}
			if mapped {
				i++
				continue
			}
		}
		raw = append(raw, c)
	}

	resetAll()

	n := len(raw)
	i := 0
	for i < n {
		c := raw[i]
		if c == 27 {
			i++
			if i >= n {
				break
			}
			d := raw[i]
			if d == '[' {
				i++
				start := i
				for i < n {
					e := raw[i]
					if isCtl(e) {
						break
					}
					if e >= 32 && e <= 63 {
						i++
						continue
					}
					if e >= 64 && e <= 126 {
						csi(raw[start:i], e)
						i++
					}
					break
				}
			} else if isCtl(d) {
				// sequence ends without effect; control processed normally
			} else {
				i++
				esc2(d)
			}
		} else if isCtl(c) {
			ctl(c)
			i++
		} else {
			putChar(c)
			i++
		}
	}

	w := bufio.NewWriterSize(os.Stdout, 1<<16)
	defer w.Flush()

	vis := "hidden"
	if visible {
		vis = "visible"
	}
	w.WriteString("cursor " + strconv.Itoa(cx) + " " + strconv.Itoa(cy) + " " + vis)
	if wrap {
		w.WriteString(" wrap")
	}
	if altActive {
		w.WriteString(" alt")
	}
	w.WriteString("\n")
	w.WriteString("bells " + strconv.Itoa(bells) + "\n")
	w.WriteString("history " + strconv.Itoa(len(history)) + "\n")
	for _, line := range history {
		w.WriteString("|" + line + "|\n")
	}
	w.WriteString("screen\n")
	for y := 0; y < H; y++ {
		w.WriteString("|" + rowString(grid[y]) + "|\n")
	}
	w.WriteString("styles\n")
	def := defStyle()
	for y := 0; y < H; y++ {
		x := 0
		for x < W {
			st := grid[y][x].st
			if st == def {
				x++
				continue
			}
			x2 := x
			for x2+1 < W && grid[y][x2+1].st == st {
				x2++
			}
			var sb strings.Builder
			sb.WriteString(strconv.Itoa(y) + " " + strconv.Itoa(x) + "-" + strconv.Itoa(x2) + ":")
			if st.bold {
				sb.WriteString(" bold")
			}
			if st.under {
				sb.WriteString(" underline")
			}
			if st.rev {
				sb.WriteString(" reverse")
			}
			if st.fg >= 0 {
				sb.WriteString(" fg=" + strconv.Itoa(st.fg))
			}
			if st.bg >= 0 {
				sb.WriteString(" bg=" + strconv.Itoa(st.bg))
			}
			sb.WriteString("\n")
			w.WriteString(sb.String())
			x = x2 + 1
		}
	}
}
```