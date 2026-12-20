```zepto
# Falling blocks: simulation of the board, pieces, clears, garbage and queries.

struct Game {
    w: int
    h: int
    board: [[str]]
    score: int = 0
    rows: int = 0
    pieces: int = 0
    combo: int = 0
    over: bool = false
}

fn piece_shape(p: str) -> [str] {
    if p == "I" { return ["....", "IIII", "....", "...."] }
    if p == "O" { return ["OO", "OO"] }
    if p == "T" { return [".T.", "TTT", "..."] }
    if p == "S" { return [".SS", "SS.", "..."] }
    if p == "Z" { return ["ZZ.", ".ZZ", "..."] }
    if p == "J" { return ["J..", "JJJ", "..."] }
    return ["..L", "LLL", "..."]
}

fn rotate(g: [[str]], cw: bool) -> [[str]] {
    let n = len(g)
    let res: [[str]] = [["."] * n for _ in range(n)]
    for r in range(n) {
        for c in range(n) {
            if cw {
                res[r][c] = g[n - 1 - c][r]
            } else {
                res[r][c] = g[c][n - 1 - r]
            }
        }
    }
    return res
}

fn row_empty(row: [str]) -> bool {
    for c in row {
        if c != "." { return false }
    }
    return true
}

fn legal(g: Game, grid: [[str]], pr: int, pc: int) -> bool {
    let n = len(grid)
    for r in range(n) {
        for c in range(n) {
            if grid[r][c] != "." {
                let br = pr + r
                let bc = pc + c
                if br < 0 or br >= g.h or bc < 0 or bc >= g.w { return false }
                if g.board[br][bc] != "." { return false }
            }
        }
    }
    return true
}

fn place(g: Game, grid: [[str]], pr: int, pc: int) {
    let n = len(grid)
    for r in range(n) {
        for c in range(n) {
            if grid[r][c] != "." {
                g.board[pr + r][pc + c] = grid[r][c]
            }
        }
    }
    g.pieces += 1
    let keep: [[str]] = []
    let k = 0
    for row in g.board {
        if "." in row {
            keep.append(row)
        } else {
            k += 1
        }
    }
    if k == 0 {
        g.combo = 0
        return
    }
    let level = 1 + g.rows // 10
    g.rows += k
    g.combo += 1
    let base = 800
    if k == 1 {
        base = 100
    } elif k == 2 {
        base = 300
    } elif k == 3 {
        base = 500
    }
    let is_empty = true
    for row in keep {
        if not row_empty(row) { is_empty = false }
    }
    let e = 0
    if is_empty { e = 1000 }
    let pts = level * (base + 50 * (g.combo - 1) + e)
    g.score += pts
    let nb: [[str]] = [["."] * g.w for _ in range(k)]
    for row in keep {
        nb.append(row)
    }
    for i in range(g.h) {
        g.board[i] = nb[i]
    }
    print(f"clear {k} combo {g.combo} points {pts}")
}

fn drop(g: Game, p: str, moves: str) {
    if g.over { return }
    let shape: [[str]] = [list(row) for row in piece_shape(p)]
    let n = len(shape)
    let pr = 0
    let pc = (g.w - n) // 2
    if not legal(g, shape, pr, pc) {
        g.over = true
        return
    }
    for m in moves {
        if m == "<" {
            if legal(g, shape, pr, pc - 1) { pc -= 1 }
        } elif m == ">" {
            if legal(g, shape, pr, pc + 1) { pc += 1 }
        } elif m == "r" or m == "l" {
            let cand = rotate(shape, m == "r")
            let done = false
            for d in [(0, 0), (0, -1), (0, 1), (-1, 0), (0, -2), (0, 2)] {
                if not done and legal(g, cand, pr + d.0, pc + d.1) {
                    done = true
                    shape = cand
                    pr += d.0
                    pc += d.1
                }
            }
        } elif m == "v" {
            if legal(g, shape, pr + 1, pc) {
                pr += 1
                g.score += 1
            } else {
                place(g, shape, pr, pc)
                return
            }
        } elif m == "!" {
            while legal(g, shape, pr + 1, pc) {
                pr += 1
                g.score += 2
            }
            place(g, shape, pr, pc)
            return
        }
    }
    while legal(g, shape, pr + 1, pc) {
        pr += 1
    }
    place(g, shape, pr, pc)
}

fn garbage(g: Game, k: int, c: int) {
    if g.over { return }
    for _ in range(k) {
        if not row_empty(g.board[0]) {
            g.over = true
            return
        }
        for r in range(g.h - 1) {
            g.board[r] = g.board[r + 1]
        }
        let row = ["#"] * g.w
        row[c] = "."
        g.board[g.h - 1] = row
    }
}

fn show(g: Game) {
    let top = -1
    for r in range(g.h) {
        if top < 0 and not row_empty(g.board[r]) { top = r }
    }
    if top >= 0 {
        for r in range(top, g.h) {
            print("|" + "".join(g.board[r]) + "|")
        }
    }
    print("+" + "-" * g.w + "+")
}

fn stats(g: Game) {
    print(f"score {g.score} rows {g.rows} level {1 + g.rows // 10} pieces {g.pieces}")
    let hs: [int] = []
    for c in range(g.w) {
        let hh = 0
        for r in range(g.h) {
            if g.board[r][c] != "." and hh == 0 { hh = g.h - r }
        }
        hs.append(hh)
    }
    print("heights " + " ".join([str(x) for x in hs]))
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
    let first = lines[0].split()
    let W = int(first[0])
    let H = int(first[1])
    let board: [[str]] = [["."] * W for _ in range(H)]
    let g = Game(w=W, h=H, board=board)
    let cmd = 0
    for line in lines[1:] {
        let parts = line.split()
        if len(parts) == 0 { continue }
        cmd += 1
        let was = g.over
        let op = parts[0]
        if op == "drop" {
            let moves = if len(parts) > 2 { parts[2] } else { "" }
            drop(g, parts[1], moves)
        } elif op == "garbage" {
            garbage(g, int(parts[1]), int(parts[2]))
        } elif op == "show" {
            show(g)
        } elif op == "stats" {
            stats(g)
        }
        if g.over and not was {
            print(f"game over at command {cmd}")
        }
    }
}
```