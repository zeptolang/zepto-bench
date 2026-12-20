## Approach

- **Shapes:** Each piece is stored as an n×n grid of bytes (`n` = 4 for I, 2 for O, 3 for the rest), with `.` for empty cells. Clockwise rotation is `new[r][c] = old[n-1-c][r]`, and counterclockwise is `new[r][c] = old[c][n-1-r]`.
- **Legality:** A position is legal if every filled cell of the box lies on the board and on an empty board cell. Empty box cells are ignored.
- **Drop:** The piece starts at row 0, column `(W-n)/2`. If that position is illegal, the game ends at that command. Otherwise the moves run left to right. `v` and `!` lock the piece as specified. If the moves run out, the piece falls without scoring and locks.
- **Locking:** Filled cells are written to the board. Full rows are removed and empty rows are added at the top. The combo counter is reset or incremented. The level uses the rows removed by earlier pieces only, and the clear score is printed when `k > 0`.
- **Garbage:** Each of the K steps first checks row 0. If it is occupied, the game ends and the rest of the command is skipped. Otherwise the rows shift up and a `#` row with a gap at column C is added at the bottom.
- **Output:** `show` prints from the highest filled row down, followed by the bottom border. `stats` computes the score line, the column heights, and the count of holes (empty cells with a filled cell above them in the same column).
- **Game over:** Once the game is over, `drop` and `garbage` are ignored, while `show` and `stats` still work. The command counter counts every non-empty line.

```go
package main

import (
	"bufio"
	"fmt"
	"os"
	"strconv"
	"strings"
)

var shapeRows = map[byte][]string{
	'I': {"....", "IIII", "....", "...."},
	'O': {"OO", "OO"},
	'T': {".T.", "TTT", "..."},
	'S': {".SS", "SS.", "..."},
	'Z': {"ZZ.", ".ZZ", "..."},
	'J': {"J..", "JJJ", "..."},
	'L': {"..L", "LLL", "..."},
}

func copyCells(cells [][]byte) [][]byte {
	n := len(cells)
	res := make([][]byte, n)
	for i := range cells {
		res[i] = make([]byte, n)
		copy(res[i], cells[i])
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
	n := len(cells)
	for i := 0; i < n; i++ {
		for j := 0; j < n; j++ {
			if cells[i][j] != '.' {
				g.board[r+i][c+j] = letter
			}
		}
	}
	g.pieces++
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
	fmt.Printf("clear %d combo %d points %d\n", k, g.combo, pts)
}

// returns false if game over at start
func (g *game) drop(letter byte, moves string) bool {
	cells := copyCells(func() [][]byte {
		rows := shapeRows[letter]
		res := make([][]byte, len(rows))
		for i := range rows {
			res[i] = []byte(rows[i])
		}
		return res
	}())
	n := len(cells)
	r := 0
	c := (g.W - n) / 2
	if !g.legal(cells, r, c) {
		return false
	}
	locked := false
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
	out := bufio.NewWriter(os.Stdout)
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
	// helper to flush prints to out; we use fmt.Printf for clear lines, so
	// redirect everything through stdout ordering by using fmt directly.
	// To keep ordering consistent, we write all output via fmt to os.Stdout.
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
				fmt.Printf("game over at command %d\n", cmdNum)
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
					fmt.Printf("game over at command %d\n", cmdNum)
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
					fmt.Printf("|%s|\n", string(g.board[i]))
				}
			}
			fmt.Printf("+%s+\n", strings.Repeat("-", g.W))
		case "stats":
			level := 1 + g.removed/10
			fmt.Printf("score %d rows %d level %d pieces %d\n", g.score, g.removed, level, g.pieces)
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
			fmt.Printf("heights %s\n", strings.Join(hs, " "))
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
			fmt.Printf("holes %d\n", holes)
		}
	}
}
```