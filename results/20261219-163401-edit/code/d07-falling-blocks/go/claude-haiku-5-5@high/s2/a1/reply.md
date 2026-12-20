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
var gameOver bool
var score, rowsRemoved, pieces, combo int
var held byte
var out *bufio.Writer
var shapes map[byte][][]byte

func makeShape(rows []string) [][]byte {
	s := make([][]byte, len(rows))
	for i := range rows {
		s[i] = []byte(rows[i])
	}
	return s
}

func rotCW(s [][]byte) [][]byte {
	n := len(s)
	t := make([][]byte, n)
	for r := 0; r < n; r++ {
		t[r] = make([]byte, n)
		for c := 0; c < n; c++ {
			t[r][c] = s[n-1-c][r]
		}
	}
	return t
}

func rotCCW(s [][]byte) [][]byte {
	n := len(s)
	t := make([][]byte, n)
	for r := 0; r < n; r++ {
		t[r] = make([]byte, n)
		for c := 0; c < n; c++ {
			t[r][c] = s[c][n-1-r]
		}
	}
	return t
}

func legal(s [][]byte, row, col int) bool {
	for i := range s {
		for j := range s[i] {
			if s[i][j] == '.' {
				continue
			}
			br, bc := row+i, col+j
			if br < 0 || br >= H || bc < 0 || bc >= W || board[br][bc] != '.' {
				return false
			}
		}
	}
	return true
}

func emptyRow() []byte {
	r := make([]byte, W)
	for i := range r {
		r[i] = '.'
	}
	return r
}

func lockBomb(row, col int) {
	pieces++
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
	combo = 0
	level := 1 + rowsRemoved/10
	score += 10 * N * level
	fmt.Fprintf(out, "blast %d\n", N)
}

func lock(letter byte, s [][]byte, row, col int) {
	if letter == 'B' {
		lockBomb(row, col)
		return
	}
	for i := range s {
		for j := range s[i] {
			if s[i][j] != '.' {
				board[row+i][col+j] = s[i][j]
			}
		}
	}
	pieces++
	k := 0
	kept := make([][]byte, 0, H)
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
	if k == 0 {
		combo = 0
		return
	}
	combo++
	level := 1 + rowsRemoved/10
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
	nb := make([][]byte, 0, H)
	for i := 0; i < k; i++ {
		nb = append(nb, emptyRow())
	}
	nb = append(nb, kept...)
	board = nb
	empty := true
	for r := 0; r < H && empty; r++ {
		for c := 0; c < W; c++ {
			if board[r][c] != '.' {
				empty = false
				break
			}
		}
	}
	E := 0
	if empty {
		E = 1000
	}
	pts := level * (B + 50*(combo-1) + E)
	score += pts
	rowsRemoved += k
	fmt.Fprintf(out, "clear %d combo %d points %d\n", k, combo, pts)
}

func drop(letter byte, moves string) bool {
	s := shapes[letter]
	row, col := 0, (W-len(s))/2
	if !legal(s, row, col) {
		return false
	}
	locked := false
	hUsed := false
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
			var t [][]byte
			if moves[i] == 'r' {
				t = rotCW(s)
			} else {
				t = rotCCW(s)
			}
			offs := [6][2]int{{0, 0}, {0, -1}, {0, 1}, {-1, 0}, {0, -2}, {0, 2}}
			for _, o := range offs {
				if legal(t, row+o[0], col+o[1]) {
					s = t
					row += o[0]
					col += o[1]
					break
				}
			}
		case 'h':
			if !hUsed {
				hUsed = true
				if held == 0 {
					held = letter
					return true
				}
				letter, held = held, letter
				s = shapes[letter]
				row, col = 0, (W-len(s))/2
				if !legal(s, row, col) {
					return false
				}
			}
		case 'v':
			if legal(s, row+1, col) {
				row++
				score++
			} else {
				lock(letter, s, row, col)
				locked = true
			}
		case '!':
			for legal(s, row+1, col) {
				row++
				score += 2
			}
			lock(letter, s, row, col)
			locked = true
		}
	}
	if !locked {
		for legal(s, row+1, col) {
			row++
		}
		lock(letter, s, row, col)
	}
	return true
}

func hasFilled(r int) bool {
	for c := 0; c < W; c++ {
		if board[r][c] != '.' {
			return true
		}
	}
	return false
}

func show() {
	top := -1
	for r := 0; r < H; r++ {
		if hasFilled(r) {
			top = r
			break
		}
	}
	if top >= 0 {
		for r := top; r < H; r++ {
			fmt.Fprintf(out, "|%s|\n", string(board[r]))
		}
	}
	fmt.Fprintf(out, "+%s+\n", strings.Repeat("-", W))
}

func stats() {
	level := 1 + rowsRemoved/10
	fmt.Fprintf(out, "score %d rows %d level %d pieces %d\n", score, rowsRemoved, level, pieces)
	var sb strings.Builder
	sb.WriteString("heights")
	for c := 0; c < W; c++ {
		h := 0
		for r := 0; r < H; r++ {
			if board[r][c] != '.' {
				h = H - r
				break
			}
		}
		sb.WriteString(" " + strconv.Itoa(h))
	}
	fmt.Fprintln(out, sb.String())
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
	if held == 0 {
		fmt.Fprintln(out, "held -")
	} else {
		fmt.Fprintf(out, "held %c\n", held)
	}
}

func main() {
	out = bufio.NewWriter(os.Stdout)
	defer out.Flush()

	shapes = map[byte][][]byte{
		'I': makeShape([]string{"....", "IIII", "....", "...."}),
		'O': makeShape([]string{"OO", "OO"}),
		'T': makeShape([]string{".T.", "TTT", "..."}),
		'S': makeShape([]string{".SS", "SS.", "..."}),
		'Z': makeShape([]string{"ZZ.", ".ZZ", "..."}),
		'J': makeShape([]string{"J..", "JJJ", "..."}),
		'L': makeShape([]string{"..L", "LLL", "..."}),
		'B': makeShape([]string{"B"}),
	}

	sc := bufio.NewScanner(os.Stdin)
	sc.Buffer(make([]byte, 1<<20), 1<<20)

	// first non-empty line: W H
	for sc.Scan() {
		f := strings.Fields(sc.Text())
		if len(f) == 0 {
			continue
		}
		W, _ = strconv.Atoi(f[0])
		H, _ = strconv.Atoi(f[1])
		break
	}
	board = make([][]byte, H)
	for r := 0; r < H; r++ {
		board[r] = emptyRow()
	}

	cmdNum := 0
	for sc.Scan() {
		f := strings.Fields(sc.Text())
		if len(f) == 0 {
			continue
		}
		cmdNum++
		switch f[0] {
		case "drop":
			if gameOver {
				continue
			}
			p := f[1][0]
			moves := ""
			if len(f) >= 3 {
				moves = f[2]
			}
			if !drop(p, moves) {
				gameOver = true
				fmt.Fprintf(out, "game over at command %d\n", cmdNum)
			}
		case "garbage":
			if gameOver {
				continue
			}
			K, _ := strconv.Atoi(f[1])
			C, _ := strconv.Atoi(f[2])
			for i := 0; i < K; i++ {
				if hasFilled(0) {
					gameOver = true
					fmt.Fprintf(out, "game over at command %d\n", cmdNum)
					break
				}
				for r := 0; r < H-1; r++ {
					board[r] = board[r+1]
				}
				nr := make([]byte, W)
				for c := range nr {
					nr[c] = '#'
				}
				nr[C] = '.'
				board[H-1] = nr
			}
		case "show":
			show()
		case "stats":
			stats()
		}
	}
}
```