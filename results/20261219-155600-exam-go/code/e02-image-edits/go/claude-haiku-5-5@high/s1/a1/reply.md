```go
package main

import (
	"bufio"
	"io"
	"os"
	"strconv"
	"strings"
)

type pic [][]byte

func deepCopy(p pic) pic {
	n := make(pic, len(p))
	for i := range p {
		n[i] = make([]byte, len(p[i]))
		copy(n[i], p[i])
	}
	return n
}

func rotate(p pic, d int) pic {
	H := len(p)
	W := len(p[0])
	if d == 90 {
		n := make(pic, W)
		for i := 0; i < W; i++ {
			n[i] = make([]byte, H)
			for j := 0; j < H; j++ {
				n[i][j] = p[H-1-j][i]
			}
		}
		return n
	} else if d == 180 {
		n := make(pic, H)
		for i := 0; i < H; i++ {
			n[i] = make([]byte, W)
			for j := 0; j < W; j++ {
				n[i][j] = p[H-1-i][W-1-j]
			}
		}
		return n
	}
	// 270
	n := make(pic, W)
	for i := 0; i < W; i++ {
		n[i] = make([]byte, H)
		for j := 0; j < H; j++ {
			n[i][j] = p[j][W-1-i]
		}
	}
	return n
}

func main() {
	reader := bufio.NewReaderSize(os.Stdin, 1<<20)
	data, _ := io.ReadAll(reader)
	text := strings.ReplaceAll(string(data), "\r", "")
	lines := strings.Split(text, "\n")
	out := bufio.NewWriterSize(os.Stdout, 1<<20)
	defer out.Flush()

	idx := 0
	// skip empty leading lines
	for idx < len(lines) && strings.TrimSpace(lines[idx]) == "" {
		idx++
	}
	hdr := strings.Fields(lines[idx])
	idx++
	W, _ := strconv.Atoi(hdr[0])
	H, _ := strconv.Atoi(hdr[1])
	p := make(pic, H)
	for y := 0; y < H; y++ {
		row := strings.TrimSpace(lines[idx])
		idx++
		p[y] = make([]byte, W)
		copy(p[y], row)
	}

	var clip pic
	cmdNo := 0
	for ; idx < len(lines); idx++ {
		line := strings.TrimSpace(lines[idx])
		if line == "" {
			continue
		}
		cmdNo++
		f := strings.Fields(line)
		errOut := func() {
			out.WriteString("error " + strconv.Itoa(cmdNo) + "\n")
		}
		rows := len(p)
		cols := len(p[0])
		switch f[0] {
		case "rotate":
			d, _ := strconv.Atoi(f[1])
			p = rotate(p, d)
		case "flip":
			if f[1] == "h" {
				for y := 0; y < rows; y++ {
					r := p[y]
					for i, j := 0, cols-1; i < j; i, j = i+1, j-1 {
						r[i], r[j] = r[j], r[i]
					}
				}
			} else {
				for i, j := 0, rows-1; i < j; i, j = i+1, j-1 {
					p[i], p[j] = p[j], p[i]
				}
			}
		case "crop":
			X, _ := strconv.Atoi(f[1])
			Y, _ := strconv.Atoi(f[2])
			CW, _ := strconv.Atoi(f[3])
			CH, _ := strconv.Atoi(f[4])
			if CW <= 0 || CH <= 0 || X < 0 || Y < 0 || X+CW > cols || Y+CH > rows {
				errOut()
				continue
			}
			n := make(pic, CH)
			for i := 0; i < CH; i++ {
				n[i] = make([]byte, CW)
				copy(n[i], p[Y+i][X:X+CW])
			}
			p = n
		case "scale":
			K, _ := strconv.Atoi(f[1])
			if K <= 0 || cols*K > 500 || rows*K > 500 {
				errOut()
				continue
			}
			nr := rows * K
			nc := cols * K
			n := make(pic, nr)
			for i := 0; i < nr; i++ {
				n[i] = make([]byte, nc)
				src := p[i/K]
				for j := 0; j < nc; j++ {
					n[i][j] = src[j/K]
				}
			}
			p = n
		case "fill":
			X, _ := strconv.Atoi(f[1])
			Y, _ := strconv.Atoi(f[2])
			C := f[3][0]
			if X < 0 || Y < 0 || X >= cols || Y >= rows {
				errOut()
				continue
			}
			c := p[Y][X]
			if c != C {
				type pt struct{ x, y int }
				stack := []pt{{X, Y}}
				p[Y][X] = C
				for len(stack) > 0 {
					cur := stack[len(stack)-1]
					stack = stack[:len(stack)-1]
					dirs := [4]pt{{1, 0}, {-1, 0}, {0, 1}, {0, -1}}
					for _, d := range dirs {
						nx, ny := cur.x+d.x, cur.y+d.y
						if nx >= 0 && ny >= 0 && nx < cols && ny < rows && p[ny][nx] == c {
							p[ny][nx] = C
							stack = append(stack, pt{nx, ny})
						}
					}
				}
			}
		case "trim":
			c := p[0][0]
			allRow := func(y int) bool {
				for x := 0; x < len(p[y]); x++ {
					if p[y][x] != c {
						return false
					}
				}
				return true
			}
			allCol := func(x int) bool {
				for y := 0; y < len(p); y++ {
					if p[y][x] != c {
						return false
					}
				}
				return true
			}
			for len(p) > 1 && allRow(0) {
				p = p[1:]
			}
			for len(p) > 1 && allRow(len(p)-1) {
				p = p[:len(p)-1]
			}
			for len(p[0]) > 1 && allCol(0) {
				for y := range p {
					p[y] = p[y][1:]
				}
			}
			for len(p[0]) > 1 && allCol(len(p[0])-1) {
				for y := range p {
					p[y] = p[y][:len(p[y])-1]
				}
			}
		case "stamp":
			X, _ := strconv.Atoi(f[1])
			Y, _ := strconv.Atoi(f[2])
			if len(clip) == 0 {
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
						p[ty][tx] = clip[i][j]
					}
				}
			}
		case "copy":
			clip = deepCopy(p)
		case "count":
			C := f[1][0]
			cnt := 0
			for y := 0; y < rows; y++ {
				for x := 0; x < cols; x++ {
					if p[y][x] == C {
						cnt++
					}
				}
			}
			out.WriteString(strconv.Itoa(cnt) + "\n")
		case "print":
			out.WriteString(strconv.Itoa(len(p[0])) + " " + strconv.Itoa(len(p)) + "\n")
			for y := 0; y < len(p); y++ {
				out.Write(p[y])
				out.WriteString("\n")
			}
		}
	}
}
```