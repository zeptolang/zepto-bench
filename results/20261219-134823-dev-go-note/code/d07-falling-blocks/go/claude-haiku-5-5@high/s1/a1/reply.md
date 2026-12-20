## Approach

- **Pieces** are stored as square boxes of bytes (`.` for empty). Clockwise rotation maps `new[r][c] = old[n-1-c][r]`, and counterclockwise maps `new[r][c] = old[c][n-1-r]`.
- **Legality** checks every filled cell of the box against the board bounds and emptiness. Empty box cells are ignored, so they may lie outside the board.
- **Drop** starts at row 0, column `(W-n)/2`. If that start is illegal, the game ends. Otherwise the moves run left to right. `v` and `!` lock the piece when it cannot fall. If the moves finish without a lock, the piece falls and locks.
- **Lock** writes the cells, removes full rows, and updates the combo. The level uses the rows removed by earlier pieces only, so it is computed before adding this piece's rows. The clear score is `level * (B + 50*(c-1) + E)`.
- **Garbage** checks row 0 before each of the K shifts. If row 0 is filled, the game ends and the rest is skipped. Otherwise every row moves up and a `#` row with one gap is added at the bottom.
- **Show and stats** scan the board directly. Heights are measured from the top filled cell, and holes are empty cells with a filled cell somewhere above them in the same column.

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
var board [][]byte
var score, removedTotal, pieces, combo int
var gameOver bool
var base map[byte][][]byte
var out *bufio.Writer

func mkShape(rows ...string) [][]byte {
	s := make([][]byte, len(rows))
	for i, r := range rows {
		s[i] = []byte(r)
	}
	return s
}

func rotate(sh [][]byte, cw bool) [][]byte {
	n := len(sh)
	ns := make([][]byte, n)
	for r := 0; r < n; r++ {
		ns[r] = make([]byte, n)
		for c := 0; c < n; c++ {
			if cw {
				ns[r][c] = sh[n-1-c][r]
			} else {
				ns[r][c] = sh[c][n-1-r]
			}
		}
	}
	return ns
}

func legal(sh [][]byte, row, col int) bool {
	for r := 0; r < len(sh); r++ {
		for c := 0; c < len(sh); c++ {
			if sh[r][c] == '.' {
				continue
			}
			R := row + r
			C := col + c
			if R < 0 || R >= H || C < 0 || C >= W {
				return false
			}
			if board[R][C] != '.' {
				return false
			}
		}
	}
	return true
}

func boardEmpty() bool {
	for r := 0; r < H; r++ {
		for c := 0; c < W; c++ {
			if board[r][c] != '.' {
				return false
			}
		}
	}
	return true
}

func lockPiece(sh [][]byte, row, col int) {
	n := len(sh)
	for r := 0; r < n; r++ {
		for c := 0; c < n; c++ {
			if sh[r][c] != '.' {
				board[row+r][col+c] = sh[r][c]
			}
		}
	}
	kept := make([][]byte, 0, H)
	k := 0
	for r := 0; r < H; r++ {
		full := true
		for c := 0; c < W; c++ {
			if board[r][c] == '.' {
				full = false
				break
			}
		}
		if full {
			k++
		} else {
			kept = append(kept, board[r])
		}
	}
	nb := make([][]byte, 0, H)
	for i := 0; i < k; i++ {
		row := make([]byte, W)
		for c := range row {
			row[c] = '.'
		}
		nb = append(nb, row)
	}
	nb = append(nb, kept...)
	board = nb
	pieces++
	if k == 0 {
		combo = 0
	} else {
		combo++
		level := 1 + removedTotal/10
		B := [5]int{0, 100, 300, 500, 800}[k]
		E := 0
		if boardEmpty() {
			E = 1000
		}
		pts := level * (B + 50*(combo-1) + E)
		score += pts
		fmt.Fprintf(out, "clear %d combo %d points %d\n", k, combo, pts)
		removedTotal += k
	}
}

func dropPiece(name byte, moves string) bool {
	sh := base[name]
	n := len(sh)
	row, col := 0, (W-n)/2
	if !legal(sh, row, col) {
		return false
	}
	locked := false
	for i := 0; i < len(moves) && !locked; i++ {
		switch moves[i] {
		case '<':
			if legal(sh, row, col-1) {
				col--
			}
		case '>':
			if legal(sh, row, col+1) {
				col++
			}
		case 'r', 'l':
			nsh := rotate(sh, moves[i] == 'r')
			offs := [6][2]int{{0, 0}, {0, -1}, {0, 1}, {-1, 0}, {0, -2}, {0, 2}}
			for _, o := range offs {
				if legal(nsh, row+o[0], col+o[1]) {
					sh = nsh
					row += o[0]
					col += o[1]
					break
				}
			}
		case 'v':
			if legal(sh, row+1, col) {
				row++
				score++
			} else {
				lockPiece(sh, row, col)
				locked = true
			}
		case '!':
			for legal(sh, row+1, col) {
				row++
				score += 2
			}
			lockPiece(sh, row, col)
			locked = true
		}
	}
	if !locked {
		for legal(sh, row+1, col) {
			row++
		}
		lockPiece(sh, row, col)
	}
	return true
}

func garbage(K, C int) bool {
	for i := 0; i < K; i++ {
		for c := 0; c < W; c++ {
			if board[0][c] != '.' {
				return false
			}
		}
		for r := 0; r < H-1; r++ {
			copy(board[r], board[r+1])
		}
		row := make([]byte, W)
		for c := 0; c < W; c++ {
			if c == C {
				row[c] = '.'
			} else {
				row[c] = '#'
			}
		}
		board[H-1] = row
	}
	return true
}

func show() {
	top := -1
	for r := 0; r < H && top < 0; r++ {
		for c := 0; c < W; c++ {
			if board[r][c] != '.' {
				top = r
				break
			}
		}
	}
	if top >= 0 {
		for r := top; r < H; r++ {
			out.WriteString("|")
			out.Write(board[r])
			out.WriteString("|\n")
		}
	}
	out.WriteString("+" + strings.Repeat("-", W) + "+\n")
}

func stats() {
	R := removedTotal
	fmt.Fprintf(out, "score %d rows %d level %d pieces %d\n", score, R, 1+R/10, pieces)
	out.WriteString("heights")
	for c := 0; c < W; c++ {
		h := 0
		for r := 0; r < H; r++ {
			if board[r][c] != '.' {
				h = H - r
				break
			}
		}
		fmt.Fprintf(out, " %d", h)
	}
	out.WriteString("\n")
	holes := 0
	for c := 0; c < W; c++ {
		seen := false
		for r := 0; r < H; r++ {
			if board[r][c] != '.' {
				seen = true
			} else if seen {
				holes++
			}
		}
	}
	fmt.Fprintf(out, "holes %d\n", holes)
}

func main() {
	out = bufio.NewWriter(os.Stdout)
	defer out.Flush()

	base = map[byte][][]byte{
		'I': mkShape("....", "IIII", "....", "...."),
		'O': mkShape("OO", "OO"),
		'T': mkShape(".T.", "TTT", "..."),
		'S': mkShape(".SS", "SS.", "..."),
		'Z': mkShape("ZZ.", ".ZZ", "..."),
		'J': mkShape("J..", "JJJ", "..."),
		'L': mkShape("..L", "LLL", "..."),
	}

	scanner := bufio.NewScanner(os.Stdin)
	scanner.Buffer(make([]byte, 1<<20), 1<<20)

	// read dimensions
	for scanner.Scan() {
		f := strings.Fields(scanner.Text())
		if len(f) == 0 {
			continue
		}
		W, _ = strconv.Atoi(f[0])
		H, _ = strconv.Atoi(f[1])
		break
	}
	board = make([][]byte, H)
	for r := 0; r < H; r++ {
		board[r] = make([]byte, W)
		for c := 0; c < W; c++ {
			board[r][c] = '.'
		}
	}

	cmdNum := 0
	for scanner.Scan() {
		f := strings.Fields(scanner.Text())
		if len(f) == 0 {
			continue
		}
		cmdNum++
		switch f[0] {
		case "drop":
			if gameOver {
				continue
			}
			moves := ""
			if len(f) >= 3 {
				moves = f[2]
			}
			name := f[1][0]
			if !dropPiece(name, moves) {
				gameOver = true
				fmt.Fprintf(out, "game over at command %d\n", cmdNum)
			}
		case "garbage":
			if gameOver {
				continue
			}
			K, _ := strconv.Atoi(f[1])
			C, _ := strconv.Atoi(f[2])
			if !garbage(K, C) {
				gameOver = true
				fmt.Fprintf(out, "game over at command %d\n", cmdNum)
			}
		case "show":
			show()
		case "stats":
			stats()
		}
	}
}
```