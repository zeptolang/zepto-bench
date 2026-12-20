## Changes

The change adds two node attributes, `margin=N` and `hidden`.

- **Margins** are added to the natural sizes of children, subtracted from the main-direction budget `M`, and applied as offsets in both directions. Each child's start is shifted by its margin, and the next child begins after the trailing margin. In the cross direction, the available size is reduced by 2 × margin, and the child is offset by its margin before `align` applies. The box itself is unchanged, so drawing and printed coordinates still refer to the box without margin.
- **Hidden nodes** are marked at parse time. A node is dead if it is hidden or if its parent is dead. Dead nodes are left out of their parent's child list, so measuring, layout and drawing never see them. They stay in the per-screen node list, so they are still printed as `NAME hidden` in input order. If the root is dead, the screen is left all `.`.

I traced the example by hand against the expected output (bar, a, c, e positions and the ready/end-aligned text) and the numbers match. I have not compiled or run the program.

```go
package main

import (
	"bufio"
	"container/heap"
	"fmt"
	"os"
	"strconv"
	"strings"
)

const (
	kRow = iota
	kCol
	kText
)

const (
	alStart = iota
	alCenter
	alEnd
	alStretch
)

const (
	jStart = iota
	jCenter
	jEnd
	jBetween
)

type Node struct {
	kind     int
	id       string
	hasID    bool
	hasW     bool
	hasH     bool
	w, h     int
	grow     int
	mn       int
	hasMax   bool
	mx       int
	pad      int
	gap      int
	margin   int
	hidden   bool
	dead     bool
	border   bool
	justify  int
	align    int
	lines    []string
	children []*Node
	natW     int
	natH     int
	x, y     int
	bw, bh   int
}

type Screen struct {
	W, H int
	root *Node
	all  []*Node
}

type rect struct{ x0, y0, x1, y1 int }

func (r rect) empty() bool { return r.x0 >= r.x1 || r.y0 >= r.y1 }

func inter(a, b rect) rect {
	return rect{imax(a.x0, b.x0), imax(a.y0, b.y0), imin(a.x1, b.x1), imin(a.y1, b.y1)}
}

func imax(a, b int) int {
	if a > b {
		return a
	}
	return b
}

func imin(a, b int) int {
	if a < b {
		return a
	}
	return b
}

func atoi(s string) int {
	v, err := strconv.Atoi(s)
	if err != nil {
		return 0
	}
	return v
}

type shHeap struct {
	items []int
	size  []int
}

func (h *shHeap) Len() int { return len(h.items) }
func (h *shHeap) Less(a, b int) bool {
	x, y := h.items[a], h.items[b]
	if h.size[x] != h.size[y] {
		return h.size[x] > h.size[y]
	}
	return x > y
}
func (h *shHeap) Swap(a, b int) { h.items[a], h.items[b] = h.items[b], h.items[a] }
func (h *shHeap) Push(v any)    { h.items = append(h.items, v.(int)) }
func (h *shHeap) Pop() any {
	n := len(h.items)
	v := h.items[n-1]
	h.items = h.items[:n-1]
	return v
}

func parseNode(line string) (int, *Node) {
	indent := 0
	for indent < len(line) && line[indent] == ' ' {
		indent++
	}
	level := indent / 2
	rest := line[indent:]
	content := ""
	if q := strings.IndexByte(rest, '"'); q >= 0 {
		e := strings.LastIndexByte(rest, '"')
		if e > q {
			content = rest[q+1 : e]
		}
		rest = rest[:q]
	}
	fields := strings.Fields(rest)
	if len(fields) == 0 {
		fields = []string{"text"}
	}
	n := &Node{}
	switch fields[0] {
	case "row":
		n.kind = kRow
	case "col":
		n.kind = kCol
	default:
		n.kind = kText
	}
	if n.kind == kText {
		n.align = alStart
		n.lines = strings.Split(content, `\n`)
	} else {
		n.align = alStretch
	}
	for _, f := range fields[1:] {
		if f == "border" {
			n.border = true
			continue
		}
		if f == "hidden" {
			n.hidden = true
			continue
		}
		k, v, ok := strings.Cut(f, "=")
		if !ok {
			continue
		}
		switch k {
		case "id":
			n.id = v
			n.hasID = true
		case "w":
			n.w = atoi(v)
			n.hasW = true
		case "h":
			n.h = atoi(v)
			n.hasH = true
		case "grow":
			n.grow = atoi(v)
		case "min":
			n.mn = atoi(v)
		case "max":
			n.mx = atoi(v)
			n.hasMax = true
		case "pad":
			n.pad = atoi(v)
		case "gap":
			n.gap = atoi(v)
		case "margin":
			n.margin = atoi(v)
		case "justify":
			switch v {
			case "center":
				n.justify = jCenter
			case "end":
				n.justify = jEnd
			case "between":
				n.justify = jBetween
			default:
				n.justify = jStart
			}
		case "align":
			switch v {
			case "start":
				n.align = alStart
			case "center":
				n.align = alCenter
			case "end":
				n.align = alEnd
			case "stretch":
				n.align = alStretch
			}
		}
	}
	return level, n
}

func measure(n *Node) {
	if n.kind == kText {
		w := 0
		for _, l := range n.lines {
			if len(l) > w {
				w = len(l)
			}
		}
		n.natW = w
		n.natH = len(n.lines)
	} else {
		k := len(n.children)
		sw, sh, mw, mh := 0, 0, 0, 0
		for _, c := range n.children {
			measure(c)
			sw += c.natW + 2*c.margin
			sh += c.natH + 2*c.margin
			mw = imax(mw, c.natW+2*c.margin)
			mh = imax(mh, c.natH+2*c.margin)
		}
		edge := n.pad
		if n.border {
			edge++
		}
		if n.kind == kRow {
			n.natW = sw + n.gap*imax(0, k-1) + 2*edge
			n.natH = mh + 2*edge
		} else {
			n.natH = sh + n.gap*imax(0, k-1) + 2*edge
			n.natW = mw + 2*edge
		}
	}
	if n.hasW {
		n.natW = n.w
	}
	if n.hasH {
		n.natH = n.h
	}
}

func layout(n *Node, x, y, w, h int) {
	n.x, n.y, n.bw, n.bh = x, y, w, h
	if n.kind == kText || len(n.children) == 0 {
		return
	}
	edge := n.pad
	if n.border {
		edge++
	}
	ix, iy := x+edge, y+edge
	iw := imax(0, w-2*edge)
	ih := imax(0, h-2*edge)
	k := len(n.children)
	row := n.kind == kRow
	mainInner, crossInner := ih, iw
	if row {
		mainInner, crossInner = iw, ih
	}
	M := mainInner - n.gap*(k-1)
	for _, c := range n.children {
		M -= 2 * c.margin
	}
	size := make([]int, k)
	fixedMain := make([]bool, k)
	sum := 0
	for i, c := range n.children {
		if row {
			size[i] = c.natW
			fixedMain[i] = c.hasW
		} else {
			size[i] = c.natH
			fixedMain[i] = c.hasH
		}
		sum += size[i]
	}
	rest := M - sum
	if rest > 0 {
		active := []int{}
		for i, c := range n.children {
			if c.grow > 0 && (!c.hasMax || size[i] < c.mx) {
				active = append(active, i)
			}
		}
		for len(active) > 0 && rest > 0 {
			G := 0
			for _, i := range active {
				G += n.children[i].grow
			}
			share := make([]int, len(active))
			anyReached := false
			for j, i := range active {
				c := n.children[i]
				share[j] = rest * c.grow / G
				if c.hasMax && size[i]+share[j] >= c.mx {
					anyReached = true
				}
			}
			if anyReached {
				next := []int{}
				for j, i := range active {
					c := n.children[i]
					if c.hasMax && size[i]+share[j] >= c.mx {
						rest -= c.mx - size[i]
						size[i] = c.mx
					} else {
						next = append(next, i)
					}
				}
				active = next
				continue
			}
			for j, i := range active {
				size[i] += share[j]
				rest -= share[j]
			}
			for rest > 0 {
				for _, i := range active {
					if rest == 0 {
						break
					}
					size[i]++
					rest--
				}
			}
			break
		}
	} else if rest < 0 {
		floor := make([]int, k)
		hp := &shHeap{size: size}
		for i, c := range n.children {
			floor[i] = imax(0, c.mn)
			if !fixedMain[i] && size[i] > floor[i] {
				hp.items = append(hp.items, i)
			}
		}
		heap.Init(hp)
		for rest < 0 && hp.Len() > 0 {
			i := heap.Pop(hp).(int)
			size[i]--
			rest++
			if size[i] > floor[i] {
				heap.Push(hp, i)
			}
		}
	}
	total := 0
	for _, s := range size {
		total += s
	}
	free := M - total
	gaps := make([]int, k-1)
	for j := range gaps {
		gaps[j] = n.gap
	}
	off := 0
	if free > 0 {
		switch n.justify {
		case jCenter:
			off = free / 2
		case jEnd:
			off = free
		case jBetween:
			if k >= 2 {
				kk := k - 1
				per := free / kk
				ext := free % kk
				for j := range gaps {
					gaps[j] += per
					if j < ext {
						gaps[j]++
					}
				}
			}
		}
	}
	pos := off
	for i, c := range n.children {
		m := c.margin
		var fixedCross bool
		var fc, natCross int
		if row {
			fixedCross = c.hasH
			fc = c.h
			natCross = c.natH
		} else {
			fixedCross = c.hasW
			fc = c.w
			natCross = c.natW
		}
		C := crossInner - 2*m
		if C < 0 {
			C = 0
		}
		var cs int
		if fixedCross {
			cs = fc
		} else if n.align == alStretch {
			cs = C
		} else {
			cs = imin(C, natCross)
		}
		d := C - cs
		coff := 0
		if d > 0 {
			if n.align == alCenter {
				coff = d / 2
			} else if n.align == alEnd {
				coff = d
			}
		}
		start := pos + m
		if row {
			layout(c, ix+start, iy+m+coff, size[i], cs)
		} else {
			layout(c, ix+m+coff, iy+start, cs, size[i])
		}
		pos = start + size[i] + m
		if i < k-1 {
			pos += gaps[i]
		}
	}
}

var g [][]byte

func drawBorder(b rect, cl rect) {
	c := inter(b, cl)
	if c.empty() {
		return
	}
	for _, yy := range [2]int{b.y0, b.y1 - 1} {
		if yy < c.y0 || yy >= c.y1 {
			continue
		}
		for x := c.x0; x < c.x1; x++ {
			ch := byte('-')
			if x == b.x0 || x == b.x1-1 {
				ch = '+'
			}
			g[yy][x] = ch
		}
	}
	for _, xx := range [2]int{b.x0, b.x1 - 1} {
		if xx < c.x0 || xx >= c.x1 {
			continue
		}
		for y := c.y0; y < c.y1; y++ {
			if y == b.y0 || y == b.y1-1 {
				continue
			}
			g[y][xx] = '|'
		}
	}
}

func draw(n *Node, cl rect) {
	if cl.empty() {
		return
	}
	if n.kind == kText {
		if n.bw <= 0 {
			return
		}
		for i, s := range n.lines {
			if i >= n.bh {
				break
			}
			var t string
			L := len(s)
			shift := 0
			if L > n.bw {
				t = s[:n.bw-1] + "~"
			} else {
				t = s
				switch n.align {
				case alCenter:
					shift = (n.bw - L) / 2
				case alEnd:
					shift = n.bw - L
				}
			}
			y := n.y + i
			if y < cl.y0 || y >= cl.y1 {
				continue
			}
			for j := 0; j < len(t); j++ {
				x := n.x + shift + j
				if x >= cl.x0 && x < cl.x1 {
					g[y][x] = t[j]
				}
			}
		}
		return
	}
	box := rect{n.x, n.y, n.x + n.bw, n.y + n.bh}
	if n.border {
		if n.bw >= 2 && n.bh >= 2 {
			drawBorder(box, cl)
		} else {
			c := inter(box, cl)
			for y := c.y0; y < c.y1; y++ {
				for x := c.x0; x < c.x1; x++ {
					g[y][x] = '#'
				}
			}
			return
		}
	}
	e := n.pad
	if n.border {
		e++
	}
	iw := imax(0, n.bw-2*e)
	ih := imax(0, n.bh-2*e)
	inner := rect{n.x + e, n.y + e, n.x + e + iw, n.y + e + ih}
	cl2 := inter(cl, inner)
	for _, c := range n.children {
		draw(c, cl2)
	}
}

func main() {
	sc := bufio.NewScanner(os.Stdin)
	sc.Buffer(make([]byte, 1<<20), 1<<24)
	var screens []*Screen
	var cur *Screen
	var stack []*Node
	for sc.Scan() {
		line := strings.TrimRight(sc.Text(), "\r")
		if strings.TrimSpace(line) == "" {
			continue
		}
		if strings.HasPrefix(line, "screen ") {
			f := strings.Fields(line)
			cur = &Screen{W: atoi(f[1]), H: atoi(f[2])}
			screens = append(screens, cur)
			stack = nil
			continue
		}
		if cur == nil {
			continue
		}
		lvl, n := parseNode(line)
		cur.all = append(cur.all, n)
		if lvl == 0 || len(stack) == 0 {
			cur.root = n
			n.dead = n.hidden
			stack = []*Node{n}
			continue
		}
		if lvl > len(stack) {
			lvl = len(stack)
		}
		p := stack[lvl-1]
		n.dead = n.hidden || p.dead
		if !n.dead {
			p.children = append(p.children, n)
		}
		stack = append(stack[:lvl], n)
	}

	out := bufio.NewWriter(os.Stdout)
	defer out.Flush()
	for _, s := range screens {
		g = make([][]byte, s.H)
		for y := 0; y < s.H; y++ {
			g[y] = make([]byte, s.W)
			for x := range g[y] {
				g[y][x] = '.'
			}
		}
		if s.root != nil && !s.root.dead {
			measure(s.root)
			layout(s.root, 0, 0, s.W, s.H)
			draw(s.root, rect{0, 0, s.W, s.H})
		}
		fmt.Fprintf(out, "screen %d %d\n", s.W, s.H)
		for y := 0; y < s.H; y++ {
			out.Write(g[y])
			out.WriteByte('\n')
		}
		for _, n := range s.all {
			if !n.hasID {
				continue
			}
			if n.dead {
				fmt.Fprintf(out, "%s hidden\n", n.id)
			} else {
				fmt.Fprintf(out, "%s %d %d %d %d\n", n.id, n.x, n.y, n.bw, n.bh)
			}
		}
	}
}
```