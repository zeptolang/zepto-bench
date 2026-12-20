```zepto
# Falling blocks: a board simulator driven by drop / garbage / show / stats commands.

struct Game {
    W: int,
    H: int,
    board: [[str]],
    score: int = 0,
    removed: int = 0,
    combo: int = 0,
    pieces: int = 0,
    over: bool = false
}

fn tokens(line: str) -> [str] {
    let out: [str] = []
    for t in line.strip().split(" ") {
        if t != "" {
            out.append(t)
        }
    }
    return out
}

fn shape_of(p: str) -> [[str]] {
    let rows: [str] = []
    if p == "I" {
        rows = ["....", "IIII", "....", "...."]
    } elif p == "O" {
        rows = ["OO", "OO"]
    } elif p == "T" {
        rows = [".T.", "TTT", "..."]
    } elif p == "S" {
        rows = [".SS", "SS.", "..."]
    } elif p == "Z" {
        rows = ["ZZ.", ".ZZ", "..."]
    } elif p == "J" {
        rows = ["J..", "JJJ", "..."]
    } else {
        rows = ["..L", "LLL", "..."]
    }
    let out: [[str]] = []
    for r in rows {
        let row: [str] = []
        for ch in r {
            row.append(ch)
        }
        out.append(row)
    }
    return out
}

fn rotate(s: [[str]], cw: bool) -> [[str]] {
    let n = len(s)
    let out: [[str]] = []
    for r in range(n) {
        let row: [str] = []
        for c in range(n) {
            if cw {
                row.append(s[n - 1 - c][r])
            } else {
                row.append(s[c][n - 1 - r])
            }
        }
        out.append(row)
    }
    return out
}

fn legal(g: Game, shape: [[str]], pr: int, pc: int) -> bool {
    let n = len(shape)
    for i in range(n) {
        for j in range(n) {
            if shape[i][j] != "." {
                let r = pr + i
                let c = pc + j
                if r < 0 or r >= g.H or c < 0 or c >= g.W {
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

fn lock_piece(g: Game, shape: [[str]], pr: int, pc: int) {
    let n = len(shape)
    for i in range(n) {
        for j in range(n) {
            if shape[i][j] != "." {
                g.board[pr + i][pc + j] = shape[i][j]
            }
        }
    }
    g.pieces += 1
    let k = 0
    let kept: [[str]] = []
    for r in range(g.H) {
        let full = true
        for c in range(g.W) {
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
    if k == 0 {
        g.combo = 0
        return
    }
    let level = 1 + (g.removed // 10)
    g.combo += 1
    let clean = true
    for row in kept {
        for cell in row {
            if cell != "." {
                clean = false
            }
        }
    }
    let nb: [[str]] = []
    for t in range(k) {
        let row: [str] = []
        for x in range(g.W) {
            row.append(".")
        }
        nb.append(row)
    }
    for row in kept {
        nb.append(row)
    }
    g.board = nb
    let bonus = 100
    if k == 2 {
        bonus = 300
    } elif k == 3 {
        bonus = 500
    } elif k == 4 {
        bonus = 800
    }
    let e = 0
    if clean {
        e = 1000
    }
    let pts = level * (bonus + 50 * (g.combo - 1) + e)
    g.score += pts
    g.removed += k
    print(f"clear {k} combo {g.combo} points {pts}")
}

fn drop_piece(g: Game, p: str, moves: str, num: int) {
    if g.over {
        return
    }
    let shape = shape_of(p)
    let n = len(shape)
    let pr = 0
    let pc = (g.W - n) // 2
    if not legal(g, shape, pr, pc) {
        g.over = true
        print(f"game over at command {num}")
        return
    }
    let locked = false
    for ch in moves {
        if locked {
            break
        }
        if ch == "<" {
            if legal(g, shape, pr, pc - 1) {
                pc = pc - 1
            }
        } elif ch == ">" {
            if legal(g, shape, pr, pc + 1) {
                pc = pc + 1
            }
        } elif ch == "r" or ch == "l" {
            let ns = rotate(shape, ch == "r")
            let drs = [0, 0, 0, -1, 0, 0]
            let dcs = [0, -1, 1, 0, -2, 2]
            let done = false
            for k in range(6) {
                if not done and legal(g, ns, pr + drs[k], pc + dcs[k]) {
                    done = true
                    shape = ns
                    pr = pr + drs[k]
                    pc = pc + dcs[k]
                }
            }
        } elif ch == "v" {
            if legal(g, shape, pr + 1, pc) {
                pr += 1
                g.score += 1
            } else {
                lock_piece(g, shape, pr, pc)
                locked = true
            }
        } elif ch == "!" {
            while legal(g, shape, pr + 1, pc) {
                pr += 1
                g.score += 2
            }
            lock_piece(g, shape, pr, pc)
            locked = true
        }
    }
    if not locked {
        while legal(g, shape, pr + 1, pc) {
            pr += 1
        }
        lock_piece(g, shape, pr, pc)
    }
}

fn add_garbage(g: Game, k: int, c: int, num: int) {
    if g.over {
        return
    }
    for _ in range(k) {
        let filled = false
        for x in range(g.W) {
            if g.board[0][x] != "." {
                filled = true
            }
        }
        if filled {
            g.over = true
            print(f"game over at command {num}")
            return
        }
        g.board.pop(0)
        let row: [str] = []
        for x in range(g.W) {
            if x == c {
                row.append(".")
            } else {
                row.append("#")
            }
        }
        g.board.append(row)
    }
}

fn has_filled(g: Game, r: int) -> bool {
    for x in range(g.W) {
        if g.board[r][x] != "." {
            return true
        }
    }
    return false
}

fn show(g: Game) {
    let top = -1
    for r in range(g.H) {
        if top < 0 and has_filled(g, r) {
            top = r
        }
    }
    if top >= 0 {
        for r in range(top, g.H) {
            let line = "|"
            for x in range(g.W) {
                line = line + g.board[r][x]
            }
            line = line + "|"
            print(line)
        }
    }
    let bar = "+"
    for x in range(g.W) {
        bar = bar + "-"
    }
    bar = bar + "+"
    print(bar)
}

fn stats(g: Game) {
    let level = 1 + (g.removed // 10)
    print(f"score {g.score} rows {g.removed} level {level} pieces {g.pieces}")
    let hs = ""
    let holes = 0
    for x in range(g.W) {
        let hgt = 0
        for r in range(g.H) {
            if g.board[r][x] != "." {
                hgt = g.H - r
                break
            }
        }
        if x > 0 {
            hs = hs + " "
        }
        hs = hs + str(hgt)
        let seen = false
        for r in range(g.H) {
            if g.board[r][x] != "." {
                seen = true
            } elif seen {
                holes += 1
            }
        }
    }
    print(f"heights {hs}")
    print(f"holes {holes}")
}

fn main() {
    let lines = read_lines()
    let hd = tokens(lines[0])
    let w = int(hd[0])
    let h = int(hd[1])
    let board: [[str]] = []
    for r in range(h) {
        let row: [str] = []
        for c in range(w) {
            row.append(".")
        }
        board.append(row)
    }
    let g = Game(w, h, board)
    let num = 0
    for i in range(1, len(lines)) {
        let tk = tokens(lines[i])
        if len(tk) == 0 {
            continue
        }
        num += 1
        let cmd = tk[0]
        if cmd == "drop" {
            let moves = ""
            if len(tk) > 2 {
                moves = tk[2]
            }
            drop_piece(g, tk[1], moves, num)
        } elif cmd == "garbage" {
            add_garbage(g, int(tk[1]), int(tk[2]), num)
        } elif cmd == "show" {
            show(g)
        } elif cmd == "stats" {
            stats(g)
        }
    }
}
```