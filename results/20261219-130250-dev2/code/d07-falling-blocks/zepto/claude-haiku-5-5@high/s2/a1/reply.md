```zepto
struct Game {
    w: int
    h: int
    board: [[str]]
    score: int = 0
    rows: int = 0
    combo: int = 0
    pieces: int = 0
    over: bool = false
}

fn piece_box(p: str) -> [str] {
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

fn rot_cw(box: [str]) -> [str] {
    let n = len(box)
    let out: [str] = []
    for r in range(n) {
        let row = ""
        for c in range(n) {
            row = row + box[n - 1 - c][r]
        }
        out.append(row)
    }
    return out
}

fn rot_ccw(box: [str]) -> [str] {
    let n = len(box)
    let out: [str] = []
    for r in range(n) {
        let row = ""
        for c in range(n) {
            row = row + box[c][n - 1 - r]
        }
        out.append(row)
    }
    return out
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

fn row_filled(row: [str]) -> bool {
    for cell in row {
        if cell != "." {
            return true
        }
    }
    return false
}

fn is_full(row: [str]) -> bool {
    for cell in row {
        if cell == "." {
            return false
        }
    }
    return true
}

fn board_empty(g: Game) -> bool {
    for row in g.board {
        if row_filled(row) {
            return false
        }
    }
    return true
}

fn lock(g: Game, box: [str], pr: int, pc: int, p: str) {
    let n = len(box)
    for r in range(n) {
        for c in range(n) {
            if box[r][c] != "." {
                g.board[pr + r][pc + c] = p
            }
        }
    }
    let newb: [[str]] = []
    let k = 0
    for row in g.board {
        if is_full(row) {
            k += 1
        } else {
            newb.append(row)
        }
    }
    for i in range(k) {
        let fresh: [str] = []
        for j in range(g.w) {
            fresh.append(".")
        }
        newb.insert(0, fresh)
    }
    g.board = newb
    g.pieces += 1
    if k == 0 {
        g.combo = 0
    } else {
        g.combo += 1
        let level = 1 + g.rows // 10
        let bases = [100, 300, 500, 800]
        let base = bases[k - 1]
        let e = 0
        if board_empty(g) {
            e = 1000
        }
        let pts = level * (base + 50 * (g.combo - 1) + e)
        g.score += pts
        g.rows += k
        print(f"clear {k} combo {g.combo} points {pts}")
    }
}

fn drop(g: Game, p: str, moves: str) -> bool {
    let box = piece_box(p)
    let pr = 0
    let pc = (g.w - len(box)) // 2
    if not legal(g, box, pr, pc) {
        return false
    }
    let locked = false
    let i = 0
    while not locked and i < len(moves) {
        let ch = moves[i]
        i += 1
        if ch == "<" {
            if legal(g, box, pr, pc - 1) {
                pc = pc - 1
            }
        } elif ch == ">" {
            if legal(g, box, pr, pc + 1) {
                pc = pc + 1
            }
        } elif ch == "r" or ch == "l" {
            let nb = box
            if ch == "r" {
                nb = rot_cw(box)
            } else {
                nb = rot_ccw(box)
            }
            let offs = [(0, 0), (0, -1), (0, 1), (-1, 0), (0, -2), (0, 2)]
            for d in offs {
                if legal(g, nb, pr + d[0], pc + d[1]) {
                    box = nb
                    pr = pr + d[0]
                    pc = pc + d[1]
                    break
                }
            }
        } elif ch == "v" {
            if legal(g, box, pr + 1, pc) {
                pr += 1
                g.score += 1
            } else {
                lock(g, box, pr, pc, p)
                locked = true
            }
        } elif ch == "!" {
            while legal(g, box, pr + 1, pc) {
                pr += 1
                g.score += 2
            }
            lock(g, box, pr, pc, p)
            locked = true
        }
    }
    if not locked {
        while legal(g, box, pr + 1, pc) {
            pr += 1
        }
        lock(g, box, pr, pc, p)
    }
    return true
}

fn garbage(g: Game, k: int, c: int) -> bool {
    for i in range(k) {
        if row_filled(g.board[0]) {
            return false
        }
        for r in range(g.h - 1) {
            g.board[r] = g.board[r + 1]
        }
        let row: [str] = []
        for col in range(g.w) {
            if col == c {
                row.append(".")
            } else {
                row.append("#")
            }
        }
        g.board[g.h - 1] = row
    }
    return true
}

fn show(g: Game) {
    let top = -1
    for r in range(g.h) {
        if top < 0 and row_filled(g.board[r]) {
            top = r
        }
    }
    if top >= 0 {
        for r in range(top, g.h) {
            print("|" + "".join(g.board[r]) + "|")
        }
    }
    print("+" + "-" * g.w + "+")
}

fn stats(g: Game) {
    let hs: [str] = []
    for c in range(g.w) {
        let hgt = 0
        for r in range(g.h) {
            if hgt == 0 and g.board[r][c] != "." {
                hgt = g.h - r
            }
        }
        hs.append(str(hgt))
    }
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
    let level = 1 + g.rows // 10
    print(f"score {g.score} rows {g.rows} level {level} pieces {g.pieces}")
    print("heights " + " ".join(hs))
    print(f"holes {holes}")
}

fn main() {
    let lines = read_lines()
    let first = lines[0].split()
    let w = int(first[0])
    let h = int(first[1])
    let board: [[str]] = []
    for i in range(h) {
        board.append(["."] * w)
    }
    let g = Game(w=w, h=h, board=board)
    let num = 0
    for i in range(1, len(lines)) {
        let parts = lines[i].split()
        if len(parts) == 0 {
            continue
        }
        num += 1
        let cmd = parts[0]
        if cmd == "drop" {
            if not g.over {
                let moves = ""
                if len(parts) > 2 {
                    moves = parts[2]
                }
                if not drop(g, parts[1], moves) {
                    g.over = true
                    print(f"game over at command {num}")
                }
            }
        } elif cmd == "garbage" {
            if not g.over {
                let kk = int(parts[1])
                let cc = int(parts[2])
                if not garbage(g, kk, cc) {
                    g.over = true
                    print(f"game over at command {num}")
                }
            }
        } elif cmd == "show" {
            show(g)
        } elif cmd == "stats" {
            stats(g)
        }
    }
}
```