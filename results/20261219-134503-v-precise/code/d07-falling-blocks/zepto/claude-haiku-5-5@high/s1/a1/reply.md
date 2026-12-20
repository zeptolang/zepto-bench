```zepto
let W = 0
let H = 0
let grid: [[str]] = []
let score = 0
let rows_removed = 0
let combo = 0
let pieces = 0
let over = false
let cmdno = 0

fn shape(name: str) -> [str] {
    return match name {
        "I" => ["....", "IIII", "....", "...."]
        "O" => ["OO", "OO"]
        "T" => [".T.", "TTT", "..."]
        "S" => [".SS", "SS.", "..."]
        "Z" => ["ZZ.", ".ZZ", "..."]
        "J" => ["J..", "JJJ", "..."]
        "L" => ["..L", "LLL", "..."]
        _ => fail("unknown piece")
    }
}

fn end_game() {
    over = true
    print(f"game over at command {cmdno}")
}

fn legal(box: [str], r: int, c: int) -> bool {
    let n = len(box)
    for i in range(n) {
        for j in range(n) {
            if box[i][j] != "." {
                let y = r + i
                let x = c + j
                if y < 0 or y >= H or x < 0 or x >= W {
                    return false
                }
                if grid[y][x] != "." {
                    return false
                }
            }
        }
    }
    return true
}

fn rotate(box: [str], cw: bool) -> [str] {
    let n = len(box)
    let out: [str] = []
    for r in range(n) {
        let row = ""
        for c in range(n) {
            if cw {
                row += box[n - 1 - c][r]
            } else {
                row += box[c][n - 1 - r]
            }
        }
        out.append(row)
    }
    return out
}

fn board_empty() -> bool {
    for row in grid {
        for cell in row {
            if cell != "." {
                return false
            }
        }
    }
    return true
}

fn clear_rows() -> int {
    let kept: [[str]] = []
    let k = 0
    for row in grid {
        if "." in row {
            kept.append(row)
        } else {
            k += 1
        }
    }
    if k == 0 {
        return 0
    }
    let top: [[str]] = []
    for _ in range(k) {
        top.append(["."] * W)
    }
    grid = top + kept
    return k
}

fn place(box: [str], r: int, c: int, letter: str) {
    let n = len(box)
    for i in range(n) {
        for j in range(n) {
            if box[i][j] != "." {
                grid[r + i][c + j] = letter
            }
        }
    }
    pieces += 1
    let old = rows_removed
    let k = clear_rows()
    if k == 0 {
        combo = 0
    } else {
        combo += 1
        let level = 1 + old // 10
        let bonus = 100
        if k == 2 {
            bonus = 300
        } elif k == 3 {
            bonus = 500
        } elif k == 4 {
            bonus = 800
        }
        let e = 0
        if board_empty() {
            e = 1000
        }
        let pts = level * (bonus + 50 * (combo - 1) + e)
        score += pts
        rows_removed += k
        print(f"clear {k} combo {combo} points {pts}")
    }
}

fn do_drop(name: str, moves: str) {
    let box = shape(name)
    let n = len(box)
    let r = 0
    let c = (W - n) // 2
    if not legal(box, r, c) {
        end_game()
        return
    }
    let offs = [(0, 0), (0, -1), (0, 1), (-1, 0), (0, -2), (0, 2)]
    let locked = false
    for ch in moves {
        if ch == "<" {
            if legal(box, r, c - 1) {
                c -= 1
            }
        } elif ch == ">" {
            if legal(box, r, c + 1) {
                c += 1
            }
        } elif ch == "r" or ch == "l" {
            let nb = rotate(box, ch == "r")
            for o in offs {
                if legal(nb, r + o.0, c + o.1) {
                    r += o.0
                    c += o.1
                    box = nb
                    break
                }
            }
        } elif ch == "v" {
            if legal(box, r + 1, c) {
                r += 1
                score += 1
            } else {
                locked = true
                break
            }
        } elif ch == "!" {
            while legal(box, r + 1, c) {
                r += 1
                score += 2
            }
            locked = true
            break
        }
    }
    if not locked {
        while legal(box, r + 1, c) {
            r += 1
        }
    }
    place(box, r, c, name)
}

fn do_garbage(k: int, col: int) {
    for _ in range(k) {
        let filled = false
        for cell in grid[0] {
            if cell != "." {
                filled = true
            }
        }
        if filled {
            end_game()
            return
        }
        grid.pop(0)
        let row = ["#"] * W
        row[col] = "."
        grid.append(row)
    }
}

fn row_has_fill(r: int) -> bool {
    for cell in grid[r] {
        if cell != "." {
            return true
        }
    }
    return false
}

fn do_show() {
    let top = H
    for r in range(H) {
        if top == H {
            if row_has_fill(r) {
                top = r
            }
        }
    }
    for r in range(top, H) {
        print("|" + "".join(grid[r]) + "|")
    }
    print("+" + "-" * W + "+")
}

fn do_stats() {
    let level = 1 + rows_removed // 10
    print(f"score {score} rows {rows_removed} level {level} pieces {pieces}")
    let hs: [str] = []
    for c in range(W) {
        let h = 0
        for r in range(H) {
            if h == 0 and grid[r][c] != "." {
                h = H - r
            }
        }
        hs.append(str(h))
    }
    print("heights " + " ".join(hs))
    let holes = 0
    for c in range(W) {
        let seen = false
        for r in range(H) {
            if grid[r][c] != "." {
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
    W = int(first[0])
    H = int(first[1])
    for _ in range(H) {
        grid.append(["."] * W)
    }
    for i in range(1, len(lines)) {
        let line = lines[i].strip()
        if line == "" {
            continue
        }
        cmdno += 1
        let parts = line.split()
        let op = parts[0]
        if op == "drop" {
            if not over {
                let moves = ""
                if len(parts) > 2 {
                    moves = parts[2]
                }
                do_drop(parts[1], moves)
            }
        } elif op == "garbage" {
            if not over {
                do_garbage(int(parts[1]), int(parts[2]))
            }
        } elif op == "show" {
            do_show()
        } elif op == "stats" {
            do_stats()
        }
    }
}
```