```zepto
struct Game { w: int, h: int, g: [str], score: int = 0, removed: int = 0, combo: int = 0, pieces: int = 0, over: bool = false }

fn shape(p: str) -> [str] {
    if p == "I" { return ["....", "IIII", "....", "...."] }
    if p == "O" { return ["OO", "OO"] }
    if p == "T" { return [".T.", "TTT", "..."] }
    if p == "S" { return [".SS", "SS.", "..."] }
    if p == "Z" { return ["ZZ.", ".ZZ", "..."] }
    if p == "J" { return ["J..", "JJJ", "..."] }
    return ["..L", "LLL", "..."]
}

fn rotate(b: [str], cw: bool) -> [str] {
    let n = len(b)
    let out: [str] = []
    for r in range(n) {
        let row = ""
        for c in range(n) {
            if cw {
                row += b[n - 1 - c][r]
            } else {
                row += b[c][n - 1 - r]
            }
        }
        out.append(row)
    }
    return out
}

fn legal(gm: Game, b: [str], pr: int, pc: int) -> bool {
    let n = len(b)
    for r in range(n) {
        for c in range(n) {
            if b[r][c] != "." {
                let br = pr + r
                let bc = pc + c
                if br < 0 or br >= gm.h or bc < 0 or bc >= gm.w { return false }
                if gm.g[br * gm.w + bc] != "." { return false }
            }
        }
    }
    return true
}

fn lock_piece(gm: Game, b: [str], pr: int, pc: int) {
    let n = len(b)
    for r in range(n) {
        for c in range(n) {
            if b[r][c] != "." {
                gm.g[(pr + r) * gm.w + pc + c] = b[r][c]
            }
        }
    }
    gm.pieces += 1
    let full: [bool] = []
    let k = 0
    for r in range(gm.h) {
        let f = true
        for c in range(gm.w) {
            if gm.g[r * gm.w + c] == "." { f = false }
        }
        if f { k += 1 }
        full.append(f)
    }
    if k == 0 {
        gm.combo = 0
        return
    }
    let ng: [str] = []
    for i in range(gm.w * gm.h) { ng.append(".") }
    let dst = gm.h - 1
    for r2 in range(gm.h) {
        let r = gm.h - 1 - r2
        if not full[r] {
            for c in range(gm.w) {
                ng[dst * gm.w + c] = gm.g[r * gm.w + c]
            }
            dst -= 1
        }
    }
    gm.g = ng
    let empty = true
    for i in range(len(ng)) {
        if ng[i] != "." { empty = false }
    }
    let level = 1 + gm.removed // 10
    gm.removed += k
    gm.combo += 1
    let base = 100
    if k == 2 { base = 300 }
    if k == 3 { base = 500 }
    if k == 4 { base = 800 }
    let e = 0
    if empty { e = 1000 }
    let pts = level * (base + 50 * (gm.combo - 1) + e)
    gm.score += pts
    print(f"clear {k} combo {gm.combo} points {pts}")
}

fn drop_piece(gm: Game, p: str, moves: str) -> bool {
    let b = shape(p)
    let n = len(b)
    let pr = 0
    let pc = (gm.w - n) // 2
    if not legal(gm, b, pr, pc) { return true }
    let dr = [0, 0, 0, -1, 0, 0]
    let dc = [0, -1, 1, 0, -2, 2]
    let locked = false
    for ch in moves {
        if locked { break }
        if ch == "<" {
            if legal(gm, b, pr, pc - 1) { pc -= 1 }
        } else if ch == ">" {
            if legal(gm, b, pr, pc + 1) { pc += 1 }
        } else if ch == "r" or ch == "l" {
            let nb = rotate(b, ch == "r")
            for i in range(6) {
                if legal(gm, nb, pr + dr[i], pc + dc[i]) {
                    b = nb
                    pr += dr[i]
                    pc += dc[i]
                    break
                }
            }
        } else if ch == "v" {
            if legal(gm, b, pr + 1, pc) {
                pr += 1
                gm.score += 1
            } else {
                lock_piece(gm, b, pr, pc)
                locked = true
            }
        } else if ch == "!" {
            while legal(gm, b, pr + 1, pc) {
                pr += 1
                gm.score += 2
            }
            lock_piece(gm, b, pr, pc)
            locked = true
        }
    }
    if not locked {
        while legal(gm, b, pr + 1, pc) {
            pr += 1
        }
        lock_piece(gm, b, pr, pc)
    }
    return false
}

fn add_garbage(gm: Game, k: int, c: int) -> bool {
    for i in range(k) {
        for col in range(gm.w) {
            if gm.g[col] != "." { return true }
        }
        let ng: [str] = []
        for idx in range(gm.w * (gm.h - 1)) {
            ng.append(gm.g[idx + gm.w])
        }
        for col in range(gm.w) {
            if col == c {
                ng.append(".")
            } else {
                ng.append("#")
            }
        }
        gm.g = ng
    }
    return false
}

fn show_board(gm: Game) {
    let top = gm.h
    for r in range(gm.h) {
        let has = false
        for c in range(gm.w) {
            if gm.g[r * gm.w + c] != "." { has = true }
        }
        if has {
            top = r
            break
        }
    }
    for r in range(top, gm.h) {
        let s = "|"
        for c in range(gm.w) {
            s += gm.g[r * gm.w + c]
        }
        s += "|"
        print(s)
    }
    let line = "+"
    for c in range(gm.w) { line += "-" }
    line += "+"
    print(line)
}

fn show_stats(gm: Game) {
    let lvl = 1 + gm.removed // 10
    print(f"score {gm.score} rows {gm.removed} level {lvl} pieces {gm.pieces}")
    let hs = ""
    for c in range(gm.w) {
        let ht = 0
        for r in range(gm.h) {
            if gm.g[r * gm.w + c] != "." {
                ht = gm.h - r
                break
            }
        }
        if c > 0 { hs += " " }
        hs += f"{ht}"
    }
    print(f"heights {hs}")
    let holes = 0
    for c in range(gm.w) {
        let seen = false
        for r in range(gm.h) {
            if gm.g[r * gm.w + c] != "." {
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
    let first = lines[0].strip().split(" ")
    let w = int(first[0])
    let h = int(first[1])
    let g: [str] = []
    for i in range(w * h) { g.append(".") }
    let gm = Game(w, h, g)
    let cmd = 0
    for li in range(1, len(lines)) {
        let line = lines[li].strip()
        if line == "" { continue }
        cmd += 1
        let parts = line.split(" ")
        let op = parts[0]
        if op == "drop" {
            if not gm.over {
                let moves = ""
                if len(parts) >= 3 { moves = parts[2] }
                if drop_piece(gm, parts[1], moves) {
                    gm.over = true
                    print(f"game over at command {cmd}")
                }
            }
        } else if op == "garbage" {
            if not gm.over {
                let k = int(parts[1])
                let c = int(parts[2])
                if add_garbage(gm, k, c) {
                    gm.over = true
                    print(f"game over at command {cmd}")
                }
            }
        } else if op == "show" {
            show_board(gm)
        } else if op == "stats" {
            show_stats(gm)
        }
    }
}
```