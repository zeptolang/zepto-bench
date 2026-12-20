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
var held byte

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

func bomb(row, col int) {
	level := 1 + removedTotal/10
	N := 0
	for r := row - 1; r <= row+1; r++ {
		for c := col - 1; c <= col+1; c++ {
			if r < 0 || r >= H || c < 0 || c >= W {
				continue
			}
			if board[r][c] != '.' {
				N++
				board[r][c] = '.'
			}
		}
	}
	pieces++
	combo = 0
	score += 10 * N * level
	fmt.Fprintf(out, "blast %d\n", N)
}

func lockAt(name byte, sh [][]byte, row, col int) {
	if name == 'B' {
		bomb(row, col)
		return
	}
	lockPiece(sh, row, col)
}

func dropPiece(name byte, moves string) bool {
	cur := name
	sh := base[cur]
	n := len(sh)
	row, col := 0, (W-n)/2
	if !legal(sh, row, col) {
		return false
	}
	locked := false
	hUsed := false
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
				lockAt(cur, sh, row, col)
				locked = true
			}
		case '!':
			for legal(sh, row+1, col) {
				row++
				score += 2
			}
			lockAt(cur, sh, row, col)
			locked = true
		case 'h':
			if !hUsed {
				hUsed = true
				if held == 0 {
					held = cur
					return true
				}
				cur, held = held, cur
				sh = base[cur]
				n = len(sh)
				row, col = 0, (W-n)/2
				if !legal(sh, row, col) {
					return false
				}
			}
		}
	}
	if !locked {
		for legal(sh, row+1, col) {
			row++
		}
		lockAt(cur, sh, row, col)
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
	hs := "-"
	if held != 0 {
		hs = string(held)
	}
	fmt.Fprintf(out, "held %s\n", hs)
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
		'B': mkShape("B"),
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