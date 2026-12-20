The crash comes from `place`. It fetches `g.board[row + i]` for every row of the 3x3 or 4x4 box, including rows that contain only empty box cells. Those empty cells may lie below the board, as the rules allow. I moved the row lookup inside the check for filled cells, so only real cells are written.

```zepto
struct Game {
    w: int
    h: int
    board: [[str]]
    score: int
    rows: int
    pieces: int
    combo: int
    done: bool
}

fn empty_row(w: int) -> [str] {
    let row: [str] = []
    for j in range(w) {
        row.append(".")
    }
    return row
}

fn row_str(line: [str]) -> str {
    let s = ""
    for c in line {
        s += c
    }
    return s
}

fn base_shape(p: str) -> [str] {
    if p == "I" { return ["....", "IIII", "....", "...."] }
    if p == "O" { return ["OO", "OO"] }
    if p == "T" { return [".T.", "TTT", "..."] }
    if p == "S" { return [".SS", "SS.", "..."] }
    if p == "Z" { return ["ZZ.", ".ZZ", "..."] }
    if p == "J" { return ["J..", "JJJ", "..."] }
    return ["..L", "LLL", "..."]
}

fn rotate(cells: [str], cw: bool) -> [str] {
    let n = len(cells)
    let out: [str] = []
    for i in range(n) {
        let line = ""
        for j in range(n) {
            if cw {
                line = line + cells[n - 1 - j][i]
            } else {
                line = line + cells[j][n - 1 - i]
            }
        }
        out.append(line)
    }
    return out
}

fn legal(g: Game, cells: [str], row: int, col: int) -> bool {
    let n = len(cells)
    for i in range(n) {
        for j in range(n) {
            if cells[i][j] != "." {
                let r = row + i
                let c = col + j
                if r < 0 or r >= g.h or c < 0 or c >= g.w {
                    return false
                }
                if g.board[r][c] != "." {
                    return false
                }
            }
        }
    }
    return true
}

fn has_filled(line: [str]) -> bool {
    for c in line {
        if c != "." {
            return true
        }
    }
    return false
}

fn place(g: Game, cells: [str], row: int, col: int, letter: str) {
    let n = len(cells)
    for i in range(n) {
        for j in range(n) {
            if cells[i][j] != "." {
                let line = g.board[row + i]
                line[col + j] = letter
            }
        }
    }
    g.pieces += 1
    let kept: [[str]] = []
    let k = 0
    for line in g.board {
        if "." in line {
            kept.append(line)
        } else {
            k += 1
        }
    }
    let nb: [[str]] = []
    for t in range(k) {
        nb.append(empty_row(g.w))
    }
    for line in kept {
        nb.append(line)
    }
    g.board = nb
    if k == 0 {
        g.combo = 0
        return
    }
    g.combo += 1
    let level = 1 + g.rows // 10
    let bonuses = [0, 100, 300, 500, 800]
    let bonus = bonuses[k]
    let filled = false
    for line in g.board {
        if has_filled(line) {
            filled = true
        }
    }
    let e = 0
    if not filled {
        e = 1000
    }
    let pts = level * (bonus + 50 * (g.combo - 1) + e)
    g.score += pts
    g.rows += k
    print(f"clear {k} combo {g.combo} points {pts}")
}

fn do_drop(g: Game, letter: str, moves: str, cmd: int) {
    let cells = base_shape(letter)
    let n = len(cells)
    let row = 0
    let col = (g.w - n) // 2
    if not legal(g, cells, row, col) {
        g.done = true
        print(f"game over at command {cmd}")
        return
    }
    let locked = false
    let k = 0
    while k < len(moves) and not locked {
        let ch = moves[k]
        k += 1
        if ch == "<" {
            if legal(g, cells, row, col - 1) {
                col -= 1
            }
        } else if ch == ">" {
            if legal(g, cells, row, col + 1) {
                col += 1
            }
        } else if ch == "r" or ch == "l" {
            let nc = rotate(cells, ch == "r")
            let dr = [0, 0, 0, -1, 0, 0]
            let dc = [0, -1, 1, 0, -2, 2]
            let t = 0
            let found = false
            while t < 6 and not found {
                if legal(g, nc, row + dr[t], col + dc[t]) {
                    cells = nc
                    row += dr[t]
                    col += dc[t]
                    found = true
                }
                t += 1
            }
        } else if ch == "v" {
            if legal(g, cells, row + 1, col) {
                row += 1
                g.score += 1
            } else {
                locked = true
            }
        } else if ch == "!" {
            while legal(g, cells, row + 1, col) {
                row += 1
                g.score += 2
            }
            locked = true
        }
    }
    if not locked {
        while legal(g, cells, row + 1, col) {
            row += 1
        }
    }
    place(g, cells, row, col, letter)
}

fn garbage(g: Game, amount: int, c: int, cmd: int) {
    for t in range(amount) {
        if has_filled(g.board[0]) {
            g.done = true
            print(f"game over at command {cmd}")
            return
        }
        for r in range(g.h - 1) {
            g.board[r] = g.board[r + 1]
        }
        let row: [str] = []
        for j in range(g.w) {
            if j == c {
                row.append(".")
            } else {
                row.append("#")
            }
        }
        g.board[g.h - 1] = row
    }
}

fn show(g: Game) {
    let top = -1
    for r in range(g.h) {
        if top < 0 and has_filled(g.board[r]) {
            top = r
        }
    }
    if top >= 0 {
        for r in range(top, g.h) {
            print("|" + row_str(g.board[r]) + "|")
        }
    }
    print("+" + "-" * g.w + "+")
}

fn stats(g: Game) {
    let level = 1 + g.rows // 10
    print(f"score {g.score} rows {g.rows} level {level} pieces {g.pieces}")
    let line = "heights"
    for c in range(g.w) {
        let hgt = 0
        for r in range(g.h) {
            if g.board[r][c] != "." {
                hgt = g.h - r
                break
            }
        }
        line += " " + str(hgt)
    }
    print(line)
    let holes = 0
    for c in range(g.w) {
        let seen = false
        for r in range(g.h) {
            if g.board[r][c] != "." {
                seen = true
            } else if seen {
                holes += 1
            }
        }
    }
    print(f"holes {holes}")
}

fn main() {
    let lines = read_lines()
    let wh = lines[0].split()
    let w = int(wh[0])
    let h = int(wh[1])
    let board: [[str]] = []
    for r in range(h) {
        board.append(empty_row(w))
    }
    let g = Game(w=w, h=h, board=board, score=0, rows=0, pieces=0, combo=0, done=false)
    let cmd = 0
    for raw in lines[1:] {
        let line = raw.strip()
        if line == "" {
            continue
        }
        cmd += 1
        let parts = line.split()
        let op = parts[0]
        if op == "drop" {
            if not g.done {
                let moves = ""
                if len(parts) > 2 {
                    moves = parts[2]
                }
                do_drop(g, parts[1], moves, cmd)
            }
        } else if op == "garbage" {
            if not g.done {
                garbage(g, int(parts[1]), int(parts[2]), cmd)
            }
        } else if op == "show" {
            show(g)
        } else if op == "stats" {
            stats(g)
        }
    }
}
```