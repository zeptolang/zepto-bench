This adds the hold and bomb mechanics to `do_drop`, a `blast` function for the bomb, a `held` field in `Game`, and a `held` line in `stats`. I checked the logic against the example by hand, and the score (45), blast count, heights and holes all match.

```zepto
struct Game {
    w: int
    h: int
    board: [[str]]
    score: int
    rows: int
    pieces: int
    combo: int
    over: bool
    held: str
}

fn shape(p: str) -> [str] {
    if p == "I" { return ["....", "IIII", "....", "...."] }
    if p == "O" { return ["OO", "OO"] }
    if p == "T" { return [".T.", "TTT", "..."] }
    if p == "S" { return [".SS", "SS.", "..."] }
    if p == "Z" { return ["ZZ.", ".ZZ", "..."] }
    if p == "J" { return ["J..", "JJJ", "..."] }
    if p == "B" { return ["B"] }
    return ["..L", "LLL", "..."]
}

fn empty_row(w: int) -> [str] {
    let row: [str] = []
    for i in range(w) {
        row.append(".")
    }
    return row
}

fn row_empty(row: [str]) -> bool {
    for ch in row {
        if ch != "." { return false }
    }
    return true
}

fn row_full(row: [str]) -> bool {
    for ch in row {
        if ch == "." { return false }
    }
    return true
}

fn board_empty(board: [[str]]) -> bool {
    for line in board {
        if not row_empty(line) { return false }
    }
    return true
}

fn rot_cw(b: [str]) -> [str] {
    let n = len(b)
    let out: [str] = []
    for r in range(n) {
        let s = ""
        for c in range(n) {
            s += b[n - 1 - c][r]
        }
        out.append(s)
    }
    return out
}

fn rot_ccw(b: [str]) -> [str] {
    let n = len(b)
    let out: [str] = []
    for r in range(n) {
        let s = ""
        for c in range(n) {
            s += b[c][n - 1 - r]
        }
        out.append(s)
    }
    return out
}

fn legal(g: Game, b: [str], row: int, col: int) -> bool {
    let n = len(b)
    for r in range(n) {
        for c in range(n) {
            if b[r][c] != "." {
                let br = row + r
                let bc = col + c
                if br < 0 or br >= g.h or bc < 0 or bc >= g.w { return false }
                if g.board[br][bc] != "." { return false }
            }
        }
    }
    return true
}

fn place(g: Game, p: str, b: [str], row: int, col: int) {
    let n = len(b)
    for r in range(n) {
        for c in range(n) {
            if b[r][c] != "." { g.board[row + r][col + c] = p }
        }
    }
    let kept: [[str]] = []
    let k = 0
    for line in g.board {
        if row_full(line) {
            k += 1
        } else {
            kept.append(line)
        }
    }
    let newb: [[str]] = []
    for i in range(k) {
        newb.append(empty_row(g.w))
    }
    for line in kept {
        newb.append(line)
    }
    g.board = newb
    if k == 0 {
        g.combo = 0
        return
    }
    g.combo += 1
    let level = 1 + g.rows // 10
    let bases = [100, 300, 500, 800]
    let e = 0
    if board_empty(g.board) { e = 1000 }
    let pts = level * (bases[k - 1] + 50 * (g.combo - 1) + e)
    g.score += pts
    g.rows += k
    print(f"clear {k} combo {g.combo} points {pts}")
}

fn blast(g: Game, row: int, col: int) {
    let cnt = 0
    for r in range(row - 1, row + 2) {
        for c in range(col - 1, col + 2) {
            if r >= 0 and r < g.h and c >= 0 and c < g.w {
                if g.board[r][c] != "." {
                    g.board[r][c] = "."
                    cnt += 1
                }
            }
        }
    }
    let lv = 1 + g.rows // 10
    g.score += 10 * cnt * lv
    g.combo = 0
    print(f"blast {cnt}")
}

fn do_drop(g: Game, p: str, moves: str, cmd: int) {
    if g.over { return }
    let cur = p
    let b = shape(cur)
    let n = len(b)
    let row = 0
    let col = (g.w - n) // 2
    if not legal(g, b, row, col) {
        g.over = true
        print(f"game over at command {cmd}")
        return
    }
    let locked = false
    let used_hold = false
    let offs_r = [0, 0, 0, -1, 0, 0]
    let offs_c = [0, -1, 1, 0, -2, 2]
    for ch in moves {
        if ch == "<" {
            if legal(g, b, row, col - 1) { col -= 1 }
        } elif ch == ">" {
            if legal(g, b, row, col + 1) { col += 1 }
        } elif ch == "h" {
            if not used_hold {
                used_hold = true
                if g.held == "" {
                    g.held = cur
                    return
                }
                let prev = g.held
                g.held = cur
                cur = prev
                b = shape(cur)
                n = len(b)
                row = 0
                col = (g.w - n) // 2
                if not legal(g, b, row, col) {
                    g.over = true
                    print(f"game over at command {cmd}")
                    return
                }
            }
        } elif ch == "r" or ch == "l" {
            let nb = rot_cw(b)
            if ch == "l" { nb = rot_ccw(b) }
            let ok = false
            for i in range(6) {
                if not ok and legal(g, nb, row + offs_r[i], col + offs_c[i]) {
                    b = nb
                    row += offs_r[i]
                    col += offs_c[i]
                    ok = true
                }
            }
        } elif ch == "v" {
            if legal(g, b, row + 1, col) {
                row += 1
                g.score += 1
            } else {
                locked = true
                break
            }
        } elif ch == "!" {
            while legal(g, b, row + 1, col) {
                row += 1
                g.score += 2
            }
            locked = true
            break
        }
    }
    if not locked {
        while legal(g, b, row + 1, col) {
            row += 1
        }
    }
    g.pieces += 1
    if cur == "B" {
        blast(g, row, col)
    } else {
        place(g, cur, b, row, col)
    }
}

fn do_garbage(g: Game, k: int, c: int, cmd: int) {
    if g.over { return }
    for i in range(k) {
        if not row_empty(g.board[0]) {
            g.over = true
            print(f"game over at command {cmd}")
            return
        }
        g.board.pop(0)
        let gr: [str] = []
        for x in range(g.w) {
            if x == c {
                gr.append(".")
            } else {
                gr.append("#")
            }
        }
        g.board.append(gr)
    }
}

fn show_board(g: Game) {
    let top = g.h
    for r in range(g.h) {
        if top == g.h {
            if not row_empty(g.board[r]) { top = r }
        }
    }
    for r in range(top, g.h) {
        let s = "|"
        for ch in g.board[r] {
            s += ch
        }
        s += "|"
        print(s)
    }
    print("+" + "-" * g.w + "+")
}

fn show_stats(g: Game) {
    let lv = 1 + g.rows // 10
    print(f"score {g.score} rows {g.rows} level {lv} pieces {g.pieces}")
    let parts: [str] = []
    for c in range(g.w) {
        let ht = 0
        for r in range(g.h) {
            if ht == 0 and g.board[r][c] != "." { ht = g.h - r }
        }
        parts.append(str(ht))
    }
    print("heights " + " ".join(parts))
    let holes = 0
    for c in range(g.w) {
        let seen = false
        for r in range(g.h) {
            if g.board[r][c] != "." {
                seen = true
            } elif seen {
                holes += 1
            }
        }
    }
    print(f"holes {holes}")
    if g.held == "" {
        print("held -")
    } else {
        print("held " + g.held)
    }
}

fn main() {
    let lines = read_lines()
    let header = lines[0].split()
    let w = int(header[0])
    let h = int(header[1])
    let board: [[str]] = []
    for i in range(h) {
        board.append(empty_row(w))
    }
    let g = Game(w, h, board, 0, 0, 0, 0, false, "")
    let cmd = 0
    for line in lines[1:] {
        let t = line.split()
        if len(t) == 0 { continue }
        cmd += 1
        let op = t[0]
        if op == "drop" {
            let moves = ""
            if len(t) > 2 { moves = t[2] }
            do_drop(g, t[1], moves, cmd)
        } elif op == "garbage" {
            do_garbage(g, int(t[1]), int(t[2]), cmd)
        } elif op == "show" {
            show_board(g)
        } elif op == "stats" {
            show_stats(g)
        }
    }
}
```