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

type grid [][]byte

func deepCopy(g grid) grid {
	ng := make(grid, len(g))
	for i := range g {
		ng[i] = make([]byte, len(g[i]))
		copy(ng[i], g[i])
	}
	return ng
}

func rotate(g grid, d int) grid {
	H := len(g)
	W := len(g[0])
	if d == 180 {
		ng := make(grid, H)
		for y := 0; y < H; y++ {
			ng[y] = make([]byte, W)
			for x := 0; x < W; x++ {
				ng[y][x] = g[H-1-y][W-1-x]
			}
		}
		return ng
	}
	if d == 90 {
		// new size: W' = H columns, H' = W rows
		ng := make(grid, W)
		for y := 0; y < W; y++ {
			ng[y] = make([]byte, H)
			for x := 0; x < H; x++ {
				ng[y][x] = g[H-1-x][y]
			}
		}
		return ng
	}
	// 270
	ng := make(grid, W)
	for y := 0; y < W; y++ {
		ng[y] = make([]byte, H)
		for x := 0; x < H; x++ {
			ng[y][x] = g[x][W-1-y]
		}
	}
	return ng
}

func flipH(g grid) {
	for _, row := range g {
		for i, j := 0, len(row)-1; i < j; i, j = i+1, j-1 {
			row[i], row[j] = row[j], row[i]
		}
	}
}

func flipV(g grid) {
	for i, j := 0, len(g)-1; i < j; i, j = i+1, j-1 {
		g[i], g[j] = g[j], g[i]
	}
}

func allEq(row []byte, c byte) bool {
	for _, b := range row {
		if b != c {
			return false
		}
	}
	return true
}

func colAll(g grid, x int, c byte) bool {
	for _, row := range g {
		if row[x] != c {
			return false
		}
	}
	return true
}

func main() {
	data, _ := io.ReadAll(os.Stdin)
	tokens := strings.Fields(string(data))
	pos := 0
	next := func() string {
		t := tokens[pos]
		pos++
		return t
	}
	out := bufio.NewWriter(os.Stdout)
	defer out.Flush()

	W, _ := strconv.Atoi(next())
	H, _ := strconv.Atoi(next())
	_ = W
	g := make(grid, H)
	for i := 0; i < H; i++ {
		g[i] = []byte(next())
	}
	var clip grid
	cmdNum := 0
	atoi := func(s string) int {
		v, _ := strconv.Atoi(s)
		return v
	}
	for pos < len(tokens) {
		cmdNum++
		name := next()
		cw := len(g[0])
		ch := len(g)
		fail := func() {
			fmt.Fprintf(out, "error %d\n", cmdNum)
		}
		switch name {
		case "rotate":
			d := atoi(next())
			g = rotate(g, d)
		case "flip":
			t := next()
			if t == "h" {
				flipH(g)
			} else {
				flipV(g)
			}
		case "crop":
			X := atoi(next())
			Y := atoi(next())
			w := atoi(next())
			h := atoi(next())
			if w <= 0 || h <= 0 || X+w > cw || Y+h > ch {
				fail()
				continue
			}
			ng := make(grid, h)
			for i := 0; i < h; i++ {
				ng[i] = make([]byte, w)
				copy(ng[i], g[Y+i][X:X+w])
			}
			g = ng
		case "scale":
			k := atoi(next())
			if k <= 0 || cw*k > 500 || ch*k > 500 {
				fail()
				continue
			}
			nh := ch * k
			nw := cw * k
			ng := make(grid, nh)
			for i := 0; i < nh; i++ {
				ng[i] = make([]byte, nw)
				src := g[i/k]
				for j := 0; j < nw; j++ {
					ng[i][j] = src[j/k]
				}
			}
			g = ng
		case "fill":
			X := atoi(next())
			Y := atoi(next())
			C := next()[0]
			if X < 0 || Y < 0 || X >= cw || Y >= ch {
				fail()
				continue
			}
			c := g[Y][X]
			if c != C {
				stack := [][2]int{{X, Y}}
				g[Y][X] = C
				for len(stack) > 0 {
					p := stack[len(stack)-1]
					stack = stack[:len(stack)-1]
					dirs := [4][2]int{{1, 0}, {-1, 0}, {0, 1}, {0, -1}}
					for _, d := range dirs {
						nx, ny := p[0]+d[0], p[1]+d[1]
						if nx < 0 || ny < 0 || nx >= cw || ny >= ch {
							continue
						}
						if g[ny][nx] == c {
							g[ny][nx] = C
							stack = append(stack, [2]int{nx, ny})
						}
					}
				}
			}
		case "trim":
			c := g[0][0]
			for len(g) > 1 && allEq(g[0], c) {
				g = g[1:]
			}
			for len(g) > 1 && allEq(g[len(g)-1], c) {
				g = g[:len(g)-1]
			}
			for len(g[0]) > 1 && colAll(g, 0, c) {
				for i := range g {
					g[i] = g[i][1:]
				}
			}
			for len(g[0]) > 1 && colAll(g, len(g[0])-1, c) {
				for i := range g {
					g[i] = g[i][:len(g[i])-1]
				}
			}
		case "stamp":
			X := atoi(next())
			Y := atoi(next())
			if clip == nil || len(clip) == 0 {
				fail()
				continue
			}
			for cy := 0; cy < len(clip); cy++ {
				for cx := 0; cx < len(clip[cy]); cx++ {
					b := clip[cy][cx]
					if b == '.' {
						continue
					}
					tx := X + cx
					ty := Y + cy
					if tx < 0 || ty < 0 || tx >= cw || ty >= ch {
						continue
					}
					g[ty][tx] = b
				}
			}
		case "copy":
			clip = deepCopy(g)
		case "count":
			C := next()[0]
			cnt := 0
			for _, row := range g {
				for _, b := range row {
					if b == C {
						cnt++
					}
				}
			}
			fmt.Fprintf(out, "%d\n", cnt)
		case "print":
			fmt.Fprintf(out, "%d %d\n", len(g[0]), len(g))
			for _, row := range g {
				out.Write(row)
				out.WriteByte('\n')
			}
		default:
			// unknown command: treat as no-op
		}
	}
}
```