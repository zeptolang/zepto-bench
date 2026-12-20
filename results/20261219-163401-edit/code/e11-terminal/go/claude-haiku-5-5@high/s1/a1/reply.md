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

type Style struct {
	bold, ul, rev bool
	fg, bg        int16
}

type Cell struct {
	ch byte
	st Style
}

var defStyle = Style{fg: -1, bg: -1}

var W, H int
var scr [][]Cell
var cx, cy int
var wrap bool
var cur Style
var top, bottom int
var sCx, sCy int
var sWrap bool
var sSt Style
var autowrap, visible bool
var hist []string
var bells int
var tabs []bool

var alt bool
var altScr [][]Cell
var aCx, aCy int
var aWrap bool
var aSt Style

func newGrid() [][]Cell {
	g := make([][]Cell, H)
	for y := range g {
		g[y] = make([]Cell, W)
	}
	return g
}

func blankCell() Cell { return Cell{' ', Style{fg: -1, bg: cur.bg}} }

func fillBlank(row []Cell) {
	bl := blankCell()
	for x := range row {
		row[x] = bl
	}
}

func eraseRange(y, a, b int) {
	for x := a; x <= b; x++ {
		scr[y][x] = blankCell()
	}
}

func scrollUp(k, t, b int, addHist bool) {
	size := b - t + 1
	if k > size {
		k = size
	}
	if k <= 0 {
		return
	}
	rm := make([][]Cell, k)
	for i := 0; i < k; i++ {
		rm[i] = scr[t+i]
	}
	if addHist && !alt {
		for i := 0; i < k; i++ {
			bs := make([]byte, W)
			for x := 0; x < W; x++ {
				bs[x] = rm[i][x].ch
			}
			hist = append(hist, string(bs))
		}
	}
	for r := t; r+k <= b; r++ {
		scr[r] = scr[r+k]
	}
	for i := 0; i < k; i++ {
		row := rm[i]
		fillBlank(row)
		scr[b-k+1+i] = row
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
	rm := make([][]Cell, k)
	for i := 0; i < k; i++ {
		rm[i] = scr[b-k+1+i]
	}
	for r := b; r-k >= t; r-- {
		scr[r] = scr[r-k]
	}
	for i := 0; i < k; i++ {
		row := rm[i]
		fillBlank(row)
		scr[t+i] = row
	}
}

func lineDown() {
	if cy == bottom {
		scrollUp(1, top, bottom, top == 0)
	} else if cy != H-1 {
		cy++
	}
}

func lineUp() {
	if cy == top {
		scrollDown(1, top, bottom)
	} else if cy != 0 {
		cy--
	}
}

func printChar(c byte) {
	if wrap {
		cx = 0
		lineDown()
		wrap = false
	}
	scr[cy][cx] = Cell{c, cur}
	if cx != W-1 {
		cx++
	} else if autowrap {
		wrap = true
	}
}

func reset() {
	for y := range scr {
		for x := range scr[y] {
			scr[y][x] = Cell{' ', defStyle}
		}
	}
	for x := range tabs {
		tabs[x] = x%8 == 0
	}
	alt = false
	altScr = nil
	cx, cy = 0, 0
	wrap = false
	cur = defStyle
	top = 0
	bottom = H - 1
	sCx, sCy = 0, 0
	sWrap = false
	sSt = defStyle
	autowrap = true
	visible = true
}

func parseList(p []byte) ([]int, bool) {
	var nums []int
	v := 0
	for _, c := range p {
		if c == ';' {
			nums = append(nums, v)
			v = 0
			continue
		}
		if c < '0' || c > '9' {
			return nil, false
		}
		v = v*10 + int(c-'0')
		if v > 1000000000 {
			v = 1000000000
		}
	}
	nums = append(nums, v)
	return nums, true
}

func maxi(a, b int) int {
	if a > b {
		return a
	}
	return b
}

func mini(a, b int) int {
	if a < b {
		return a
	}
	return b
}

func applySGR(nums []int) {
	for k := 0; k < len(nums); k++ {
		v := nums[k]
		switch {
		case v == 0:
			cur = defStyle
		case v == 1:
			cur.bold = true
		case v == 4:
			cur.ul = true
		case v == 7:
			cur.rev = true
		case v == 22:
			cur.bold = false
		case v == 24:
			cur.ul = false
		case v == 27:
			cur.rev = false
		case v >= 30 && v <= 37:
			cur.fg = int16(v - 30)
		case v >= 90 && v <= 97:
			cur.fg = int16(v - 90 + 8)
		case v == 39:
			cur.fg = -1
		case v >= 40 && v <= 47:
			cur.bg = int16(v - 40)
		case v >= 100 && v <= 107:
			cur.bg = int16(v - 100 + 8)
		case v == 49:
			cur.bg = -1
		case v == 38 || v == 48:
			if k+2 < len(nums) && nums[k+1] == 5 {
				c := nums[k+2]
				if c <= 255 {
					if v == 38 {
						cur.fg = int16(c)
					} else {
						cur.bg = int16(c)
					}
				}
				k += 2
			} else {
				return
			}
		}
	}
}

func csi(p []byte, cmd byte) {
	if len(p) > 0 && p[0] == '?' {
		if cmd != 'h' && cmd != 'l' {
			return
		}
		nums, ok := parseList(p[1:])
		if !ok {
			return
		}
		for _, v := range nums {
			switch v {
			case 7:
				autowrap = cmd == 'h'
				if cmd == 'l' {
					wrap = false
				}
			case 25:
				visible = cmd == 'h'
			case 1049:
				if cmd == 'h' && !alt {
					alt = true
					altScr = scr
					aCx, aCy, aWrap, aSt = cx, cy, wrap, cur
					scr = newGrid()
					for y := range scr {
						for x := range scr[y] {
							scr[y][x] = blankCell()
						}
					}
				} else if cmd == 'l' && alt {
					alt = false
					scr = altScr
					altScr = nil
					cx, cy, wrap, cur = aCx, aCy, aWrap, aSt
				}
			}
		}
		return
	}
	nums, ok := parseList(p)
	if !ok {
		return
	}
	get := func(k int) int {
		if k < len(nums) {
			return nums[k]
		}
		return 0
	}
	def1 := func(v int) int {
		if v == 0 {
			return 1
		}
		return v
	}
	cursorUp := func(k int) {
		lim := 0
		if cy >= top {
			lim = top
		}
		cy = maxi(cy-k, lim)
	}
	cursorDown := func(k int) {
		lim := H - 1
		if cy <= bottom {
			lim = bottom
		}
		cy = mini(cy+k, lim)
	}
	switch cmd {
	case 'A':
		cursorUp(def1(get(0)))
		wrap = false
	case 'B':
		cursorDown(def1(get(0)))
		wrap = false
	case 'C':
		cx = mini(cx+def1(get(0)), W-1)
		wrap = false
	case 'D':
		cx = maxi(cx-def1(get(0)), 0)
		wrap = false
	case 'E':
		cursorDown(def1(get(0)))
		cx = 0
		wrap = false
	case 'F':
		cursorUp(def1(get(0)))
		cx = 0
		wrap = false
	case 'G':
		cx = mini(def1(get(0))-1, W-1)
		wrap = false
	case 'd':
		cy = mini(def1(get(0))-1, H-1)
		wrap = false
	case 'H', 'f':
		cy = mini(def1(get(0))-1, H-1)
		cx = mini(def1(get(1))-1, W-1)
		wrap = false
	case 'g':
		switch get(0) {
		case 0:
			tabs[cx] = false
		case 3:
			for x := range tabs {
				tabs[x] = false
			}
		}
	case '@':
		k := def1(get(0))
		row := scr[cy]
		for x := W - 1; x >= cx+k; x-- {
			row[x] = row[x-k]
		}
		for x := cx; x < cx+k && x < W; x++ {
			row[x] = blankCell()
		}
	case 'P':
		k := def1(get(0))
		row := scr[cy]
		for x := cx; x < W; x++ {
			if x+k < W {
				row[x] = row[x+k]
			} else {
				row[x] = blankCell()
			}
		}
	case 'X':
		k := def1(get(0))
		for x := cx; x < cx+k && x < W; x++ {
			scr[cy][x] = blankCell()
		}
	case 'L':
		if cy >= top && cy <= bottom {
			scrollDown(def1(get(0)), cy, bottom)
			cx = 0
			wrap = false
		}
	case 'M':
		if cy >= top && cy <= bottom {
			scrollUp(def1(get(0)), cy, bottom, false)
			cx = 0
			wrap = false
		}
	case 'S':
		scrollUp(def1(get(0)), top, bottom, top == 0)
	case 'T':
		scrollDown(def1(get(0)), top, bottom)
	case 'J':
		switch get(0) {
		case 0:
			eraseRange(cy, cx, W-1)
			for y := cy + 1; y < H; y++ {
				eraseRange(y, 0, W-1)
			}
		case 1:
			for y := 0; y < cy; y++ {
				eraseRange(y, 0, W-1)
			}
			eraseRange(cy, 0, cx)
		case 2:
			for y := 0; y < H; y++ {
				eraseRange(y, 0, W-1)
			}
		}
	case 'K':
		switch get(0) {
		case 0:
			eraseRange(cy, cx, W-1)
		case 1:
			eraseRange(cy, 0, cx)
		case 2:
			eraseRange(cy, 0, W-1)
		}
	case 'r':
		t := def1(get(0)) - 1
		b := get(1)
		if b == 0 || b > H {
			b = H
		}
		b--
		if t < b {
			top = t
			bottom = b
			cx = 0
			cy = 0
			wrap = false
		}
	case 'm':
		applySGR(nums)
	}
}

func escape(st []byte, i int) int {
	n := len(st)
	if i+1 >= n {
		return n
	}
	c2 := st[i+1]
	if c2 == '[' {
		j := i + 2
		for j < n && st[j] >= 32 && st[j] <= 63 {
			j++
		}
		if j >= n {
			return n
		}
		if st[j] < 32 || st[j] > 126 {
			return j
		}
		csi(st[i+2:j], st[j])
		return j + 1
	}
	if c2 < 32 || c2 > 126 {
		return i + 1
	}
	switch c2 {
	case '7':
		sCx, sCy, sWrap, sSt = cx, cy, wrap, cur
	case '8':
		cx, cy, wrap, cur = sCx, sCy, sWrap, sSt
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
		reset()
	}
	return i + 2
}

func run(st []byte) {
	n := len(st)
	i := 0
	for i < n {
		c := st[i]
		switch {
		case c == 27:
			i = escape(st, i)
		case c == '\n':
			lineDown()
			wrap = false
			i++
		case c == '\r':
			cx = 0
			wrap = false
			i++
		case c == 8:
			if cx > 0 {
				cx--
			}
			wrap = false
			i++
		case c == 9:
			nc := W - 1
			for x := cx + 1; x < W; x++ {
				if tabs[x] {
					nc = x
					break
				}
			}
			cx = nc
			wrap = false
			i++
		case c == 7:
			bells++
			i++
		case c < 32 || c == 127:
			i++
		default:
			printChar(c)
			i++
		}
	}
}

func main() {
	data, _ := io.ReadAll(os.Stdin)
	lines := strings.Split(string(data), "\n")
	idx := 0
	for idx < len(lines) && strings.TrimSpace(lines[idx]) == "" {
		idx++
	}
	first := strings.Fields(lines[idx])
	W, _ = strconv.Atoi(first[0])
	H, _ = strconv.Atoi(first[1])

	var sb strings.Builder
	for _, ln := range lines[idx+1:] {
		sb.WriteString(strings.TrimRight(ln, "\r"))
	}
	s := sb.String()

	st := make([]byte, 0, len(s))
	for i := 0; i < len(s); i++ {
		c := s[i]
		if c == '\\' && i+1 < len(s) {
			i++
			switch s[i] {
			case 'e':
				st = append(st, 27)
			case 'n':
				st = append(st, 10)
			case 'r':
				st = append(st, 13)
			case 'b':
				st = append(st, 8)
			case 't':
				st = append(st, 9)
			case 'a':
				st = append(st, 7)
			case '\\':
				st = append(st, '\\')
			default:
				st = append(st, s[i])
			}
		} else {
			st = append(st, c)
		}
	}

	scr = newGrid()
	tabs = make([]bool, W)
	reset()

	run(st)

	w := bufio.NewWriter(os.Stdout)

	vis := "hidden"
	if visible {
		vis = "visible"
	}
	fmt.Fprintf(w, "cursor %d %d %s", cx, cy, vis)
	if wrap {
		w.WriteString(" wrap")
	}
	if alt {
		w.WriteString(" alt")
	}
	w.WriteString("\n")
	fmt.Fprintf(w, "bells %d\n", bells)
	fmt.Fprintf(w, "history %d\n", len(hist))
	for _, h := range hist {
		w.WriteString("|" + h + "|\n")
	}
	w.WriteString("screen\n")
	for y := 0; y < H; y++ {
		b := make([]byte, W)
		for x := 0; x < W; x++ {
			b[x] = scr[y][x].ch
		}
		w.WriteString("|" + string(b) + "|\n")
	}
	w.WriteString("styles\n")
	for y := 0; y < H; y++ {
		x := 0
		for x < W {
			sty := scr[y][x].st
			if sty == defStyle {
				x++
				continue
			}
			start := x
			for x+1 < W && scr[y][x+1].st == sty {
				x++
			}
			line := fmt.Sprintf("%d %d-%d:", y, start, x)
			if sty.bold {
				line += " bold"
			}
			if sty.ul {
				line += " underline"
			}
			if sty.rev {
				line += " reverse"
			}
			if sty.fg >= 0 {
				line += " fg=" + strconv.Itoa(int(sty.fg))
			}
			if sty.bg >= 0 {
				line += " bg=" + strconv.Itoa(int(sty.bg))
			}
			w.WriteString(line + "\n")
			x++
		}
	}
	w.Flush()
}
```