```zepto
struct Game {
    w: int
    h: int
    board: [[str]]
    score: int = 0
    rows: int = 0
    pieces: int = 0
    combo: int = 0
    over: bool = false
    held: str = ""
}

fn empty_row(w: int) -> [str] {
    let r: [str] = []
    for i in range(w) {
        r.append(".")
    }
    return r
}

fn row_empty(row: [str]) -> bool {
    for x in row {
        if x != "." { return false }
    }
    return true
}

fn row_full(row: [str]) -> bool {
    for x in row {
        if x == "." { return false }
    }
    return true
}

fn board_empty(g: Game) -> bool {
    for row in g.board {
        if not row_empty(row) { return false }
    }
    return true
}

fn piece_rows(ch: str) -> [str] {
    if ch == "B" { return ["B"] }
    if ch == "I" { return ["....", "IIII", "....", "...."] }
    if ch == "O" { return ["OO", "OO"] }
    if ch == "T" { return [".T.", "TTT", "..."] }
    if ch == "S" { return [".SS", "SS.", "..."] }
    if ch == "Z" { return ["ZZ.", ".ZZ", "..."] }
    if ch == "J" { return ["J..", "JJJ", "..."] }
    return ["..L", "LLL", "..."]
}

fn make_box(rows: [str]) -> [[str]] {
    let out: [[str]] = []
    for line in rows {
        out.append(list(line))
    }
    return out
}

fn rot_cw(b: [[str]]) -> [[str]] {
    let n = len(b)
    let out: [[str]] = []
    for r in range(n) {
        let row: [str] = []
        for c in range(n) {
            row.append(b[n - 1 - c][r])
        }
        out.append(row)
    }
    return out
}

fn rot_ccw(b: [[str]]) -> [[str]] {
    let n = len(b)
    let out: [[str]] = []
    for r in range(n) {
        let row: [str] = []
        for c in range(n) {
            row.append(b[c][n - 1 - r])
        }
        out.append(row)
    }
    return out
}

fn legal(g: Game, box: [[str]], row: int, col: int) -> bool {
    let n = len(box)
    for r in range(n) {
        for c in range(n) {
            if box[r][c] != "." {
                let br = row + r
                let bc = col + c
                if br < 0 or br >= g.h or bc < 0 or bc >= g.w { return false }
                if g.board[br][bc] != "." { return false }
            }
        }
    }
    return true
}

fn bomb(g: Game, row: int, col: int, moved: int) {
    let n = 0
    for r in range(row - 1, row + 2) {
        for c in range(col - 1, col + 2) {
            if r >= 0 and r < g.h and c >= 0 and c < g.w {
                if g.board[r][c] != "." {
                    g.board[r][c] = "."
                    n += 1
                }
            }
        }
    }
    g.pieces += 1
    g.score += moved
    g.combo = 0
    let lvl = 1 + g.rows // 10
    let pts = 10 * n * lvl
    g.score += pts
    print(f"blast {n}")
}

fn lock_piece(g: Game, box: [[str]], row: int, col: int, ch: str, moved: int) {
    if ch == "B" {
        bomb(g, row, col, moved)
        return
    }
    let n = len(box)
    for r in range(n) {
        for c in range(n) {
            if box[r][c] != "." { g.board[row + r][col + c] = ch }
        }
    }
    g.pieces += 1
    g.score += moved
    let kept: [[str]] = []
    for line in g.board {
        if not row_full(line) { kept.append(line) }
    }
    let k = g.h - len(kept)
    if k == 0 {
        g.combo = 0
        return
    }
    let nb: [[str]] = []
    for i in range(k) {
        nb.append(empty_row(g.w))
    }
    for line in kept {
        nb.append(line)
    }
    g.board = nb
    let before = g.rows
    g.rows += k
    g.combo += 1
    let level = 1 + before // 10
    let bases = [0, 100, 300, 500, 800]
    let e = 0
    if board_empty(g) { e = 1000 }
    let pts = level * (bases[k] + 50 * (g.combo - 1) + e)
    g.score += pts
    print(f"clear {k} combo {g.combo} points {pts}")
}

fn do_drop(g: Game, ch: str, moves: str) -> bool {
    let cur = ch
    let box = make_box(piece_rows(cur))
    let n = len(box)
    let row = 0
    let col = (g.w - n) // 2
    if not legal(g, box, row, col) { return false }
    let moved = 0
    let hold_used = false
    for m in moves {
        if m == "<" {
            if legal(g, box, row, col - 1) { col -= 1 }
        } elif m == ">" {
            if legal(g, box, row, col + 1) { col += 1 }
        } elif m == "r" or m == "l" {
            let nb = rot_ccw(box)
            if m == "r" { nb = rot_cw(box) }
            let dr = [0, 0, 0, -1, 0, 0]
            let dc = [0, -1, 1, 0, -2, 2]
            for i in range(6) {
                if legal(g, nb, row + dr[i], col + dc[i]) {
                    box = nb
                    row += dr[i]
                    col += dc[i]
                    break
                }
            }
        } elif m == "v" {
            if legal(g, box, row + 1, col) {
                row += 1
                moved += 1
            } else {
                lock_piece(g, box, row, col, cur, moved)
                return true
            }
        } elif m == "!" {
            while legal(g, box, row + 1, col) {
                row += 1
                moved += 2
            }
            lock_piece(g, box, row, col, cur, moved)
            return true
        } elif m == "h" {
            if not hold_used {
                hold_used = true
                g.score += moved
                moved = 0
                let old = g.held
                g.held = cur
                if old == "" { return true }
                cur = old
                box = make_box(piece_rows(cur))
                row = 0
                col = (g.w - len(box)) // 2
                if not legal(g, box, row, col) { return false }
            }
        }
    }
    while legal(g, box, row + 1, col) {
        row += 1
    }
    lock_piece(g, box, row, col, cur, moved)
    return true
}

fn do_garbage(g: Game, k: int, c: int) -> bool {
    for i in range(k) {
        if not row_empty(g.board[0]) { return false }
        g.board.pop(0)
        let gr: [str] = []
        for j in range(g.w) {
            gr.append("#")
        }
        gr[c] = "."
        g.board.append(gr)
    }
    return true
}

fn show_board(g: Game) {
    let top = g.h
    for r in range(g.h) {
        if not row_empty(g.board[r]) {
            top = r
            break
        }
    }
    for r in range(top, g.h) {
        print("|" + "".join(g.board[r]) + "|")
    }
    print("+" + "-" * g.w + "+")
}

fn show_stats(g: Game) {
    let lvl = 1 + g.rows // 10
    print(f"score {g.score} rows {g.rows} level {lvl} pieces {g.pieces}")
    let hs: [str] = []
    for c in range(g.w) {
        let hg = 0
        for r in range(g.h) {
            if g.board[r][c] != "." {
                hg = g.h - r
                break
            }
        }
        hs.append(str(hg))
    }
    print("heights " + " ".join(hs))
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
    let hl = "-"
    if g.held != "" { hl = g.held }
    print("held " + hl)
}

fn main() {
    let lines = read_lines()
    let wh = lines[0].strip().split(" ")
    let w = int(wh[0])
    let h = int(wh[1])
    let b: [[str]] = []
    for i in range(h) {
        b.append(empty_row(w))
    }
    let g = Game(w=w, h=h, board=b)
    let cmd = 0
    for i in range(1, len(lines)) {
        let line = lines[i].strip()
        if line == "" { continue }
        cmd += 1
        let parts = line.split(" ")
        let op = parts[0]
        if op == "drop" {
            if not g.over {
                let moves = ""
                if len(parts) >= 3 { moves = parts[2] }
                if not do_drop(g, parts[1], moves) {
                    g.over = true
                    print(f"game over at command {cmd}")
                }
            }
        } elif op == "garbage" {
            if not g.over {
                if not do_garbage(g, int(parts[1]), int(parts[2])) {
                    g.over = true
                    print(f"game over at command {cmd}")
                }
            }
        } elif op == "show" {
            show_board(g)
        } elif op == "stats" {
            show_stats(g)
        }
    }
}
```