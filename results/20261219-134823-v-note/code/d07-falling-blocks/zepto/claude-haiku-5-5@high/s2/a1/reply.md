```zepto
# Falling blocks: board simulation with drops, garbage, show and stats.

struct Game { w: int, h: int, grid: [[str]], score: int, rows: int, combo: int, pieces: int, over: bool }

fn shape(p: int) -> [(int, int)] {
    if p == 0 { return [(1, 0), (1, 1), (1, 2), (1, 3)] }
    if p == 1 { return [(0, 0), (0, 1), (1, 0), (1, 1)] }
    if p == 2 { return [(0, 1), (1, 0), (1, 1), (1, 2)] }
    if p == 3 { return [(0, 1), (0, 2), (1, 0), (1, 1)] }
    if p == 4 { return [(0, 0), (0, 1), (1, 1), (1, 2)] }
    if p == 5 { return [(0, 0), (1, 0), (1, 1), (1, 2)] }
    return [(0, 2), (1, 0), (1, 1), (1, 2)]
}

fn size_of(p: int) -> int {
    if p == 0 { return 4 }
    if p == 1 { return 2 }
    return 3
}

fn rotate(cells: [(int, int)], n: int, cw: bool) -> [(int, int)] {
    let out: [(int, int)] = []
    for r, c in cells {
        if cw {
            out.append((c, n - 1 - r))
        } else {
            out.append((n - 1 - c, r))
        }
    }
    return out
}

fn legal(g: Game, cells: [(int, int)], row: int, col: int) -> bool {
    for r, c in cells {
        let br = row + r
        let bc = col + c
        if br < 0 or br >= g.h or bc < 0 or bc >= g.w { return false }
        if g.grid[br][bc] != "." { return false }
    }
    return true
}

fn row_has_filled(line: [str]) -> bool {
    for x in line {
        if x != "." { return true }
    }
    return false
}

fn game_over(g: Game, num: int) {
    g.over = true
    print(f"game over at command {num}")
}

fn place_piece(g: Game, cells: [(int, int)], row: int, col: int, letter: str) {
    for r, c in cells {
        g.grid[row + r][col + c] = letter
    }
    g.pieces = g.pieces + 1
    let keep: [[str]] = []
    let k = 0
    for line in g.grid {
        if "." in line {
            keep.append(line)
        } else {
            k += 1
        }
    }
    if k == 0 {
        g.combo = 0
    } else {
        g.combo = g.combo + 1
        let level = 1 + g.rows // 10
        let bonus = 800
        if k == 1 {
            bonus = 100
        } else if k == 2 {
            bonus = 300
        } else if k == 3 {
            bonus = 500
        }
        let any_filled = false
        for line in keep {
            for x in line {
                if x != "." { any_filled = true }
            }
        }
        let e = 0
        if not any_filled { e = 1000 }
        let pts = level * (bonus + 50 * (g.combo - 1) + e)
        g.score = g.score + pts
        print(f"clear {k} combo {g.combo} points {pts}")
    }
    let newgrid: [[str]] = []
    for i in range(k) {
        newgrid.append(["."] * g.w)
    }
    for line in keep {
        newgrid.append(line)
    }
    g.grid = newgrid
    g.rows = g.rows + k
}

fn drop_piece(g: Game, letter: str, moves: str, num: int) {
    if g.over { return }
    let p = "IOTSZJL".find(letter)
    let offs = [(0, 0), (0, -1), (0, 1), (-1, 0), (0, -2), (0, 2)]
    let cells = shape(p)
    let n = size_of(p)
    let row = 0
    let col = (g.w - n) // 2
    if not legal(g, cells, row, col) {
        game_over(g, num)
        return
    }
    let locked = false
    for ch in moves {
        if ch == "<" {
            if legal(g, cells, row, col - 1) { col = col - 1 }
        } else if ch == ">" {
            if legal(g, cells, row, col + 1) { col = col + 1 }
        } else if ch == "r" or ch == "l" {
            let nc = rotate(cells, n, ch == "r")
            for dr, dc in offs {
                if legal(g, nc, row + dr, col + dc) {
                    cells = nc
                    row = row + dr
                    col = col + dc
                    break
                }
            }
        } else if ch == "v" {
            if legal(g, cells, row + 1, col) {
                row = row + 1
                g.score = g.score + 1
            } else {
                place_piece(g, cells, row, col, letter)
                locked = true
            }
        } else if ch == "!" {
            while legal(g, cells, row + 1, col) {
                row = row + 1
                g.score = g.score + 2
            }
            place_piece(g, cells, row, col, letter)
            locked = true
        }
        if locked { break }
    }
    if not locked {
        while legal(g, cells, row + 1, col) {
            row = row + 1
        }
        place_piece(g, cells, row, col, letter)
    }
}

fn garbage_rows(g: Game, k: int, c: int, num: int) {
    if g.over { return }
    for i in range(k) {
        if row_has_filled(g.grid[0]) {
            game_over(g, num)
            return
        }
        g.grid.pop(0)
        let line: [str] = []
        for j in range(g.w) {
            line.append("#")
        }
        line[c] = "."
        g.grid.append(line)
    }
}

fn show_board(g: Game) {
    let top = g.h
    for r in range(g.h) {
        if top == g.h and row_has_filled(g.grid[r]) {
            top = r
        }
    }
    for r in range(top, g.h) {
        print("|" + "".join(g.grid[r]) + "|")
    }
    print("+" + "-" * g.w + "+")
}

fn show_stats(g: Game) {
    let lvl = 1 + g.rows // 10
    print(f"score {g.score} rows {g.rows} level {lvl} pieces {g.pieces}")
    let hs: [int] = []
    for c in range(g.w) {
        let hgt = 0
        for r in range(g.h) {
            if g.grid[r][c] != "." {
                hgt = g.h - r
                break
            }
        }
        hs.append(hgt)
    }
    print("heights " + " ".join([str(x) for x in hs]))
    let holes = 0
    for c in range(g.w) {
        let seen = false
        for r in range(g.h) {
            if g.grid[r][c] != "." {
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
    let grid: [[str]] = []
    for i in range(h) {
        grid.append(["."] * w)
    }
    let g = Game(w, h, grid, 0, 0, 0, 0, false)
    let num = 0
    for idx in range(1, len(lines)) {
        let parts = lines[idx].split()
        if len(parts) == 0 { continue }
        num += 1
        let cmd = parts[0]
        if cmd == "drop" {
            let moves = ""
            if len(parts) > 2 { moves = parts[2] }
            drop_piece(g, parts[1], moves, num)
        } else if cmd == "garbage" {
            garbage_rows(g, int(parts[1]), int(parts[2]), num)
        } else if cmd == "show" {
            show_board(g)
        } else if cmd == "stats" {
            show_stats(g)
        }
    }
}
```