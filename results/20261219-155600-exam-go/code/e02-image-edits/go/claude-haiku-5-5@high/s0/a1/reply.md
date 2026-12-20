```go
package main

import (
	"bufio"
	"os"
	"strconv"
	"strings"
)

type grid [][]byte

func copyGrid(g grid) grid {
	ng := make(grid, len(g))
	for i := range g {
		ng[i] = make([]byte, len(g[i]))
		copy(ng[i], g[i])
	}
	return ng
}

func main() {
	reader := bufio.NewReaderSize(os.Stdin, 1<<20)
	writer := bufio.NewWriterSize(os.Stdout, 1<<20)
	defer writer.Flush()

	readLine := func() (string, bool) {
		s, err := reader.ReadString('\n')
		if err != nil && len(s) == 0 {
			return "", false
		}
		s = strings.TrimRight(s, "\r\n")
		return s, true
	}

	// first line
	var first string
	for {
		l, ok := readLine()
		if !ok {
			return
		}
		if strings.TrimSpace(l) != "" {
			first = l
			break
		}
	}
	parts := strings.Fields(first)
	W, _ := strconv.Atoi(parts[0])
	H, _ := strconv.Atoi(parts[1])

	g := make(grid, H)
	for i := 0; i < H; i++ {
		l, _ := readLine()
		row := make([]byte, W)
		for j := 0; j < W && j < len(l); j++ {
			row[j] = l[j]
		}
		g[i] = row
	}

	var clip grid
	clipValid := false

	cmdNum := 0
	for {
		l, ok := readLine()
		if !ok {
			break
		}
		f := strings.Fields(l)
		if len(f) == 0 {
			continue
		}
		cmdNum++
		rows := len(g)
		cols := len(g[0])
		errOut := func() {
			writer.WriteString("error " + strconv.Itoa(cmdNum) + "\n")
		}
		num := func(s string) int {
			v, _ := strconv.Atoi(s)
			return v
		}
		switch f[0] {
		case "rotate":
			d := num(f[1])
			if d == 180 {
				ng := make(grid, rows)
				for i := 0; i < rows; i++ {
					ng[i] = make([]byte, cols)
					for j := 0; j < cols; j++ {
						ng[i][j] = g[rows-1-i][cols-1-j]
					}
				}
				g = ng
			} else if d == 90 {
				ng := make(grid, cols)
				for i := 0; i < cols; i++ {
					ng[i] = make([]byte, rows)
					for j := 0; j < rows; j++ {
						ng[i][j] = g[rows-1-j][i]
					}
				}
				g = ng
			} else if d == 270 {
				ng := make(grid, cols)
				for i := 0; i < cols; i++ {
					ng[i] = make([]byte, rows)
					for j := 0; j < rows; j++ {
						ng[i][j] = g[j][cols-1-i]
					}
				}
				g = ng
			}
		case "flip":
			if f[1] == "h" {
				for i := 0; i < rows; i++ {
					r := g[i]
					for a, b := 0, cols-1; a < b; a, b = a+1, b-1 {
						r[a], r[b] = r[b], r[a]
					}
				}
			} else {
				for a, b := 0, rows-1; a < b; a, b = a+1, b-1 {
					g[a], g[b] = g[b], g[a]
				}
			}
		case "crop":
			X := num(f[1])
			Y := num(f[2])
			w := num(f[3])
			h := num(f[4])
			if w == 0 || h == 0 || X < 0 || Y < 0 || X+w > cols || Y+h > rows {
				errOut()
				continue
			}
			ng := make(grid, h)
			for i := 0; i < h; i++ {
				ng[i] = make([]byte, w)
				copy(ng[i], g[Y+i][X:X+w])
			}
			g = ng
		case "scale":
			K := num(f[1])
			if K == 0 || cols*K > 500 || rows*K > 500 {
				errOut()
				continue
			}
			nr := rows * K
			nc := cols * K
			ng := make(grid, nr)
			for i := 0; i < nr; i++ {
				ng[i] = make([]byte, nc)
				for j := 0; j < nc; j++ {
					ng[i][j] = g[i/K][j/K]
				}
			}
			g = ng
		case "fill":
			X := num(f[1])
			Y := num(f[2])
			C := f[3][0]
			if X >= cols || Y >= rows {
				errOut()
				continue
			}
			c := g[Y][X]
			if c != C {
				type pt struct{ x, y int }
				queue := []pt{{X, Y}}
				g[Y][X] = C
				for qi := 0; qi < len(queue); qi++ {
					p := queue[qi]
					dirs := [4][2]int{{1, 0}, {-1, 0}, {0, 1}, {0, -1}}
					for _, d := range dirs {
						nx := p.x + d[0]
						ny := p.y + d[1]
						if nx < 0 || ny < 0 || nx >= cols || ny >= rows {
							continue
						}
						if g[ny][nx] == c {
							g[ny][nx] = C
							queue = append(queue, pt{nx, ny})
						}
					}
				}
			}
		case "trim":
			c := g[0][0]
			allRow := func(r []byte) bool {
				for _, v := range r {
					if v != c {
						return false
					}
				}
				return true
			}
			allCol := func(x int) bool {
				for i := 0; i < len(g); i++ {
					if g[i][x] != c {
						return false
					}
				}
				return true
			}
			// top
			for len(g) > 1 && allRow(g[0]) {
				g = g[1:]
			}
			// bottom
			for len(g) > 1 && allRow(g[len(g)-1]) {
				g = g[:len(g)-1]
			}
			// left
			for len(g[0]) > 1 && allCol(0) {
				for i := range g {
					g[i] = g[i][1:]
				}
			}
			// right
			for len(g[0]) > 1 && allCol(len(g[0])-1) {
				for i := range g {
					g[i] = g[i][:len(g[i])-1]
				}
			}
		case "stamp":
			X := num(f[1])
			Y := num(f[2])
			if !clipValid {
				errOut()
				continue
			}
			for i := 0; i < len(clip); i++ {
				ty := Y + i
				if ty < 0 || ty >= rows {
					continue
				}
				for j := 0; j < len(clip[i]); j++ {
					tx := X + j
					if tx < 0 || tx >= cols {
						continue
					}
					if clip[i][j] != '.' {
						g[ty][tx] = clip[i][j]
					}
				}
			}
		case "copy":
			clip = copyGrid(g)
			clipValid = true
		case "count":
			C := f[1][0]
			cnt := 0
			for i := 0; i < rows; i++ {
				for j := 0; j < cols; j++ {
					if g[i][j] == C {
						cnt++
					}
				}
			}
			writer.WriteString(strconv.Itoa(cnt) + "\n")
		case "print":
			writer.WriteString(strconv.Itoa(cols) + " " + strconv.Itoa(rows) + "\n")
			for i := 0; i < rows; i++ {
				writer.Write(g[i])
				writer.WriteByte('\n')
			}
		}
	}
}
```