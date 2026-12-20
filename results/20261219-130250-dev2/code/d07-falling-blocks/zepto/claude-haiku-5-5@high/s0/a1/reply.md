```zepto
struct Game {
    w: int
    h: int
    board: [[str]]
    score: int
    removed: int
    combo: int
    pieces: int
    dead: bool
}

fn shape(p: str) -> [str] {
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

fn cells_of(s: [str]) -> [(int, int)] {
    let out: [(int, int)] = []
    let n = len(s)
    for r in range(n) {
        for c in range(n) {
            if s[r][c] != "." {
                out.append((r, c))
            }
        }
    }
    return out
}

fn rot_cw(cells: [(int, int)], n: int) -> [(int, int)] {
    let out: [(int, int)] = []
    for cell in cells {
        out.append((cell.1, n - 1 - cell.0))
    }
    return out
}

fn rot_ccw(cells: [(int, int)], n: int) -> [(int, int)] {
    let out: [(int, int)] = []
    for cell in cells {
        out.append((n - 1 - cell.1, cell.0))
    }
    return out
}

fn legal(g: Game, cells: [(int, int)], row: int, col: int) -> bool {
    for cell in cells {
        let r = row + cell.0
        let c = col + cell.1
        if r < 0 or r >= g.h or c < 0 or c >= g.w {
            return false
        }
        if g.board[r][c] != "." {
            return false
        }
    }
    return true
}

fn row_full(rw: [str]) -> bool {
    for x in rw {
        if x == "." {
            return false
        }
    }
    return true
}

fn row_filled(rw: [str]) -> bool {
    for x in rw {
        if x != "." {
            return true
        }
    }
    return false
}

fn lock_piece(g: Game, cells: [(int, int)], row: int, col: int, letter: str) {
    for cell in cells {
        g.board[row + cell.0][col + cell.1] = letter
    }
    g.pieces += 1
    let k = 0
    let keep: [[str]] = []
    for r in range(g.h) {
        if row_full(g.board[r]) {
            k += 1
        } else {
            keep.append(g.board[r])
        }
    }
    if k == 0 {
        g.combo = 0
        return
    }
    g.combo += 1
    let level = 1 + g.removed // 10
    let bonus = 0
    if k == 1 {
        bonus = 100
    } elif k == 2 {
        bonus = 300
    } elif k == 3 {
        bonus = 500
    } else {
        bonus = 800
    }
    let empty_now = true
    for rw in keep {
        if row_filled(rw) {
            empty_now = false
        }
    }
    let newb: [[str]] = []
    for i in range(k) {
        newb.append(["."] * g.w)
    }
    for rw in keep {
        newb.append(rw)
    }
    g.board = newb
    g.removed += k
    let e = 0
    if empty_now {
        e = 1000
    }
    let pts = level * (bonus + 50 * (g.combo - 1) + e)
    g.score += pts
    print(f"clear {k} combo {g.combo} points {pts}")
}

fn do_drop(g: Game, letter: str, moves: str, n: int) {
    if g.dead {
        return
    }
    let s = shape(letter)
    let sz = len(s)
    let cur = cells_of(s)
    let row = 0
    let col = (g.w - sz) // 2
    if not legal(g, cur, row, col) {
        g.dead = true
        print(f"game over at command {n}")
        return
    }
    let locked = false
    for ch in moves {
        if ch == "<" {
            if legal(g, cur, row, col - 1) {
                col = col - 1
            }
        } elif ch == ">" {
            if legal(g, cur, row, col + 1) {
                col = col + 1
            }
        } elif ch == "r" or ch == "l" {
            let nc: [(int, int)] = []
            if ch == "r" {
                nc = rot_cw(cur, sz)
            } else {
                nc = rot_ccw(cur, sz)
            }
            let ok = false
            for off in [(0, 0), (0, -1), (0, 1), (-1, 0), (0, -2), (0, 2)] {
                if not ok and legal(g, nc, row + off.0, col + off.1) {
                    cur = nc
                    row += off.0
                    col += off.1
                    ok = true
                }
            }
        } elif ch == "v" {
            if legal(g, cur, row + 1, col) {
                row += 1
                g.score += 1
            } else {
                lock_piece(g, cur, row, col, letter)
                locked = true
                break
            }
        } elif ch == "!" {
            while legal(g, cur, row + 1, col) {
                row += 1
                g.score += 2
            }
            lock_piece(g, cur, row, col, letter)
            locked = true
            break
        }
    }
    if not locked {
        while legal(g, cur, row + 1, col) {
            row += 1
        }
        lock_piece(g, cur, row, col, letter)
    }
}

fn do_garbage(g: Game, k: int, c: int, n: int) {
    if g.dead {
        return
    }
    for i in range(k) {
        if row_filled(g.board[0]) {
            g.dead = true
            print(f"game over at command {n}")
            return
        }
        for r in range(g.h - 1) {
            g.board[r] = g.board[r + 1]
        }
        let rw: [str] = []
        for j in range(g.w) {
            if j == c {
                rw.append(".")
            } else {
                rw.append("#")
            }
        }
        g.board[g.h - 1] = rw
    }
}

fn show_board(g: Game) {
    let top = g.h
    for r in range(g.h) {
        if top == g.h and row_filled(g.board[r]) {
            top = r
        }
    }
    for r in range(top, g.h) {
        print("|" + "".join(g.board[r]) + "|")
    }
    print("+" + "-" * g.w + "+")
}

fn stats(g: Game) {
    let level = 1 + g.removed // 10
    print(f"score {g.score} rows {g.removed} level {level} pieces {g.pieces}")
    let hs: [str] = []
    for c in range(g.w) {
        let ht = 0
        for r in range(g.h) {
            if ht == 0 and g.board[r][c] != "." {
                ht = g.h - r
            }
        }
        hs.append(str(ht))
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
    let hd = lines[0].split()
    let w = int(hd[0])
    let h = int(hd[1])
    let board: [[str]] = [["."] * w for _ in range(h)]
    let g = Game(w, h, board, 0, 0, 0, 0, false)
    let n = 0
    for i in range(1, len(lines)) {
        let parts = lines[i].split()
        if len(parts) == 0 {
            continue
        }
        n += 1
        let cmd = parts[0]
        if cmd == "drop" {
            let moves = ""
            if len(parts) > 2 {
                moves = parts[2]
            }
            do_drop(g, parts[1], moves, n)
        } elif cmd == "garbage" {
            do_garbage(g, int(parts[1]), int(parts[2]), n)
        } elif cmd == "show" {
            show_board(g)
        } elif cmd == "stats" {
            stats(g)
        }
    }
}
```