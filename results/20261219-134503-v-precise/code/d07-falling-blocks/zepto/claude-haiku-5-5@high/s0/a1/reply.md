```zepto
# Falling blocks simulator

let wd = 0
let ht = 0
let board: [[str]] = []
let score = 0
let rows_removed = 0
let combo = 0
let pieces_locked = 0

let ROT_OFFS = [(0, 0), (0, -1), (0, 1), (-1, 0), (0, -2), (0, 2)]

fn shape_of(p: str) -> [str] {
    return match p {
        "I" => ["....", "IIII", "....", "...."]
        "O" => ["OO", "OO"]
        "T" => [".T.", "TTT", "..."]
        "S" => [".SS", "SS.", "..."]
        "Z" => ["ZZ.", ".ZZ", "..."]
        "J" => ["J..", "JJJ", "..."]
        "L" => ["..L", "LLL", "..."]
        _ => ["..."]
    }
}

fn rotate(box: [str], cw: bool) -> [str] {
    let n = len(box)
    let out: [str] = []
    for r in range(n) {
        let line = ""
        for c in range(n) {
            if cw {
                line += box[n - 1 - c][r]
            } else {
                line += box[c][n - 1 - r]
            }
        }
        out.append(line)
    }
    return out
}

fn legal(box: [str], row: int, col: int) -> bool {
    let n = len(box)
    for i in range(n) {
        for j in range(n) {
            if box[i][j] != "." {
                let r = row + i
                let c = col + j
                if r < 0 or r >= ht or c < 0 or c >= wd {
                    return false
                }
                if board[r][c] != "." {
                    return false
                }
            }
        }
    }
    return true
}

fn row_filled(r: [str]) -> bool {
    for x in r {
        if x != "." {
            return true
        }
    }
    return false
}

fn lock_piece(p: str, box: [str], row: int, col: int) {
    let n = len(box)
    for i in range(n) {
        for j in range(n) {
            if box[i][j] != "." {
                board[row + i][col + j] = p
            }
        }
    }
    pieces_locked += 1
    let kept: [[str]] = []
    let k = 0
    for r in range(ht) {
        if "." in board[r] {
            kept.append(board[r])
        } else {
            k += 1
        }
    }
    if k == 0 {
        combo = 0
    } else {
        combo += 1
        let bases = [0, 100, 300, 500, 800]
        let base = bases[k]
        let level = 1 + rows_removed // 10
        let empty_now = true
        for r in kept {
            if row_filled(r) {
                empty_now = false
            }
        }
        let e = 0
        if empty_now {
            e = 1000
        }
        let pts = level * (base + 50 * (combo - 1) + e)
        score += pts
        rows_removed += k
        print(f"clear {k} combo {combo} points {pts}")
    }
    let fresh: [[str]] = []
    for _ in range(k) {
        fresh.append(["."] * wd)
    }
    for r in kept {
        fresh.append(r)
    }
    board.clear()
    board.extend(fresh)
}

fn drop_piece(p: str, moves: str) -> bool {
    let box = shape_of(p)
    let n = len(box)
    let row = 0
    let col = (wd - n) // 2
    if not legal(box, row, col) {
        return false
    }
    let locked = false
    for m in moves {
        if m == "<" {
            if legal(box, row, col - 1) {
                col -= 1
            }
        } elif m == ">" {
            if legal(box, row, col + 1) {
                col += 1
            }
        } elif m == "r" or m == "l" {
            let nb = rotate(box, m == "r")
            for dr, dc in ROT_OFFS {
                if legal(nb, row + dr, col + dc) {
                    box = nb
                    row += dr
                    col += dc
                    break
                }
            }
        } elif m == "v" {
            if legal(box, row + 1, col) {
                row += 1
                score += 1
            } else {
                locked = true
                break
            }
        } elif m == "!" {
            while legal(box, row + 1, col) {
                row += 1
                score += 2
            }
            locked = true
            break
        }
    }
    if not locked {
        while legal(box, row + 1, col) {
            row += 1
        }
    }
    lock_piece(p, box, row, col)
    return true
}

fn garbage(k: int, c: int) -> bool {
    for _ in range(k) {
        if row_filled(board[0]) {
            return false
        }
        board.pop(0)
        let line = ["#"] * wd
        line[c] = "."
        board.append(line)
    }
    return true
}

fn show() {
    let top = ht
    for r in range(ht) {
        if row_filled(board[r]) {
            top = r
            break
        }
    }
    for r in range(top, ht) {
        print("|" + "".join(board[r]) + "|")
    }
    print("+" + "-" * wd + "+")
}

fn stats() {
    let lvl = 1 + rows_removed // 10
    print(f"score {score} rows {rows_removed} level {lvl} pieces {pieces_locked}")
    let hs: [str] = []
    for c in range(wd) {
        let h = 0
        for r in range(ht) {
            if board[r][c] != "." {
                h = ht - r
                break
            }
        }
        hs.append(str(h))
    }
    print("heights " + " ".join(hs))
    let holes = 0
    for c in range(wd) {
        let seen = false
        for r in range(ht) {
            if board[r][c] != "." {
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
    wd = int(first[0])
    ht = int(first[1])
    for _ in range(ht) {
        board.append(["."] * wd)
    }
    let cmdno = 0
    let over = false
    for line in lines[1:] {
        let t = line.split()
        if len(t) == 0 {
            continue
        }
        cmdno += 1
        if t[0] == "drop" {
            if not over {
                let moves = ""
                if len(t) > 2 {
                    moves = t[2]
                }
                if not drop_piece(t[1], moves) {
                    over = true
                    print(f"game over at command {cmdno}")
                }
            }
        } elif t[0] == "garbage" {
            if not over {
                if not garbage(int(t[1]), int(t[2])) {
                    over = true
                    print(f"game over at command {cmdno}")
                }
            }
        } elif t[0] == "show" {
            show()
        } elif t[0] == "stats" {
            stats()
        }
    }
}
```