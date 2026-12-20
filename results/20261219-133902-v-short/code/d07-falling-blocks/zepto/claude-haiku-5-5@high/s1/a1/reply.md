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
}

fn base_box(p: str) -> [str] {
    if p == "I" {
        return ["....", "IIII", "....", "...."]
    }
    if p == "O" {
        return ["OO", "OO"]
    }
    if p == "T" {
        return [".T.", "TTT", "..."]
    }
    if p == "S" {
        return [".SS", "SS.", "..."]
    }
    if p == "Z" {
        return ["ZZ.", ".ZZ", "..."]
    }
    if p == "J" {
        return ["J..", "JJJ", "..."]
    }
    return ["..L", "LLL", "..."]
}

fn blank_row(w: int) -> [str] {
    let r: [str] = []
    for c in range(w) {
        r.append(".")
    }
    return r
}

fn rot_cw(box: [str]) -> [str] {
    let n = len(box)
    let res: [str] = []
    for r in range(n) {
        let line = ""
        for c in range(n) {
            line += box[n - 1 - c][r]
        }
        res.append(line)
    }
    return res
}

fn rot_ccw(box: [str]) -> [str] {
    let n = len(box)
    let res: [str] = []
    for r in range(n) {
        let line = ""
        for c in range(n) {
            line += box[c][n - 1 - r]
        }
        res.append(line)
    }
    return res
}

fn legal(g: Game, box: [str], pr: int, pc: int) -> bool {
    let n = len(box)
    for r in range(n) {
        for c in range(n) {
            if box[r][c] != "." {
                let br = pr + r
                let bc = pc + c
                if br < 0 or br >= g.h or bc < 0 or bc >= g.w {
                    return false
                }
                if g.board[br][bc] != "." {
                    return false
                }
            }
        }
    }
    return true
}

fn place(g: Game, p: str, box: [str], pr: int, pc: int) {
    let n = len(box)
    for r in range(n) {
        for c in range(n) {
            if box[r][c] != "." {
                g.board[pr + r][pc + c] = p
            }
        }
    }
    g.pieces += 1
    let k = 0
    let kept: [[str]] = []
    for r in range(g.h) {
        let full = true
        for c in range(g.w) {
            if g.board[r][c] == "." {
                full = false
            }
        }
        if full {
            k += 1
        } else {
            kept.append(g.board[r])
        }
    }
    let level = 1 + g.rows // 10
    g.rows += k
    let nb: [[str]] = []
    for i in range(k) {
        nb.append(blank_row(g.w))
    }
    for rw in kept {
        nb.append(rw)
    }
    g.board = nb
    if k == 0 {
        g.combo = 0
        return
    }
    g.combo += 1
    let b = 100
    if k == 2 {
        b = 300
    }
    if k == 3 {
        b = 500
    }
    if k == 4 {
        b = 800
    }
    let empty = true
    for r in range(g.h) {
        for c in range(g.w) {
            if g.board[r][c] != "." {
                empty = false
            }
        }
    }
    let e = 0
    if empty {
        e = 1000
    }
    let pts = level * (b + 50 * (g.combo - 1) + e)
    g.score += pts
    print(f"clear {k} combo {g.combo} points {pts}")
}

fn do_drop(g: Game, p: str, moves: str, cmd_no: int) {
    if g.over {
        return
    }
    let box = base_box(p)
    let n = len(box)
    let row = 0
    let col = (g.w - n) // 2
    if not legal(g, box, row, col) {
        g.over = true
        print(f"game over at command {cmd_no}")
        return
    }
    let locked = false
    for ch in moves {
        if ch == "<" {
            if legal(g, box, row, col - 1) {
                col -= 1
            }
        } elif ch == ">" {
            if legal(g, box, row, col + 1) {
                col += 1
            }
        } elif ch == "r" or ch == "l" {
            let nb = rot_cw(box) if ch == "r" else rot_ccw(box)
            let offr = [0, 0, 0, -1, 0, 0]
            let offc = [0, -1, 1, 0, -2, 2]
            for i in range(6) {
                if legal(g, nb, row + offr[i], col + offc[i]) {
                    box = nb
                    row += offr[i]
                    col += offc[i]
                    break
                }
            }
        } elif ch == "v" {
            if legal(g, box, row + 1, col) {
                row += 1
                g.score += 1
            } else {
                place(g, p, box, row, col)
                locked = true
                break
            }
        } elif ch == "!" {
            while legal(g, box, row + 1, col) {
                row += 1
                g.score += 2
            }
            place(g, p, box, row, col)
            locked = true
            break
        }
    }
    if not locked {
        while legal(g, box, row + 1, col) {
            row += 1
        }
        place(g, p, box, row, col)
    }
}

fn do_garbage(g: Game, k: int, c: int, cmd_no: int) {
    if g.over {
        return
    }
    for i in range(k) {
        let top_filled = false
        for cc in range(g.w) {
            if g.board[0][cc] != "." {
                top_filled = true
            }
        }
        if top_filled {
            g.over = true
            print(f"game over at command {cmd_no}")
            return
        }
        for r in range(g.h - 1) {
            g.board[r] = g.board[r + 1]
        }
        let nr: [str] = []
        for cc in range(g.w) {
            if cc == c {
                nr.append(".")
            } else {
                nr.append("#")
            }
        }
        g.board[g.h - 1] = nr
    }
}

fn row_filled(g: Game, r: int) -> bool {
    for c in range(g.w) {
        if g.board[r][c] != "." {
            return true
        }
    }
    return false
}

fn do_show(g: Game) {
    let top = g.h
    for r in range(g.h) {
        if top == g.h and row_filled(g, r) {
            top = r
        }
    }
    for r in range(top, g.h) {
        let line = "|"
        for c in range(g.w) {
            line += g.board[r][c]
        }
        line += "|"
        print(line)
    }
    print("+" + "-" * g.w + "+")
}

fn do_stats(g: Game) {
    print(f"score {g.score} rows {g.rows} level {1 + g.rows // 10} pieces {g.pieces}")
    let hs = ""
    for c in range(g.w) {
        let hgt = 0
        for r in range(g.h) {
            if hgt == 0 and g.board[r][c] != "." {
                hgt = g.h - r
            }
        }
        if c > 0 {
            hs += " "
        }
        hs += str(hgt)
    }
    print("heights " + hs)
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
    let first = lines[0].strip().split(" ")
    let w = int(first[0])
    let h = int(first[1])
    let board: [[str]] = []
    for r in range(h) {
        board.append(blank_row(w))
    }
    let g = Game(w, h, board, 0, 0, 0, 0, false)
    let cmd_no = 0
    for i in range(1, len(lines)) {
        let line = lines[i].strip()
        if line == "" {
            continue
        }
        cmd_no += 1
        let parts = line.split(" ")
        let op = parts[0]
        if op == "drop" {
            let moves = ""
            if len(parts) > 2 {
                moves = parts[2]
            }
            do_drop(g, parts[1], moves, cmd_no)
        } elif op == "garbage" {
            do_garbage(g, int(parts[1]), int(parts[2]), cmd_no)
        } elif op == "show" {
            do_show(g)
        } elif op == "stats" {
            do_stats(g)
        }
    }
}
```