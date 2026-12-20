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
var score, rowsRemoved, pieces, combo int
var gameOver bool
var cmdNum int
var out *bufio.Writer

var shapes map[byte][][]byte

func mkShape(rows ...string) [][]byte {
	n := len(rows)
	b := make([][]byte, n)
	for i, s := range rows {
		b[i] = make([]byte, n)
		for j := 0; j < n; j++ {
			if s[j] != '.' {
				b[i][j] = s[j]
			}
		}
	}
	return b
}

func rotCW(b [][]byte) [][]byte {
	n := len(b)
	nb := make([][]byte, n)
	for r := 0; r < n; r++ {
		nb[r] = make([]byte, n)
		for c := 0; c < n; c++ {
			nb[r][c] = b[n-1-c][r]
		}
	}
	return nb
}

func rotCCW(b [][]byte) [][]byte {
	n := len(b)
	nb := make([][]byte, n)
	for r := 0; r < n; r++ {
		nb[r] = make([]byte, n)
		for c := 0; c < n; c++ {
			nb[r][c] = b[c][n-1-r]
		}
	}
	return nb
}

func legal(b [][]byte, r, c int) bool {
	for i, row := range b {
		for j, ch := range row {
			if ch == 0 {
				continue
			}
			y := r + i
			x := c + j
			if y < 0 || y >= H || x < 0 || x >= W {
				return false
			}
			if board[y][x] != 0 {
				return false
			}
		}
	}
	return true
}

func lock(b [][]byte, r, c int) {
	for i, row := range b {
		for j, ch := range row {
			if ch != 0 {
				board[r+i][c+j] = ch
			}
		}
	}
	k := 0
	kept := make([][]byte, 0, H)
	for y := 0; y < H; y++ {
		full := true
		for x := 0; x < W; x++ {
			if board[y][x] == 0 {
				full = false
				break
			}
		}
		if full {
			k++
		} else {
			kept = append(kept, board[y])
		}
	}
	nb := make([][]byte, 0, H)
	for i := 0; i < k; i++ {
		nb = append(nb, make([]byte, W))
	}
	nb = append(nb, kept...)
	board = nb
	pieces++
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
	empty := true
	for y := 0; y < H && empty; y++ {
		for x := 0; x < W; x++ {
			if board[y][x] != 0 {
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

func drop(letter byte, moves string) {
	if gameOver {
		return
	}
	box := shapes[letter]
	n := len(box)
	r := 0
	c := (W - n) / 2
	if !legal(box, r, c) {
		gameOver = true
		fmt.Fprintf(out, "game over at command %d\n", cmdNum)
		return
	}
	locked := false
	offs := [][2]int{{0, 0}, {0, -1}, {0, 1}, {-1, 0}, {0, -2}, {0, 2}}
	for i := 0; i < len(moves) && !locked; i++ {
		switch moves[i] {
		case '<':
			if legal(box, r, c-1) {
				c--
			}
		case '>':
			if legal(box, r, c+1) {
				c++
			}
		case 'r', 'l':
			var nb [][]byte
			if moves[i] == 'r' {
				nb = rotCW(box)
			} else {
				nb = rotCCW(box)
			}
			for _, o := range offs {
				nr := r + o[0]
				nc := c + o[1]
				if legal(nb, nr, nc) {
					box = nb
					r = nr
					c = nc
					break
				}
			}
		case 'v':
			if legal(box, r+1, c) {
				r++
				score++
			} else {
				lock(box, r, c)
				locked = true
			}
		case '!':
			for legal(box, r+1, c) {
				r++
				score += 2
			}
			lock(box, r, c)
			locked = true
		}
	}
	if !locked {
		for legal(box, r+1, c) {
			r++
		}
		lock(box, r, c)
	}
}

func garbage(K, C int) {
	if gameOver {
		return
	}
	for i := 0; i < K; i++ {
		for x := 0; x < W; x++ {
			if board[0][x] != 0 {
				gameOver = true
				fmt.Fprintf(out, "game over at command %d\n", cmdNum)
				return
			}
		}
		for y := 0; y < H-1; y++ {
			board[y] = board[y+1]
		}
		nr := make([]byte, W)
		for x := 0; x < W; x++ {
			if x != C {
				nr[x] = '#'
			}
		}
		board[H-1] = nr
	}
}

func show() {
	top := -1
	for y := 0; y < H && top < 0; y++ {
		for x := 0; x < W; x++ {
			if board[y][x] != 0 {
				top = y
				break
			}
		}
	}
	if top >= 0 {
		for y := top; y < H; y++ {
			sb := make([]byte, 0, W+2)
			sb = append(sb, '|')
			for x := 0; x < W; x++ {
				if board[y][x] == 0 {
					sb = append(sb, '.')
				} else {
					sb = append(sb, board[y][x])
				}
			}
			sb = append(sb, '|')
			fmt.Fprintln(out, string(sb))
		}
	}
	fmt.Fprintln(out, "+"+strings.Repeat("-", W)+"+")
}

func stats() {
	level := 1 + rowsRemoved/10
	fmt.Fprintf(out, "score %d rows %d level %d pieces %d\n", score, rowsRemoved, level, pieces)
	hs := make([]string, W)
	for x := 0; x < W; x++ {
		h := 0
		for y := 0; y < H; y++ {
			if board[y][x] != 0 {
				h = H - y
				break
			}
		}
		hs[x] = strconv.Itoa(h)
	}
	fmt.Fprintln(out, "heights "+strings.Join(hs, " "))
	holes := 0
	for x := 0; x < W; x++ {
		seen := false
		for y := 0; y < H; y++ {
			if board[y][x] != 0 {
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

	shapes = map[byte][][]byte{
		'I': mkShape("....", "IIII", "....", "...."),
		'O': mkShape("OO", "OO"),
		'T': mkShape(".T.", "TTT", "..."),
		'S': mkShape(".SS", "SS.", "..."),
		'Z': mkShape("ZZ.", ".ZZ", "..."),
		'J': mkShape("J..", "JJJ", "..."),
		'L': mkShape("..L", "LLL", "..."),
	}

	sc := bufio.NewScanner(os.Stdin)
	sc.Buffer(make([]byte, 1<<20), 1<<20)
	first := true
	for sc.Scan() {
		line := strings.TrimSpace(sc.Text())
		if line == "" {
			continue
		}
		if first {
			first = false
			f := strings.Fields(line)
			W, _ = strconv.Atoi(f[0])
			H, _ = strconv.Atoi(f[1])
			board = make([][]byte, H)
			for y := 0; y < H; y++ {
				board[y] = make([]byte, W)
			}
			continue
		}
		cmdNum++
		f := strings.Fields(line)
		switch f[0] {
		case "drop":
			letter := f[1][0]
			moves := ""
			if len(f) >= 3 {
				moves = f[2]
			}
			drop(letter, moves)
		case "garbage":
			K, _ := strconv.Atoi(f[1])
			C, _ := strconv.Atoi(f[2])
			garbage(K, C)
		case "show":
			show()
		case "stats":
			stats()
		}
	}
}
```