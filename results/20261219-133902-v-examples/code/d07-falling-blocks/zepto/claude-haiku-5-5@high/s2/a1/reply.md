```zepto
# Falling blocks: a board of W columns and H rows, seven pieces, line clears and garbage rows.

let PIECES: {str: [str]} = {"I": ["....", "IIII", "....", "...."], "O": ["OO", "OO"], "T": [".T.", "TTT", "..."], "S": [".SS", "SS.", "..."], "Z": ["ZZ.", ".ZZ", "..."], "J": ["J..", "JJJ", "..."], "L": ["..L", "LLL", "..."]}

let BASE: [int] = [0, 100, 300, 500, 800]

fn rot_cw(b: [str]) -> [str] {
    let n = len(b)
    let out: [str] = []
    for r in range(n) {
        let row = ""
        for c in range(n) {
            row += b[n - 1 - c][r]
        }
        out.append(row)
    }
    return out
}

fn rot_ccw(b: [str]) -> [str] {
    let n = len(b)
    let out: [str] = []
    for r in range(n) {
        let row = ""
        for c in range(n) {
            row += b[c][n - 1 - r]
        }
        out.append(row)
    }
    return out
}

fn row_empty(row: [str]) -> bool {
    for x in row {
        if x != "." { return false }
    }
    return true
}

struct Game {
    width: int
    height: int
    board: [[str]]
    score: int = 0
    removed: int = 0
    pieces: int = 0
    combo: int = 0
    over: bool = false

    fn legal(self, cells: [str], pr: int, pc: int) -> bool {
        let n = len(cells)
        for r in range(n) {
            for c in range(n) {
                if cells[r][c] != "." {
                    let y = pr + r
                    let x = pc + c
                    if y < 0 or y >= self.height or x < 0 or x >= self.width {
                        return false
                    }
                    if self.board[y][x] != "." {
                        return false
                    }
                }
            }
        }
        return true
    }

    fn is_empty(self) -> bool {
        for row in self.board {
            if not row_empty(row) { return false }
        }
        return true
    }

    fn place(self, cells: [str], pr: int, pc: int) {
        let n = len(cells)
        for r in range(n) {
            for c in range(n) {
                if cells[r][c] != "." {
                    self.board[pr + r][pc + c] = cells[r][c]
                }
            }
        }
        self.pieces += 1
        let keep: [[str]] = []
        let k = 0
        for row in self.board {
            if "." in row {
                keep.append(row)
            } else {
                k += 1
            }
        }
        if k == 0 {
            self.combo = 0
            return
        }
        let nb: [[str]] = []
        for _ in range(k) {
            nb.append(["."] * self.width)
        }
        for row in keep {
            nb.append(row)
        }
        self.board = nb
        self.combo += 1
        let level = 1 + self.removed // 10
        let bonus = 0
        if self.is_empty() { bonus = 1000 }
        let pts = level * (BASE[k] + 50 * (self.combo - 1) + bonus)
        self.score += pts
        self.removed += k
        print(f"clear {k} combo {self.combo} points {pts}")
    }

    fn drop(self, p: str, moves: str) -> bool {
        let cells = PIECES[p]
        let n = len(cells)
        let pr = 0
        let pc = (self.width - n) // 2
        if not self.legal(cells, pr, pc) { return false }
        let locked = false
        let i = 0
        while i < len(moves) and not locked {
            let m = moves[i]
            i += 1
            if m == "<" and self.legal(cells, pr, pc - 1) {
                pc -= 1
            }
            if m == ">" and self.legal(cells, pr, pc + 1) {
                pc += 1
            }
            if m == "r" or m == "l" {
                let nb = rot_cw(cells)
                if m == "l" { nb = rot_ccw(cells) }
                let dr = [0, 0, 0, -1, 0, 0]
                let dc = [0, -1, 1, 0, -2, 2]
                for t in range(6) {
                    if self.legal(nb, pr + dr[t], pc + dc[t]) {
                        pr += dr[t]
                        pc += dc[t]
                        cells = nb
                        break
                    }
                }
            }
            if m == "v" {
                if self.legal(cells, pr + 1, pc) {
                    pr += 1
                    self.score += 1
                } else {
                    locked = true
                }
            }
            if m == "!" {
                while self.legal(cells, pr + 1, pc) {
                    pr += 1
                    self.score += 2
                }
                locked = true
            }
        }
        if not locked {
            while self.legal(cells, pr + 1, pc) {
                pr += 1
            }
        }
        self.place(cells, pr, pc)
        return true
    }

    fn garbage(self, k: int, c: int) -> bool {
        for _ in range(k) {
            if not row_empty(self.board[0]) { return false }
            self.board.pop(0)
            let row: [str] = ["#"] * self.width
            row[c] = "."
            self.board.append(row)
        }
        return true
    }

    fn show(self) {
        let top = self.height
        let r = 0
        while r < self.height and top == self.height {
            if not row_empty(self.board[r]) { top = r }
            r += 1
        }
        for y in range(top, self.height) {
            print("|" + "".join(self.board[y]) + "|")
        }
        print("+" + "-" * self.width + "+")
    }

    fn stats(self) {
        let level = 1 + self.removed // 10
        print(f"score {self.score} rows {self.removed} level {level} pieces {self.pieces}")
        let hs: [int] = []
        for c in range(self.width) {
            let h = 0
            for r in range(self.height) {
                if h == 0 and self.board[r][c] != "." {
                    h = self.height - r
                }
            }
            hs.append(h)
        }
        print("heights " + " ".join([str(x) for x in hs]))
        let holes = 0
        for c in range(self.width) {
            let seen = false
            for r in range(self.height) {
                if self.board[r][c] != "." {
                    seen = true
                }
                if self.board[r][c] == "." and seen {
                    holes += 1
                }
            }
        }
        print(f"holes {holes}")
    }
}

fn main() {
    let lines = read_lines()
    let dims = lines[0].strip().split(" ")
    let w = int(dims[0])
    let h = int(dims[1])
    let board: [[str]] = []
    for _ in range(h) {
        board.append(["."] * w)
    }
    let g = Game(w, h, board)
    let cmdno = 0
    for i in range(1, len(lines)) {
        let cmd = lines[i].strip()
        if cmd == "" { continue }
        cmdno += 1
        let parts = cmd.split(" ")
        let op = parts[0]
        if op == "drop" {
            if not g.over {
                let moves = ""
                if len(parts) > 2 { moves = parts[2] }
                if not g.drop(parts[1], moves) {
                    g.over = true
                    print(f"game over at command {cmdno}")
                }
            }
        }
        if op == "garbage" {
            if not g.over {
                if not g.garbage(int(parts[1]), int(parts[2])) {
                    g.over = true
                    print(f"game over at command {cmdno}")
                }
            }
        }
        if op == "show" {
            g.show()
        }
        if op == "stats" {
            g.stats()
        }
    }
}
```