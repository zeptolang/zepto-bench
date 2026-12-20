```go
package main

import (
	"bufio"
	"fmt"
	"os"
	"strconv"
	"strings"
)

var W, H int
var grid [][]byte
var score, removed, pieces, combo int
var over bool
var out *bufio.Writer

var shapes = map[byte][][]byte{}

func mk(rows ...string) [][]byte {
	s := make([][]byte, len(rows))
	for i, r := range rows {
		s[i] = []byte(r)
	}
	return s
}

func clone(s [][]byte) [][]byte {
	c := make([][]byte, len(s))
	for i := range s {
		c[i] = make([]byte, len(s[i]))
		copy(c[i], s[i])
	}
	return c
}

func rotate(s [][]byte, cw bool) [][]byte {
	n := len(s)
	ns := make([][]byte, n)
	for i := 0; i < n; i++ {
		ns[i] = make([]byte, n)
		for j := 0; j < n; j++ {
			if cw {
				ns[i][j] = s[n-1-j][i]
			} else {
				ns[i][j] = s[j][n-1-i]
			}
		}
	}
	return ns
}

func legal(s [][]byte, pr, pc int) bool {
	n := len(s)
	for i := 0; i < n; i++ {
		for j := 0; j < n; j++ {
			if s[i][j] == '.' {
				continue
			}
			r := pr + i
			c := pc + j
			if r < 0 || r >= H || c < 0 || c >= W {
				return false
			}
			if grid[r][c] != '.' {
				return false
			}
		}
	}
	return true
}

func lock(s [][]byte, row, col int, p byte) {
	n := len(s)
	for i := 0; i < n; i++ {
		for j := 0; j < n; j++ {
			if s[i][j] != '.' {
				grid[row+i][col+j] = p
			}
		}
	}
	pieces++
	kept := [][]byte{}
	k := 0
	for r := 0; r < H; r++ {
		full := true
		for c := 0; c < W; c++ {
			if grid[r][c] == '.' {
				full = false
				break
			}
		}
		if full {
			k++
		} else {
			kept = append(kept, grid[r])
		}
	}
	if k == 0 {
		combo = 0
	} else {
		combo++
		level := 1 + removed/10
		bs := [5]int{0, 100, 300, 500, 800}
		B := bs[k]
		E := 0
		empty := true
		for _, r := range kept {
			for _, ch := range r {
				if ch != '.' {
					empty = false
					break
				}
			}
			if !empty {
				break
			}
		}
		if empty {
			E = 1000
		}
		pts := level * (B + 50*(combo-1) + E)
		score += pts
		fmt.Fprintf(out, "clear %d combo %d points %d\n", k, combo, pts)
		removed += k
	}
	newGrid := make([][]byte, 0, H)
	for i := 0; i < k; i++ {
		row := make([]byte, W)
		for c := range row {
			row[c] = '.'
		}
		newGrid = append(newGrid, row)
	}
	newGrid = append(newGrid, kept...)
	grid = newGrid
}

func doDrop(p byte, moves string) bool {
	s := clone(shapes[p])
	n := len(s)
	row, col := 0, (W-n)/2
	if !legal(s, row, col) {
		return false
	}
	pts := 0
	locked := false
	for i := 0; i < len(moves) && !locked; i++ {
		switch moves[i] {
		case '<':
			if legal(s, row, col-1) {
				col--
			}
		case '>':
			if legal(s, row, col+1) {
				col++
			}
		case 'r', 'l':
			ns := rotate(s, moves[i] == 'r')
			offs := [][2]int{{0, 0}, {0, -1}, {0, 1}, {-1, 0}, {0, -2}, {0, 2}}
			for _, o := range offs {
				if legal(ns, row+o[0], col+o[1]) {
					s = ns
					row += o[0]
					col += o[1]
					break
				}
			}
		case 'v':
			if legal(s, row+1, col) {
				row++
				pts++
			} else {
				locked = true
			}
		case '!':
			for legal(s, row+1, col) {
				row++
				pts += 2
			}
			locked = true
		}
	}
	if !locked {
		for legal(s, row+1, col) {
			row++
		}
	}
	score += pts
	lock(s, row, col, p)
	return true
}

func rowFilled(r int) bool {
	for c := 0; c < W; c++ {
		if grid[r][c] != '.' {
			return true
		}
	}
	return false
}

func main() {
	sc := bufio.NewScanner(os.Stdin)
	sc.Buffer(make([]byte, 1<<20), 1<<20)
	out = bufio.NewWriter(os.Stdout)
	defer out.Flush()

	shapes['I'] = mk("....", "IIII", "....", "....")
	shapes['O'] = mk("OO", "OO")
	shapes['T'] = mk(".T.", "TTT", "...")
	shapes['S'] = mk(".SS", "SS.", "...")
	shapes['Z'] = mk("ZZ.", ".ZZ", "...")
	shapes['J'] = mk("J..", "JJJ", "...")
	shapes['L'] = mk("..L", "LLL", "...")

	var header []string
	for sc.Scan() {
		t := strings.Fields(sc.Text())
		if len(t) > 0 {
			header = t
			break
		}
	}
	W, _ = strconv.Atoi(header[0])
	H, _ = strconv.Atoi(header[1])
	grid = make([][]byte, H)
	for r := 0; r < H; r++ {
		grid[r] = make([]byte, W)
		for c := range grid[r] {
			grid[r][c] = '.'
		}
	}

	N := 0
	for sc.Scan() {
		f := strings.Fields(sc.Text())
		if len(f) == 0 {
			continue
		}
		N++
		switch f[0] {
		case "drop":
			if over {
				continue
			}
			p := f[1][0]
			moves := ""
			if len(f) >= 3 {
				moves = f[2]
			}
			if !doDrop(p, moves) {
				over = true
				fmt.Fprintf(out, "game over at command %d\n", N)
			}
		case "garbage":
			if over {
				continue
			}
			K, _ := strconv.Atoi(f[1])
			C, _ := strconv.Atoi(f[2])
			for i := 0; i < K; i++ {
				if rowFilled(0) {
					over = true
					fmt.Fprintf(out, "game over at command %d\n", N)
					break
				}
				for r := 0; r < H-1; r++ {
					grid[r] = grid[r+1]
				}
				row := make([]byte, W)
				for c := range row {
					row[c] = '#'
				}
				row[C] = '.'
				grid[H-1] = row
			}
		case "show":
			top := -1
			for r := 0; r < H; r++ {
				if rowFilled(r) {
					top = r
					break
				}
			}
			if top >= 0 {
				for r := top; r < H; r++ {
					fmt.Fprintf(out, "|%s|\n", string(grid[r]))
				}
			}
			fmt.Fprintf(out, "+%s+\n", strings.Repeat("-", W))
		case "stats":
			fmt.Fprintf(out, "score %d rows %d level %d pieces %d\n", score, removed, 1+removed/10, pieces)
			hs := make([]string, W)
			for c := 0; c < W; c++ {
				h := 0
				for r := 0; r < H; r++ {
					if grid[r][c] != '.' {
						h = H - r
						break
					}
				}
				hs[c] = strconv.Itoa(h)
			}
			fmt.Fprintf(out, "heights %s\n", strings.Join(hs, " "))
			holes := 0
			for c := 0; c < W; c++ {
				seen := false
				for r := 0; r < H; r++ {
					if grid[r][c] != '.' {
						seen = true
					} else if seen {
						holes++
					}
				}
			}
			fmt.Fprintf(out, "holes %d\n", holes)
		}
	}
}
```