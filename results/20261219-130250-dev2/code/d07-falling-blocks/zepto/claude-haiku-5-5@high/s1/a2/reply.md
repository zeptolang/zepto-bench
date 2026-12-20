The garbage row was built inverted: I filled it with `.` and put a `#` in column C. The spec says the bottom row is all `#` except for an empty cell in column C. The fix is to start from a row of `#` and set column C to `.`.

```zepto
struct State {
    W: int
    H: int
    grid: [[str]]
    score: int
    rows: int
    combo: int
    pieces: int
    over: bool
}

fn piece_cells(p: str) -> [(int, int)] {
    if p == "I" { return [(1, 0), (1, 1), (1, 2), (1, 3)] }
    if p == "O" { return [(0, 0), (0, 1), (1, 0), (1, 1)] }
    if p == "T" { return [(0, 1), (1, 0), (1, 1), (1, 2)] }
    if p == "S" { return [(0, 1), (0, 2), (1, 0), (1, 1)] }
    if p == "Z" { return [(0, 0), (0, 1), (1, 1), (1, 2)] }
    if p == "J" { return [(0, 0), (1, 0), (1, 1), (1, 2)] }
    return [(0, 2), (1, 0), (1, 1), (1, 2)]
}

fn piece_size(p: str) -> int {
    if p == "I" { return 4 }
    if p == "O" { return 2 }
    return 3
}

fn rot_cw(cells: [(int, int)], n: int) -> [(int, int)] {
    let out: [(int, int)] = []
    for r, c in cells {
        out.append((c, n - 1 - r))
    }
    return out
}

fn rot_ccw(cells: [(int, int)], n: int) -> [(int, int)] {
    let out: [(int, int)] = []
    for r, c in cells {
        out.append((n - 1 - c, r))
    }
    return out
}

fn legal(s: State, cells: [(int, int)], pr: int, pc: int) -> bool {
    for r, c in cells {
        let rr = pr + r
        let cc = pc + c
        if rr < 0 or rr >= s.H or cc < 0 or cc >= s.W {
            return false
        }
        if s.grid[rr][cc] != "." {
            return false
        }
    }
    return true
}

fn row_has_filled(row: [str]) -> bool {
    for ch in row {
        if ch != "." {
            return true
        }
    }
    return false
}

fn row_full(row: [str]) -> bool {
    for ch in row {
        if ch == "." {
            return false
        }
    }
    return true
}

fn board_empty(s: State) -> bool {
    for row in s.grid {
        if row_has_filled(row) {
            return false
        }
    }
    return true
}

fn place_piece(s: State, p: str, cells: [(int, int)], pr: int, pc: int) {
    for r, c in cells {
        s.grid[pr + r][pc + c] = p
    }
    let keep: [[str]] = []
    let k = 0
    for row in s.grid {
        if row_full(row) {
            k += 1
        } else {
            keep.append(row)
        }
    }
    let fresh: [[str]] = []
    for i in range(k) {
        let blank: [str] = ["."] * s.W
        fresh.append(blank)
    }
    s.grid = fresh + keep
    if k == 0 {
        s.combo = 0
    } else {
        s.combo = s.combo + 1
        let level = 1 + s.rows // 10
        let bonus = if k == 1 { 100 } elif k == 2 { 300 } elif k == 3 { 500 } else { 800 }
        let e = if board_empty(s) { 1000 } else { 0 }
        let sc = level * (bonus + 50 * (s.combo - 1) + e)
        s.score = s.score + sc
        print(f"clear {k} combo {s.combo} points {sc}")
    }
    s.rows = s.rows + k
    s.pieces = s.pieces + 1
}

fn do_drop(s: State, p: str, moves: str) {
    let n = piece_size(p)
    let cells = piece_cells(p)
    let pr = 0
    let pc = (s.W - n) // 2
    if not legal(s, cells, pr, pc) {
        s.over = true
        return
    }
    let locked = false
    for ch in moves {
        if ch == "<" {
            if legal(s, cells, pr, pc - 1) {
                pc -= 1
            }
        } elif ch == ">" {
            if legal(s, cells, pr, pc + 1) {
                pc += 1
            }
        } elif ch == "r" or ch == "l" {
            let nc = if ch == "r" { rot_cw(cells, n) } else { rot_ccw(cells, n) }
            let done = false
            for dr, dc in [(0, 0), (0, -1), (0, 1), (-1, 0), (0, -2), (0, 2)] {
                if not done and legal(s, nc, pr + dr, pc + dc) {
                    cells = nc
                    pr = pr + dr
                    pc = pc + dc
                    done = true
                }
            }
        } elif ch == "v" {
            if legal(s, cells, pr + 1, pc) {
                pr += 1
                s.score = s.score + 1
            } else {
                place_piece(s, p, cells, pr, pc)
                locked = true
                break
            }
        } elif ch == "!" {
            while legal(s, cells, pr + 1, pc) {
                pr += 1
                s.score = s.score + 2
            }
            place_piece(s, p, cells, pr, pc)
            locked = true
            break
        }
    }
    if not locked {
        while legal(s, cells, pr + 1, pc) {
            pr += 1
        }
        place_piece(s, p, cells, pr, pc)
    }
}

fn do_garbage(s: State, k: int, c: int) {
    for i in range(k) {
        if row_has_filled(s.grid[0]) {
            s.over = true
            return
        }
        let row: [str] = ["#"] * s.W
        row[c] = "."
        let ng: [[str]] = s.grid[1:]
        ng.append(row)
        s.grid = ng
    }
}

fn show(s: State) {
    let top = -1
    for r in range(s.H) {
        if top < 0 and row_has_filled(s.grid[r]) {
            top = r
        }
    }
    if top >= 0 {
        for r in range(top, s.H) {
            print("|" + "".join(s.grid[r]) + "|")
        }
    }
    print("+" + "-" * s.W + "+")
}

fn stats(s: State) {
    let level = 1 + s.rows // 10
    print(f"score {s.score} rows {s.rows} level {level} pieces {s.pieces}")
    let hs: [str] = []
    for c in range(s.W) {
        let top = -1
        for r in range(s.H) {
            if top < 0 and s.grid[r][c] != "." {
                top = r
            }
        }
        let hgt = if top < 0 { 0 } else { s.H - top }
        hs.append(str(hgt))
    }
    print("heights " + " ".join(hs))
    let holes = 0
    for c in range(s.W) {
        let seen = false
        for r in range(s.H) {
            if s.grid[r][c] != "." {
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
    let dims = lines[0].split()
    let w = int(dims[0])
    let h = int(dims[1])
    let grid: [[str]] = [["."] * w for _ in range(h)]
    let s = State(W=w, H=h, grid=grid, score=0, rows=0, combo=0, pieces=0, over=false)
    let cmd = 0
    for i in range(1, len(lines)) {
        let toks = lines[i].split()
        if len(toks) == 0 {
            continue
        }
        cmd += 1
        let was = s.over
        let kind = toks[0]
        if kind == "drop" {
            if not s.over {
                let moves = if len(toks) > 2 { toks[2] } else { "" }
                do_drop(s, toks[1], moves)
            }
        } elif kind == "garbage" {
            if not s.over {
                do_garbage(s, int(toks[1]), int(toks[2]))
            }
        } elif kind == "show" {
            show(s)
        } elif kind == "stats" {
            stats(s)
        }
        if s.over and not was {
            print(f"game over at command {cmd}")
        }
    }
}
```