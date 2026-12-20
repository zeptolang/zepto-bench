```zepto
# Falling blocks: simulate drops, line clears, garbage rows, show and stats.

def shape_of(p: str) -> list[str]:
    if p == "I":
        return ["....", "IIII", "....", "...."]
    if p == "O":
        return ["OO", "OO"]
    if p == "T":
        return [".T.", "TTT", "..."]
    if p == "S":
        return [".SS", "SS.", "..."]
    if p == "Z":
        return ["ZZ.", ".ZZ", "..."]
    if p == "J":
        return ["J..", "JJJ", "..."]
    return ["..L", "LLL", "..."]

def rotate(grid: list[str], cw: bool) -> list[str]:
    n = len(grid)
    out: list[str] = []
    for i in range(n):
        row = ""
        for j in range(n):
            if cw:
                row += grid[n - 1 - j][i]
            else:
                row += grid[j][n - 1 - i]
        out.append(row)
    return out

def is_empty_row(row: list[str]) -> bool:
    for ch in row:
        if ch != ".":
            return False
    return True

class Game:
    W: int
    H: int
    board: list[list[str]]
    score: int = 0
    removed: int = 0
    combo: int = 0
    pieces: int = 0
    over: bool = False

    def legal(self, grid: list[str], r: int, c: int) -> bool:
        n = len(grid)
        for i in range(n):
            for j in range(n):
                if grid[i][j] != ".":
                    rr = r + i
                    cc = c + j
                    if rr < 0 or rr >= self.H or cc < 0 or cc >= self.W:
                        return False
                    if self.board[rr][cc] != ".":
                        return False
        return True

    def drop(self, p: str, moves: str):
        if self.over:
            return
        grid = shape_of(p)
        r = 0
        c = (self.W - len(grid)) // 2
        if not self.legal(grid, r, c):
            self.over = True
            return
        for m in moves:
            if m == "<" or m == ">":
                nc = c - 1 if m == "<" else c + 1
                if self.legal(grid, r, nc):
                    c = nc
            elif m == "r" or m == "l":
                rot = rotate(grid, m == "r")
                for kick in [(0, 0), (0, -1), (0, 1), (-1, 0), (0, -2), (0, 2)]:
                    nr = r + kick[0]
                    nc2 = c + kick[1]
                    if self.legal(rot, nr, nc2):
                        grid = rot
                        r = nr
                        c = nc2
                        break
            elif m == "v":
                if self.legal(grid, r + 1, c):
                    r += 1
                    self.score += 1
                else:
                    break
            elif m == "!":
                while self.legal(grid, r + 1, c):
                    r += 1
                    self.score += 2
                break
        while self.legal(grid, r + 1, c):
            r += 1
        self.lock(grid, r, c)
        self.pieces += 1

    def lock(self, grid: list[str], r: int, c: int):
        n = len(grid)
        for i in range(n):
            for j in range(n):
                if grid[i][j] != ".":
                    self.board[r + i][c + j] = grid[i][j]
        kept: list[list[str]] = []
        k = 0
        for row in self.board:
            if "." in row:
                kept.append(row)
            else:
                k += 1
        if k == 0:
            self.combo = 0
        else:
            self.combo += 1
            level = 1 + self.removed // 10
            base = 100
            if k == 2:
                base = 300
            elif k == 3:
                base = 500
            elif k == 4:
                base = 800
            empty = True
            for row in kept:
                if not is_empty_row(row):
                    empty = False
            extra = 0
            if empty:
                extra = 1000
            pts = level * (base + 50 * (self.combo - 1) + extra)
            self.score += pts
            print(f"clear {k} combo {self.combo} points {pts}")
        self.removed += k
        top: list[list[str]] = []
        for _ in range(k):
            top.append(["."] * self.W)
        self.board = top + kept

    def garbage(self, k: int, col: int):
        if self.over:
            return
        for _ in range(k):
            if not is_empty_row(self.board[0]):
                self.over = True
                return
            newrow = ["#"] * self.W
            newrow[col] = "."
            self.board = self.board[1:] + [newrow]

    def show(self):
        top = -1
        for i in range(self.H):
            if top < 0 and not is_empty_row(self.board[i]):
                top = i
        if top >= 0:
            for i in range(top, self.H):
                print("|" + "".join(self.board[i]) + "|")
        print("+" + "-" * self.W + "+")

    def stats(self):
        lev = 1 + self.removed // 10
        print(f"score {self.score} rows {self.removed} level {lev} pieces {self.pieces}")
        hs: list[str] = []
        for c in range(self.W):
            h = 0
            for i in range(self.H):
                if self.board[i][c] != ".":
                    h = self.H - i
                    break
            hs.append(str(h))
        print("heights " + " ".join(hs))
        holes = 0
        for c in range(self.W):
            seen = False
            for i in range(self.H):
                if self.board[i][c] != ".":
                    seen = True
                elif seen:
                    holes += 1
        print(f"holes {holes}")

def main():
    lines = read_lines()
    dims = lines[0].split()
    W = int(dims[0])
    H = int(dims[1])
    g = Game(W=W, H=H, board=[["."] * W for _ in range(H)])
    num = 0
    for raw in lines[1:]:
        line = raw.strip()
        if line == "":
            continue
        num += 1
        parts = line.split(" ")
        cmd = parts[0]
        was = g.over
        if cmd == "drop":
            moves = ""
            if len(parts) > 2:
                moves = parts[2]
            g.drop(parts[1], moves)
        elif cmd == "garbage":
            g.garbage(int(parts[1]), int(parts[2]))
        elif cmd == "show":
            g.show()
        elif cmd == "stats":
            g.stats()
        if g.over and not was:
            print(f"game over at command {num}")
```