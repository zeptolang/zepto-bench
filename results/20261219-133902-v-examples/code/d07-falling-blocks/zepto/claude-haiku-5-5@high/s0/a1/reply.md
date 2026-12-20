```zepto
# Falling blocks: a board game with pieces, garbage rows, scoring and queries.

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

let SHAPES: {str: [str]} = {"I": ["....", "IIII", "....", "...."], "O": ["OO", "OO"], "T": [".T.", "TTT", "..."], "S": [".SS", "SS.", "..."], "Z": ["ZZ.", ".ZZ", "..."], "J": ["J..", "JJJ", "..."], "L": ["..L", "LLL", "..."]}

fn row_filled(row: [str]) -> bool {
    for x in row {
        if x != "." { return true }
    }
    return false
}

fn full_row(row: [str]) -> bool {
    for x in row {
        if x == "." { return false }
    }
    return true
}

fn board_empty(g: Game) -> bool {
    for row in g.board {
        if row_filled(row) { return false }
    }
    return true
}

fn legal(g: Game, box: [str], r: int, c: int) -> bool {
    let n = len(box)
    for i in range(n) {
        for j in range(n) {
            if box[i][j] != "." {
                let br = r + i
                let bc = c + j
                if br < 0 or br >= g.h or bc < 0 or bc >= g.w { return false }
                if g.board[br][bc] != "." { return false }
            }
        }
    }
    return true
}

fn rotate(box: [str], cw: bool) -> [str] {
    let n = len(box)
    let out: [str] = []
    for r in range(n) {
        if cw {
            out.append("".join([box[n - 1 - c][r] for c in range(n)]))
        } else {
            out.append("".join([box[c][n - 1 - r] for c in range(n)]))
        }
    }
    return out
}

fn lock_piece(g: Game, p: str, box: [str], r: int, c: int) {
    let n = len(box)
    for i in range(n) {
        for j in range(n) {
            if box[i][j] != "." { g.board[r + i][c + j] = p }
        }
    }
    g.pieces += 1
    let kept: [[str]] = []
    let k = 0
    for row in g.board {
        if full_row(row) {
            k += 1
        } else {
            kept.append(row)
        }
    }
    let nb: [[str]] = []
    for _ in range(k) {
        nb.append(["." for _ in range(g.w)])
    }
    for row in kept {
        nb.append(row)
    }
    g.board = nb
    if k == 0 {
        g.combo = 0
    } else {
        g.combo += 1
        let level = 1 + g.rows // 10
        let bases = [0, 100, 300, 500, 800]
        let e = 0
        if board_empty(g) { e = 1000 }
        let pts = level * (bases[k] + 50 * (g.combo - 1) + e)
        g.score += pts
        g.rows += k
        print(f"clear {k} combo {g.combo} points {pts}")
    }
}

fn drop_piece(g: Game, p: str, moves: str, cmd: int) {
    let box = SHAPES[p]
    let n = len(box)
    let r = 0
    let c = (g.w - n) // 2
    if not legal(g, box, r, c) {
        g.over = true
        print(f"game over at command {cmd}")
        return
    }
    let locked = false
    for ch in moves {
        if ch == "<" {
            if legal(g, box, r, c - 1) { c -= 1 }
        } else if ch == ">" {
            if legal(g, box, r, c + 1) { c += 1 }
        } else if ch == "r" or ch == "l" {
            let nb = rotate(box, ch == "r")
            for dr, dc in [(0, 0), (0, -1), (0, 1), (-1, 0), (0, -2), (0, 2)] {
                if legal(g, nb, r + dr, c + dc) {
                    box = nb
                    r += dr
                    c += dc
                    break
                }
            }
        } else if ch == "v" {
            if legal(g, box, r + 1, c) {
                r += 1
                g.score += 1
            } else {
                lock_piece(g, p, box, r, c)
                locked = true
                break
            }
        } else if ch == "!" {
            while legal(g, box, r + 1, c) {
                r += 1
                g.score += 2
            }
            lock_piece(g, p, box, r, c)
            locked = true
            break
        }
    }
    if not locked {
        while legal(g, box, r + 1, c) {
            r += 1
        }
        lock_piece(g, p, box, r, c)
    }
}

fn do_garbage(g: Game, k: int, col: int, cmd: int) {
    for _ in range(k) {
        if g.over { return }
        if row_filled(g.board[0]) {
            g.over = true
            print(f"game over at command {cmd}")
            return
        }
        g.board.pop(0)
        let row = ["#" for _ in range(g.w)]
        row[col] = "."
        g.board.append(row)
    }
}

fn show_board(g: Game) {
    let top = -1
    for r in range(g.h) {
        if top < 0 and row_filled(g.board[r]) { top = r }
    }
    if top >= 0 {
        for r in range(top, g.h) {
            print("|" + "".join(g.board[r]) + "|")
        }
    }
    print("+" + "-" * g.w + "+")
}

fn show_stats(g: Game) {
    print(f"score {g.score} rows {g.rows} level {1 + g.rows // 10} pieces {g.pieces}")
    let hs: [str] = []
    for x in range(g.w) {
        let hh = 0
        for r in range(g.h) {
            if hh == 0 and g.board[r][x] != "." { hh = g.h - r }
        }
        hs.append(str(hh))
    }
    print("heights " + " ".join(hs))
    let holes = 0
    for x in range(g.w) {
        let seen = false
        for r in range(g.h) {
            if g.board[r][x] != "." {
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
    let dims = lines[0].split()
    let w = int(dims[0])
    let h = int(dims[1])
    let board: [[str]] = [["." for _ in range(w)] for _ in range(h)]
    let g = Game(w, h, board)
    let n = 0
    for i in range(1, len(lines)) {
        let toks = lines[i].split()
        if len(toks) > 0 {
            n += 1
            let op = toks[0]
            if op == "drop" {
                if not g.over {
                    let moves = ""
                    if len(toks) > 2 { moves = toks[2] }
                    drop_piece(g, toks[1], moves, n)
                }
            } else if op == "garbage" {
                if not g.over {
                    do_garbage(g, int(toks[1]), int(toks[2]), n)
                }
            } else if op == "show" {
                show_board(g)
            } else if op == "stats" {
                show_stats(g)
            }
        }
    }
}
```