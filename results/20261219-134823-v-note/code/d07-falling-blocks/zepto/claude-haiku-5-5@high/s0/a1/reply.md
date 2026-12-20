```zepto
struct Game {
    w: int
    h: int
    board: [[str]]
    score: int
    removed: int
    combo: int
    pieces: int
    over: bool
}

fn shape_of(p: str) -> [str] {
    if p == "I" { return ["....", "IIII", "....", "...."] }
    if p == "O" { return ["OO", "OO"] }
    if p == "T" { return [".T.", "TTT", "..."] }
    if p == "S" { return [".SS", "SS.", "..."] }
    if p == "Z" { return ["ZZ.", ".ZZ", "..."] }
    if p == "J" { return ["J..", "JJJ", "..."] }
    return ["..L", "LLL", "..."]
}

fn rot_cw(b: [str]) -> [str] {
    let n = len(b)
    let out: [str] = []
    for r in range(n) {
        let row = ""
        for c in range(n) {
            row += b[n - 1 - c][r]
        }
        out.append(row)
    }
    return out
}

fn rot_ccw(b: [str]) -> [str] {
    let n = len(b)
    let out: [str] = []
    for r in range(n) {
        let row = ""
        for c in range(n) {
            row += b[c][n - 1 - r]
        }
        out.append(row)
    }
    return out
}

fn legal(g: Game, b: [str], r: int, c: int) -> bool {
    let n = len(b)
    for i in range(n) {
        for j in range(n) {
            if b[i][j] != "." {
                let rr = r + i
                let cc = c + j
                if rr < 0 or rr >= g.h or cc < 0 or cc >= g.w {
                    return false
                }
                if g.board[rr][cc] != "." {
                    return false
                }
            }
        }
    }
    return true
}

fn lock_piece(g: Game, b: [str], letter: str, r: int, c: int) {
    let n = len(b)
    for i in range(n) {
        for j in range(n) {
            if b[i][j] != "." {
                g.board[r + i][c + j] = letter
            }
        }
    }
    let keep: [[str]] = []
    let k = 0
    for row in g.board {
        if "." in row {
            keep.append(row)
        } else {
            k += 1
        }
    }
    let newb: [[str]] = []
    for _ in range(k) {
        newb.append(["."] * g.w)
    }
    for row in keep {
        newb.append(row)
    }
    g.board = newb
    g.pieces += 1
    if k == 0 {
        g.combo = 0
        return
    }
    g.combo += 1
    let base = 800
    if k == 1 {
        base = 100
    } elif k == 2 {
        base = 300
    } elif k == 3 {
        base = 500
    }
    let level = 1 + g.removed // 10
    g.removed += k
    let empty = true
    for row in g.board {
        for cell in row {
            if cell != "." {
                empty = false
            }
        }
    }
    let e = 0
    if empty {
        e = 1000
    }
    let pts = level * (base + 50 * (g.combo - 1) + e)
    g.score += pts
    print(f"clear {k} combo {g.combo} points {pts}")
}

fn do_drop(g: Game, p: str, moves: str) -> bool {
    let b = shape_of(p)
    let n = len(b)
    let r = 0
    let c = (g.w - n) // 2
    if not legal(g, b, r, c) {
        return true
    }
    let locked = false
    for ch in moves {
        if locked {
            break
        }
        if ch == "<" {
            if legal(g, b, r, c - 1) {
                c -= 1
            }
        } elif ch == ">" {
            if legal(g, b, r, c + 1) {
                c += 1
            }
        } elif ch == "r" or ch == "l" {
            let nb = rot_ccw(b)
            if ch == "r" {
                nb = rot_cw(b)
            }
            let offs = [(0, 0), (0, -1), (0, 1), (-1, 0), (0, -2), (0, 2)]
            for dr, dc in offs {
                if legal(g, nb, r + dr, c + dc) {
                    b = nb
                    r += dr
                    c += dc
                    break
                }
            }
        } elif ch == "v" {
            if legal(g, b, r + 1, c) {
                r += 1
                g.score += 1
            } else {
                lock_piece(g, b, p, r, c)
                locked = true
            }
        } elif ch == "!" {
            while legal(g, b, r + 1, c) {
                r += 1
                g.score += 2
            }
            lock_piece(g, b, p, r, c)
            locked = true
        }
    }
    if not locked {
        while legal(g, b, r + 1, c) {
            r += 1
        }
        lock_piece(g, b, p, r, c)
    }
    return false
}

fn do_garbage(g: Game, k: int, col: int) -> bool {
    for _ in range(k) {
        for cell in g.board[0] {
            if cell != "." {
                return true
            }
        }
        g.board.pop(0)
        let row = ["#"] * g.w
        row[col] = "."
        g.board.append(row)
    }
    return false
}

fn row_filled(row: [str]) -> bool {
    for cell in row {
        if cell != "." {
            return true
        }
    }
    return false
}

fn show_board(g: Game) {
    let top = g.h
    for r in range(g.h) {
        if row_filled(g.board[r]) {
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
    let level = 1 + g.removed // 10
    print(f"score {g.score} rows {g.removed} level {level} pieces {g.pieces}")
    let hs: [str] = []
    for c in range(g.w) {
        let hgt = 0
        for r in range(g.h) {
            if g.board[r][c] != "." {
                hgt = g.h - r
                break
            }
        }
        hs.append(str(hgt))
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
}

fn main() {
    let lines = read_lines()
    let dims = lines[0].strip().split(" ")
    let w = int(dims[0])
    let h = int(dims[1])
    let board: [[str]] = []
    for _ in range(h) {
        board.append(["."] * w)
    }
    let g = Game(w=w, h=h, board=board, score=0, removed=0, combo=0, pieces=0, over=false)
    let n = 0
    for line in lines[1:] {
        let s = line.strip()
        if s == "" {
            continue
        }
        n += 1
        let t = s.split(" ")
        let cmd = t[0]
        if cmd == "drop" {
            if not g.over {
                let moves = ""
                if len(t) > 2 {
                    moves = t[2]
                }
                if do_drop(g, t[1], moves) {
                    g.over = true
                    print(f"game over at command {n}")
                }
            }
        } elif cmd == "garbage" {
            if not g.over {
                if do_garbage(g, int(t[1]), int(t[2])) {
                    g.over = true
                    print(f"game over at command {n}")
                }
            }
        } elif cmd == "show" {
            show_board(g)
        } elif cmd == "stats" {
            show_stats(g)
        }
    }
}
```