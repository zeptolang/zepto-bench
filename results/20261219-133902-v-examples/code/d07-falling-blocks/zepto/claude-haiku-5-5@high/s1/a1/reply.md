```zepto
# Falling blocks: a board simulator with drops, line clears, garbage rows, and stats.

let PIECES = {
    "I": ["....", "IIII", "....", "...."],
    "O": ["OO", "OO"],
    "T": [".T.", "TTT", "..."],
    "S": [".SS", "SS.", "..."],
    "Z": ["ZZ.", ".ZZ", "..."],
    "J": ["J..", "JJJ", "..."],
    "L": ["..L", "LLL", "..."],
}

let ROT_OFFS = [(0, 0), (0, -1), (0, 1), (-1, 0), (0, -2), (0, 2)]

fn rotate_cw(s: [str]) -> [str] {
    let n = len(s)
    let out: [str] = []
    for r in range(n) {
        out.append("".join([s[n - 1 - c][r] for c in range(n)]))
    }
    return out
}

fn rotate_ccw(s: [str]) -> [str] {
    let n = len(s)
    let out: [str] = []
    for r in range(n) {
        out.append("".join([s[c][n - 1 - r] for c in range(n)]))
    }
    return out
}

struct Game {
    w: int
    h: int
    board: [[str]]
    score: int = 0
    removed: int = 0
    combo: int = 0
    pieces: int = 0
    over: bool = false

    fn legal(self, shape: [str], r: int, c: int) -> bool {
        let n = len(shape)
        for i in range(n) {
            for j in range(n) {
                if shape[i][j] != "." {
                    let rr = r + i
                    let cc = c + j
                    if rr < 0 or rr >= self.h or cc < 0 or cc >= self.w {
                        return false
                    }
                    if self.board[rr][cc] != "." {
                        return false
                    }
                }
            }
        }
        return true
    }

    fn do_lock(self, shape: [str], r: int, c: int) {
        let n = len(shape)
        for i in range(n) {
            for j in range(n) {
                if shape[i][j] != "." {
                    self.board[r + i][c + j] = shape[i][j]
                }
            }
        }
        let kept: [[str]] = []
        let k = 0
        for row in self.board {
            if "." in row {
                kept.append(row)
            } else {
                k += 1
            }
        }
        let nb: [[str]] = []
        for _ in range(k) {
            nb.append(["." for _ in range(self.w)])
        }
        for row in kept {
            nb.append(row)
        }
        self.board = nb
        self.pieces += 1
        if k == 0 {
            self.combo = 0
        } else {
            self.combo += 1
            let level = 1 + self.removed // 10
            let filled = 0
            for row in self.board {
                for x in row {
                    if x != "." {
                        filled += 1
                    }
                }
            }
            let bonus = 1000 if filled == 0 else 0
            let bases = [0, 100, 300, 500, 800]
            let pts = level * (bases[k] + 50 * (self.combo - 1) + bonus)
            self.score += pts
            self.removed += k
            print(f"clear {k} combo {self.combo} points {pts}")
        }
    }

    fn do_drop(self, num: int, p: str, moves: str) {
        if self.over {
            return
        }
        let cur = PIECES[p]
        let n = len(cur)
        let r = 0
        let c = (self.w - n) // 2
        if not self.legal(cur, r, c) {
            self.over = true
            print(f"game over at command {num}")
            return
        }
        let locked = false
        for ch in moves {
            if not locked {
                if ch == "<" {
                    if self.legal(cur, r, c - 1) {
                        c -= 1
                    }
                } elif ch == ">" {
                    if self.legal(cur, r, c + 1) {
                        c += 1
                    }
                } elif ch == "r" or ch == "l" {
                    let rot = rotate_cw(cur) if ch == "r" else rotate_ccw(cur)
                    let found = false
                    for dr, dc in ROT_OFFS {
                        if not found and self.legal(rot, r + dr, c + dc) {
                            found = true
                            cur = rot
                            r += dr
                            c += dc
                        }
                    }
                } elif ch == "v" {
                    if self.legal(cur, r + 1, c) {
                        r += 1
                        self.score += 1
                    } else {
                        self.do_lock(cur, r, c)
                        locked = true
                    }
                } elif ch == "!" {
                    while self.legal(cur, r + 1, c) {
                        r += 1
                        self.score += 2
                    }
                    self.do_lock(cur, r, c)
                    locked = true
                }
            }
        }
        if not locked {
            while self.legal(cur, r + 1, c) {
                r += 1
            }
            self.do_lock(cur, r, c)
        }
    }

    fn garbage(self, num: int, k: int, col: int) {
        if self.over {
            return
        }
        for _ in range(k) {
            let top_filled = false
            for x in self.board[0] {
                if x != "." {
                    top_filled = true
                }
            }
            if top_filled {
                self.over = true
                print(f"game over at command {num}")
                return
            }
            let nb: [[str]] = []
            for r in range(1, self.h) {
                nb.append(self.board[r])
            }
            let row = ["#" for _ in range(self.w)]
            row[col] = "."
            nb.append(row)
            self.board = nb
        }
    }

    fn show(self) {
        let top = self.h
        for r in range(self.h) {
            if top == self.h {
                for x in self.board[r] {
                    if x != "." {
                        top = r
                    }
                }
            }
        }
        for r in range(top, self.h) {
            print("|" + "".join(self.board[r]) + "|")
        }
        print("+" + "-" * self.w + "+")
    }

    fn stats(self) {
        let level = 1 + self.removed // 10
        print(f"score {self.score} rows {self.removed} level {level} pieces {self.pieces}")
        let hs: [int] = []
        for c in range(self.w) {
            let ht = 0
            for r in range(self.h) {
                if ht == 0 and self.board[r][c] != "." {
                    ht = self.h - r
                }
            }
            hs.append(ht)
        }
        print("heights " + " ".join([str(x) for x in hs]))
        let holes = 0
        for c in range(self.w) {
            let seen = false
            for r in range(self.h) {
                if self.board[r][c] == "." {
                    if seen {
                        holes += 1
                    }
                } else {
                    seen = true
                }
            }
        }
        print(f"holes {holes}")
    }
}

fn main() {
    let lines = read_lines()
    let w, h = [int(x) for x in lines[0].split()]
    let board: [[str]] = []
    for _ in range(h) {
        board.append(["." for _ in range(w)])
    }
    let g = Game(w, h, board)
    let num = 0
    for i in range(1, len(lines)) {
        let line = lines[i].strip()
        if line != "" {
            num += 1
            let parts = line.split(" ")
            let cmd = parts[0]
            if cmd == "drop" {
                let moves = parts[2] if len(parts) > 2 else ""
                g.do_drop(num, parts[1], moves)
            } elif cmd == "garbage" {
                g.garbage(num, int(parts[1]), int(parts[2]))
            } elif cmd == "show" {
                g.show()
            } elif cmd == "stats" {
                g.stats()
            }
        }
    }
}
```