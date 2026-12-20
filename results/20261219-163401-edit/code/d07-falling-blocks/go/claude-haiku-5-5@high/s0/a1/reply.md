```go
package main

import (
	"bufio"
	"fmt"
	"os"
	"strconv"
	"strings"
)

var out *bufio.Writer

var shapeRows = map[byte][]string{
	'I': {"....", "IIII", "....", "...."},
	'O': {"OO", "OO"},
	'T': {".T.", "TTT", "..."},
	'S': {".SS", "SS.", "..."},
	'Z': {"ZZ.", ".ZZ", "..."},
	'J': {"J..", "JJJ", "..."},
	'L': {"..L", "LLL", "..."},
	'B': {"B"},
}

func shapeCells(letter byte) [][]byte {
	rows := shapeRows[letter]
	res := make([][]byte, len(rows))
	for i := range rows {
		res[i] = []byte(rows[i])
	}
	return res
}

func rotate(cells [][]byte, cw bool) [][]byte {
	n := len(cells)
	res := make([][]byte, n)
	for r := 0; r < n; r++ {
		res[r] = make([]byte, n)
		for c := 0; c < n; c++ {
			if cw {
				res[r][c] = cells[n-1-c][r]
			} else {
				res[r][c] = cells[c][n-1-r]
			}
		}
	}
	return res
}

type game struct {
	W, H    int
	board   [][]byte
	score   int
	removed int
	combo   int
	pieces  int
	held    byte
	over    bool
}

func (g *game) legal(cells [][]byte, r, c int) bool {
	n := len(cells)
	for i := 0; i < n; i++ {
		for j := 0; j < n; j++ {
			if cells[i][j] == '.' {
				continue
			}
			br := r + i
			bc := c + j
			if br < 0 || br >= g.H || bc < 0 || bc >= g.W {
				return false
			}
			if g.board[br][bc] != '.' {
				return false
			}
		}
	}
	return true
}

func (g *game) lock(cells [][]byte, r, c int, letter byte) {
	g.pieces++
	if letter == 'B' {
		level := 1 + g.removed/10
		N := 0
		for dr := -1; dr <= 1; dr++ {
			for dc := -1; dc <= 1; dc++ {
				rr, cc := r+dr, c+dc
				if rr < 0 || rr >= g.H || cc < 0 || cc >= g.W {
					continue
				}
				if g.board[rr][cc] != '.' {
					g.board[rr][cc] = '.'
					N++
				}
			}
		}
		g.combo = 0
		g.score += 10 * N * level
		fmt.Fprintf(out, "blast %d\n", N)
		return
	}
	n := len(cells)
	for i := 0; i < n; i++ {
		for j := 0; j < n; j++ {
			if cells[i][j] != '.' {
				g.board[r+i][c+j] = letter
			}
		}
	}
	// remove full rows
	kept := make([][]byte, 0, g.H)
	for i := 0; i < g.H; i++ {
		full := true
		for j := 0; j < g.W; j++ {
			if g.board[i][j] == '.' {
				full = false
				break
			}
		}
		if !full {
			kept = append(kept, g.board[i])
		}
	}
	k := g.H - len(kept)
	newBoard := make([][]byte, 0, g.H)
	for i := 0; i < k; i++ {
		row := make([]byte, g.W)
		for j := range row {
			row[j] = '.'
		}
		newBoard = append(newBoard, row)
	}
	newBoard = append(newBoard, kept...)
	g.board = newBoard

	level := 1 + g.removed/10
	if k == 0 {
		g.combo = 0
		return
	}
	g.combo++
	g.removed += k
	var B int
	switch k {
	case 1:
		B = 100
	case 2:
		B = 300
	case 3:
		B = 500
	default:
		B = 800
	}
	empty := true
	for i := 0; i < g.H && empty; i++ {
		for j := 0; j < g.W; j++ {
			if g.board[i][j] != '.' {
				empty = false
				break
			}
		}
	}
	E := 0
	if empty {
		E = 1000
	}
	pts := level * (B + 50*(g.combo-1) + E)
	g.score += pts
	fmt.Fprintf(out, "clear %d combo %d points %d\n", k, g.combo, pts)
}

// returns false if game over
func (g *game) drop(letter byte, moves string) bool {
	cells := shapeCells(letter)
	r := 0
	c := (g.W - len(cells)) / 2
	if !g.legal(cells, r, c) {
		return false
	}
	locked := false
	swapped := false
	offsets := [][2]int{{0, 0}, {0, -1}, {0, 1}, {-1, 0}, {0, -2}, {0, 2}}
	for i := 0; i < len(moves) && !locked; i++ {
		switch moves[i] {
		case '<':
			if g.legal(cells, r, c-1) {
				c--
			}
		case '>':
			if g.legal(cells, r, c+1) {
				c++
			}
		case 'r', 'l':
			nc := rotate(cells, moves[i] == 'r')
			for _, o := range offsets {
				if g.legal(nc, r+o[0], c+o[1]) {
					cells = nc
					r += o[0]
					c += o[1]
					break
				}
			}
		case 'v':
			if g.legal(cells, r+1, c) {
				r++
				g.score++
			} else {
				locked = true
			}
		case '!':
			for g.legal(cells, r+1, c) {
				r++
				g.score += 2
			}
			locked = true
		case 'h':
			if swapped {
				break
			}
			swapped = true
			if g.held == 0 {
				g.held = letter
				return true
			}
			old := g.held
			g.held = letter
			letter = old
			cells = shapeCells(letter)
			r = 0
			c = (g.W - len(cells)) / 2
			if !g.legal(cells, r, c) {
				return false
			}
		}
	}
	if !locked {
		for g.legal(cells, r+1, c) {
			r++
		}
	}
	g.lock(cells, r, c, letter)
	return true
}

func main() {
	reader := bufio.NewScanner(os.Stdin)
	reader.Buffer(make([]byte, 1<<20), 1<<20)
	out = bufio.NewWriter(os.Stdout)
	defer out.Flush()

	// read first non-empty line
	var W, H int
	for reader.Scan() {
		f := strings.Fields(reader.Text())
		if len(f) == 0 {
			continue
		}
		W, _ = strconv.Atoi(f[0])
		H, _ = strconv.Atoi(f[1])
		break
	}
	g := &game{W: W, H: H}
	g.board = make([][]byte, H)
	for i := range g.board {
		g.board[i] = make([]byte, W)
		for j := range g.board[i] {
			g.board[i][j] = '.'
		}
	}

	cmdNum := 0
	for reader.Scan() {
		f := strings.Fields(reader.Text())
		if len(f) == 0 {
			continue
		}
		cmdNum++
		switch f[0] {
		case "drop":
			if g.over {
				continue
			}
			letter := f[1][0]
			moves := ""
			if len(f) >= 3 {
				moves = f[2]
			}
			if !g.drop(letter, moves) {
				g.over = true
				fmt.Fprintf(out, "game over at command %d\n", cmdNum)
			}
		case "garbage":
			if g.over {
				continue
			}
			K, _ := strconv.Atoi(f[1])
			C, _ := strconv.Atoi(f[2])
			for i := 0; i < K; i++ {
				filled := false
				for j := 0; j < g.W; j++ {
					if g.board[0][j] != '.' {
						filled = true
						break
					}
				}
				if filled {
					g.over = true
					fmt.Fprintf(out, "game over at command %d\n", cmdNum)
					break
				}
				for y := 0; y < g.H-1; y++ {
					g.board[y] = g.board[y+1]
				}
				row := make([]byte, g.W)
				for j := range row {
					row[j] = '#'
				}
				row[C] = '.'
				g.board[g.H-1] = row
			}
		case "show":
			top := -1
			for i := 0; i < g.H && top < 0; i++ {
				for j := 0; j < g.W; j++ {
					if g.board[i][j] != '.' {
						top = i
						break
					}
				}
			}
			if top >= 0 {
				for i := top; i < g.H; i++ {
					fmt.Fprintf(out, "|%s|\n", string(g.board[i]))
				}
			}
			fmt.Fprintf(out, "+%s+\n", strings.Repeat("-", g.W))
		case "stats":
			level := 1 + g.removed/10
			fmt.Fprintf(out, "score %d rows %d level %d pieces %d\n", g.score, g.removed, level, g.pieces)
			var hs []string
			for c := 0; c < g.W; c++ {
				hgt := 0
				for i := 0; i < g.H; i++ {
					if g.board[i][c] != '.' {
						hgt = g.H - i
						break
					}
				}
				hs = append(hs, strconv.Itoa(hgt))
			}
			fmt.Fprintf(out, "heights %s\n", strings.Join(hs, " "))
			holes := 0
			for c := 0; c < g.W; c++ {
				seen := false
				for i := 0; i < g.H; i++ {
					if g.board[i][c] != '.' {
						seen = true
					} else if seen {
						holes++
					}
				}
			}
			fmt.Fprintf(out, "holes %d\n", holes)
			if g.held == 0 {
				fmt.Fprintf(out, "held -\n")
			} else {
				fmt.Fprintf(out, "held %c\n", g.held)
			}
		}
	}
}
```