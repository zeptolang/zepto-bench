The program now supports holding with `h` and the bomb piece `B`, and `stats` prints a `held` line. The `drop` function takes the hold and swap logic, and `lock` handles the bomb as a special case. I traced the example by hand and it matches the expected output. The program has not been compiled or run.

```zepto
# Falling blocks: simulation of the board, pieces, line clears, garbage rows,
# hold and bombs.

struct Game {
    w: int
    h: int
    board: [str]
    score: int
    rows: int
    combo: int
    pieces: int
    over: bool
    held: str
}

fn size(p: str) -> int {
    if p == "I" { return 4 }
    if p == "O" { return 2 }
    if p == "B" { return 1 }
    return 3
}

# Flat n*n box of the piece, "." for empty cells.
fn base(p: str) -> str {
    if p == "I" { return "....IIII........" }
    if p == "O" { return "OOOO" }
    if p == "B" { return "B" }
    if p == "T" { return ".T.TTT..." }
    if p == "S" { return ".SSSS...." }
    if p == "Z" { return "ZZ..ZZ..." }
    if p == "J" { return "J..JJJ..." }
    return "..LLLL..."
}

fn rot(sh: str, n: int, cw: bool) -> str {
    let out: [str] = ["."] * (n * n)
    for r in range(n) {
        for c in range(n) {
            let nr = 0
            let nc = 0
            if cw {
                nr = c
                nc = n - 1 - r
            } else {
                nr = n - 1 - c
                nc = r
            }
            out[nr * n + nc] = sh[r * n + c]
        }
    }
    return "".join(out)
}

fn legal(g: Game, sh: str, n: int, row: int, col: int) -> bool {
    for r in range(n) {
        for c in range(n) {
            if sh[r * n + c] != "." {
                let br = row + r
                let bc = col + c
                if br < 0 or br >= g.h or bc < 0 or bc >= g.w { return false }
                if g.board[br * g.w + bc] != "." { return false }
            }
        }
    }
    return true
}

fn rowfilled(g: Game, r: int) -> bool {
    for c in range(g.w) {
        if g.board[r * g.w + c] != "." { return true }
    }
    return false
}

fn lock(g: Game, sh: str, n: int, row: int, col: int, letter: str) {
    if letter == "B" {
        let cnt = 0
        for r in range(row - 1, row + 2) {
            for c in range(col - 1, col + 2) {
                if r >= 0 and r < g.h and c >= 0 and c < g.w {
                    if g.board[r * g.w + c] != "." {
                        cnt += 1
                        g.board[r * g.w + c] = "."
                    }
                }
            }
        }
        g.pieces += 1
        g.combo = 0
        let lvl = 1 + g.rows // 10
        g.score += 10 * cnt * lvl
        print(f"blast {cnt}")
        return
    }
    for r in range(n) {
        for c in range(n) {
            if sh[r * n + c] != "." { g.board[(row + r) * g.w + col + c] = letter }
        }
    }
    g.pieces += 1
    let w = g.w
    let k = 0
    let kept: [str] = []
    for r in range(g.h) {
        let full = true
        for c in range(w) {
            if g.board[r * w + c] == "." { full = false }
        }
        if full {
            k += 1
        } else {
            kept.extend(g.board[r * w:r * w + w])
        }
    }
    let nb: [str] = ["."] * (k * w)
    nb.extend(kept)
    if k == 0 {
        g.combo = 0
    } else {
        g.combo += 1
        let lvl = 1 + g.rows // 10
        let bases = [0, 100, 300, 500, 800]
        let allempty = true
        for x in nb {
            if x != "." { allempty = false }
        }
        let e = 0
        if allempty { e = 1000 }
        let pts = lvl * (bases[k] + 50 * (g.combo - 1) + e)
        g.rows += k
        g.score += pts
        print(f"clear {k} combo {g.combo} points {pts}")
    }
    g.board = nb
}

fn drop(g: Game, letter0: str, moves: str, cmdn: int) {
    let letter = letter0
    let n = size(letter)
    let sh = base(letter)
    let row = 0
    let col = (g.w - n) // 2
    if not legal(g, sh, n, row, col) {
        g.over = true
        print(f"game over at command {cmdn}")
        return
    }
    let offs = [(0, 0), (0, -1), (0, 1), (-1, 0), (0, -2), (0, 2)]
    let locked = false
    let held_used = false
    for ch in moves {
        if ch == "<" {
            if legal(g, sh, n, row, col - 1) { col -= 1 }
        } elif ch == ">" {
            if legal(g, sh, n, row, col + 1) { col += 1 }
        } elif ch == "h" and not held_used {
            held_used = true
            if g.held == "" {
                g.held = letter
                return
            }
            let old = letter
            letter = g.held
            g.held = old
            n = size(letter)
            sh = base(letter)
            row = 0
            col = (g.w - n) // 2
            if not legal(g, sh, n, row, col) {
                g.over = true
                print(f"game over at command {cmdn}")
                return
            }
        } elif ch == "r" or ch == "l" {
            let ns = rot(sh, n, ch == "r")
            for dr, dc in offs {
                if legal(g, ns, n, row + dr, col + dc) {
                    sh = ns
                    row += dr
                    col += dc
                    break
                }
            }
        } elif ch == "v" {
            if legal(g, sh, n, row + 1, col) {
                row += 1
                g.score += 1
            } else {
                lock(g, sh, n, row, col, letter)
                locked = true
                break
            }
        } elif ch == "!" {
            while legal(g, sh, n, row + 1, col) {
                row += 1
                g.score += 2
            }
            lock(g, sh, n, row, col, letter)
            locked = true
            break
        }
    }
    if not locked {
        while legal(g, sh, n, row + 1, col) {
            row += 1
        }
        lock(g, sh, n, row, col, letter)
    }
}

fn garbage(g: Game, kk: int, cc: int, cmdn: int) {
    for i in range(kk) {
        if rowfilled(g, 0) {
            g.over = true
            print(f"game over at command {cmdn}")
            return
        }
        let row: [str] = ["#"] * g.w
        row[cc] = "."
        g.board = g.board[g.w:] + row
    }
}

fn show(g: Game) {
    let top = g.h
    for r in range(g.h) {
        if rowfilled(g, r) {
            top = r
            break
        }
    }
    for r in range(top, g.h) {
        let s = "|"
        for c in range(g.w) {
            s += g.board[r * g.w + c]
        }
        s += "|"
        print(s)
    }
    print("+" + "-" * g.w + "+")
}

fn stats(g: Game) {
    let lvl = 1 + g.rows // 10
    print(f"score {g.score} rows {g.rows} level {lvl} pieces {g.pieces}")
    let hs: [str] = []
    for c in range(g.w) {
        let hh = 0
        for r in range(g.h) {
            if g.board[r * g.w + c] != "." {
                hh = g.h - r
                break
            }
        }
        hs.append(str(hh))
    }
    print("heights " + " ".join(hs))
    let holes = 0
    for c in range(g.w) {
        let seen = false
        for r in range(g.h) {
            if g.board[r * g.w + c] != "." {
                seen = true
            } elif seen {
                holes += 1
            }
        }
    }
    print(f"holes {holes}")
    if g.held == "" {
        print("held -")
    } else {
        print("held " + g.held)
    }
}

fn main() {
    let lines = read_lines()
    let first = lines[0].split()
    let w = int(first[0])
    let h = int(first[1])
    let board: [str] = ["."] * (w * h)
    let g = Game(w, h, board, 0, 0, 0, 0, false, "")
    let cmdn = 0
    for line in lines[1:] {
        let parts = line.split()
        if len(parts) == 0 { continue }
        cmdn += 1
        let cmd = parts[0]
        if cmd == "drop" {
            if not g.over {
                let moves = ""
                if len(parts) > 2 { moves = parts[2] }
                drop(g, parts[1], moves, cmdn)
            }
        } elif cmd == "garbage" {
            if not g.over { garbage(g, int(parts[1]), int(parts[2]), cmdn) }
        } elif cmd == "show" {
            show(g)
        } elif cmd == "stats" {
            stats(g)
        }
    }
}
```