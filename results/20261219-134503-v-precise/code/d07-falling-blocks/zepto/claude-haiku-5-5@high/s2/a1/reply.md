```zepto
let W = 0
let H = 0
let grid: [[str]] = []
let score = 0
let removed = 0
let combo = 0
let pieces = 0
let cmd_no = 0
let over = false

fn piece_box(p: str) -> [str] {
    if p == "I" { return ["....", "IIII", "....", "...."] }
    if p == "O" { return ["OO", "OO"] }
    if p == "T" { return [".T.", "TTT", "..."] }
    if p == "S" { return [".SS", "SS.", "..."] }
    if p == "Z" { return ["ZZ.", ".ZZ", "..."] }
    if p == "J" { return ["J..", "JJJ", "..."] }
    return ["..L", "LLL", "..."]
}

fn rotate(bx: [str], cw: bool) -> [str] {
    let n = len(bx)
    let res: [str] = []
    for i in range(n) {
        let row = ""
        for j in range(n) {
            if cw {
                row += bx[n - 1 - j][i]
            } else {
                row += bx[j][n - 1 - i]
            }
        }
        res.append(row)
    }
    return res
}

fn has_empty(row: [str]) -> bool {
    for ch in row {
        if ch == "." { return true }
    }
    return false
}

fn has_filled(row: [str]) -> bool {
    for ch in row {
        if ch != "." { return true }
    }
    return false
}

fn board_empty() -> bool {
    for row in grid {
        if has_filled(row) { return false }
    }
    return true
}

fn legal(bx: [str], r: int, c: int) -> bool {
    let n = len(bx)
    for i in range(n) {
        for j in range(n) {
            if bx[i][j] != "." {
                let y = r + i
                let x = c + j
                if y < 0 or y >= H or x < 0 or x >= W { return false }
                if grid[y][x] != "." { return false }
            }
        }
    }
    return true
}

fn do_lock(bx: [str], r: int, c: int, p: str) {
    let n = len(bx)
    for i in range(n) {
        for j in range(n) {
            if bx[i][j] != "." {
                grid[r + i][c + j] = p
            }
        }
    }
    pieces += 1
    let kept: [[str]] = []
    let k = 0
    for row in grid {
        if has_empty(row) {
            kept.append(row)
        } else {
            k += 1
        }
    }
    let newgrid: [[str]] = []
    for _ in range(k) {
        newgrid.append(["." for _ in range(W)])
    }
    for row in kept {
        newgrid.append(row)
    }
    grid = newgrid
    if k == 0 {
        combo = 0
    } else {
        combo += 1
        let lv = 1 + removed // 10
        let bs = [100, 300, 500, 800]
        let e = 0
        if board_empty() { e = 1000 }
        let pts = lv * (bs[k - 1] + 50 * (combo - 1) + e)
        score += pts
        removed += k
        print(f"clear {k} combo {combo} points {pts}")
    }
}

fn do_drop(p: str, moves: str) {
    let bx = piece_box(p)
    let n = len(bx)
    let r = 0
    let c = (W - n) // 2
    if not legal(bx, r, c) {
        over = true
        print(f"game over at command {cmd_no}")
        return
    }
    let offs = [(0, 0), (0, -1), (0, 1), (-1, 0), (0, -2), (0, 2)]
    let locked = false
    for ch in moves {
        if ch == "<" {
            if legal(bx, r, c - 1) { c -= 1 }
        } else if ch == ">" {
            if legal(bx, r, c + 1) { c += 1 }
        } else if ch == "r" or ch == "l" {
            let nb = rotate(bx, ch == "r")
            let ok = false
            for dr, dc in offs {
                if not ok and legal(nb, r + dr, c + dc) {
                    ok = true
                    bx = nb
                    r += dr
                    c += dc
                }
            }
        } else if ch == "v" {
            if legal(bx, r + 1, c) {
                r += 1
                score += 1
            } else {
                locked = true
                break
            }
        } else if ch == "!" {
            while legal(bx, r + 1, c) {
                r += 1
                score += 2
            }
            locked = true
            break
        }
    }
    if not locked {
        while legal(bx, r + 1, c) {
            r += 1
        }
    }
    do_lock(bx, r, c, p)
}

fn do_garbage(k: int, col: int) {
    for _ in range(k) {
        if has_filled(grid[0]) {
            over = true
            print(f"game over at command {cmd_no}")
            return
        }
        grid.pop(0)
        let row: [str] = []
        for j in range(W) {
            if j == col {
                row.append(".")
            } else {
                row.append("#")
            }
        }
        grid.append(row)
    }
}

fn show_board() {
    let r0 = 0
    while r0 < H and not has_filled(grid[r0]) {
        r0 += 1
    }
    for r in range(r0, H) {
        print("|" + "".join(grid[r]) + "|")
    }
    print("+" + "-" * W + "+")
}

fn show_stats() {
    let lv = 1 + removed // 10
    print(f"score {score} rows {removed} level {lv} pieces {pieces}")
    let hs: [int] = []
    let holes = 0
    for c in range(W) {
        let h = 0
        let found = false
        for r in range(H) {
            if not found and grid[r][c] != "." {
                found = true
                h = H - r
            }
        }
        hs.append(h)
        let seen = false
        for r in range(H) {
            if grid[r][c] != "." {
                seen = true
            } else if seen {
                holes += 1
            }
        }
    }
    print("heights " + " ".join([str(x) for x in hs]))
    print(f"holes {holes}")
}

fn main() {
    let lines = read_lines()
    let first = lines[0].split()
    W = int(first[0])
    H = int(first[1])
    grid = [["." for _ in range(W)] for _ in range(H)]
    for line in lines[1:] {
        let t = line.split()
        if len(t) == 0 { continue }
        cmd_no += 1
        let cmd = t[0]
        if cmd == "drop" {
            if not over {
                let moves = ""
                if len(t) > 2 { moves = t[2] }
                do_drop(t[1], moves)
            }
        } else if cmd == "garbage" {
            if not over { do_garbage(int(t[1]), int(t[2])) }
        } else if cmd == "show" {
            show_board()
        } else if cmd == "stats" {
            show_stats()
        }
    }
}
```