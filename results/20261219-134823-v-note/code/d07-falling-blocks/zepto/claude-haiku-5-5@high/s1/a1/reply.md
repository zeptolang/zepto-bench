```zepto
# Falling blocks: simulation of the board game described in the task.

let width = 0
let height = 0
let board: [[str]] = []
let score = 0
let rows_removed = 0
let combo = 0
let locked_count = 0
let game_over = false
let cmd_no = 0

fn box_size(p: str) -> int {
    if p == "I" { return 4 }
    if p == "O" { return 2 }
    return 3
}

fn base_cells(p: str) -> [(int, int)] {
    if p == "I" { return [(1, 0), (1, 1), (1, 2), (1, 3)] }
    if p == "O" { return [(0, 0), (0, 1), (1, 0), (1, 1)] }
    if p == "T" { return [(0, 1), (1, 0), (1, 1), (1, 2)] }
    if p == "S" { return [(0, 1), (0, 2), (1, 0), (1, 1)] }
    if p == "Z" { return [(0, 0), (0, 1), (1, 1), (1, 2)] }
    if p == "J" { return [(0, 0), (1, 0), (1, 1), (1, 2)] }
    return [(0, 2), (1, 0), (1, 1), (1, 2)]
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

fn legal(cells: [(int, int)], pr: int, pc: int) -> bool {
    for r, c in cells {
        let rr = pr + r
        let cc = pc + c
        if rr < 0 or rr >= height or cc < 0 or cc >= width {
            return false
        }
        if board[rr][cc] != "." {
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

fn full_row(row: [str]) -> bool {
    for ch in row {
        if ch == "." {
            return false
        }
    }
    return true
}

fn board_empty() -> bool {
    for row in board {
        if row_has_filled(row) {
            return false
        }
    }
    return true
}

fn place_piece(p: str, cells: [(int, int)], pr: int, pc: int) {
    locked_count += 1
    for r, c in cells {
        let rowv = board[pr + r]
        rowv[pc + c] = p
    }
    let k = 0
    let keep: [[str]] = []
    for row in board {
        if full_row(row) {
            k += 1
        } else {
            keep.append(row)
        }
    }
    let nb: [[str]] = []
    for i in range(k) {
        nb.append(["."] * width)
    }
    for row in keep {
        nb.append(row)
    }
    board = nb
    if k == 0 {
        combo = 0
        return
    }
    let level = 1 + rows_removed // 10
    combo += 1
    let base = 0
    if k == 1 {
        base = 100
    } elif k == 2 {
        base = 300
    } elif k == 3 {
        base = 500
    } else {
        base = 800
    }
    let e = 0
    if board_empty() {
        e = 1000
    }
    let pts = level * (base + 50 * (combo - 1) + e)
    score += pts
    rows_removed += k
    print(f"clear {k} combo {combo} points {pts}")
}

fn drop(p: str, moves: str) {
    if game_over {
        return
    }
    let n = box_size(p)
    let cells = base_cells(p)
    let pr = 0
    let pc = (width - n) // 2
    if not legal(cells, pr, pc) {
        game_over = true
        print(f"game over at command {cmd_no}")
        return
    }
    let locked = false
    for ch in moves {
        if ch == "<" {
            if legal(cells, pr, pc - 1) {
                pc -= 1
            }
        } elif ch == ">" {
            if legal(cells, pr, pc + 1) {
                pc += 1
            }
        } elif ch == "r" or ch == "l" {
            let nc = rotate(cells, n, ch == "r")
            let offs = [(0, 0), (0, -1), (0, 1), (-1, 0), (0, -2), (0, 2)]
            let done = false
            for dr, dc in offs {
                if (not done) and legal(nc, pr + dr, pc + dc) {
                    cells = nc
                    pr += dr
                    pc += dc
                    done = true
                }
            }
        } elif ch == "v" {
            if legal(cells, pr + 1, pc) {
                pr += 1
                score += 1
            } else {
                locked = true
            }
        } elif ch == "!" {
            while legal(cells, pr + 1, pc) {
                pr += 1
                score += 2
            }
            locked = true
        }
        if locked {
            break
        }
    }
    if not locked {
        while legal(cells, pr + 1, pc) {
            pr += 1
        }
    }
    place_piece(p, cells, pr, pc)
}

fn garbage(k: int, c: int) {
    if game_over {
        return
    }
    for i in range(k) {
        if row_has_filled(board[0]) {
            game_over = true
            print(f"game over at command {cmd_no}")
            return
        }
        let g: [str] = ["#"] * width
        g[c] = "."
        board.pop(0)
        board.append(g)
    }
}

fn show() {
    let top = height
    for i in range(height) {
        if top == height and row_has_filled(board[i]) {
            top = i
        }
    }
    for i in range(top, height) {
        print("|" + "".join(board[i]) + "|")
    }
    print("+" + "-" * width + "+")
}

fn stats() {
    print(f"score {score} rows {rows_removed} level {1 + rows_removed // 10} pieces {locked_count}")
    let hs: [int] = []
    for c in range(width) {
        let h = 0
        for r in range(height) {
            if board[r][c] != "." {
                h = height - r
                break
            }
        }
        hs.append(h)
    }
    print("heights " + " ".join([str(x) for x in hs]))
    let holes = 0
    for c in range(width) {
        let seen = false
        for r in range(height) {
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
    width = int(first[0])
    height = int(first[1])
    for i in range(height) {
        board.append(["."] * width)
    }
    for line in lines[1:] {
        let t = line.split()
        if len(t) == 0 {
            continue
        }
        cmd_no += 1
        if t[0] == "drop" {
            let moves = ""
            if len(t) > 2 {
                moves = t[2]
            }
            drop(t[1], moves)
        } elif t[0] == "garbage" {
            garbage(int(t[1]), int(t[2]))
        } elif t[0] == "show" {
            show()
        } elif t[0] == "stats" {
            stats()
        }
    }
}
```