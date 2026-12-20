```zepto
def base_shape(p: str) -> list[str]:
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


def rotate(s: list[str], cw: bool) -> list[str]:
    n = len(s)
    out: list[str] = []
    for r in range(n):
        row = ""
        for c in range(n):
            if cw:
                row += s[n - 1 - c][r]
            else:
                row += s[c][n - 1 - r]
        out.append(row)
    return out


class Game:
    W: int
    H: int
    board: list[list[str]]
    score: int = 0
    removed: int = 0
    combo: int = 0
    locked: int = 0
    over: bool = False

    def legal(self, shape: list[str], r: int, c: int) -> bool:
        n = len(shape)
        for i in range(n):
            for j in range(n):
                if shape[i][j] != ".":
                    y = r + i
                    x = c + j
                    if y < 0 or y >= self.H or x < 0 or x >= self.W:
                        return False
                    if self.board[y][x] != ".":
                        return False
        return True

    def row_filled(self, y: int) -> bool:
        for x in range(self.W):
            if self.board[y][x] != ".":
                return True
        return False

    def lock(self, shape: list[str], r: int, c: int):
        n = len(shape)
        for i in range(n):
            for j in range(n):
                if shape[i][j] != ".":
                    self.board[r + i][c + j] = shape[i][j]
        self.locked += 1
        keep: list[list[str]] = []
        k = 0
        for y in range(self.H):
            row = self.board[y]
            full = True
            for x in range(self.W):
                if row[x] == ".":
                    full = False
            if full:
                k += 1
            else:
                keep.append(row)
        if k > 0:
            fresh: list[list[str]] = []
            for _ in range(k):
                fresh.append(["."] * self.W)
            self.board = fresh + keep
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
            clean = True
            for y in range(self.H):
                for x in range(self.W):
                    if self.board[y][x] != ".":
                        clean = False
            bonus = 0
            if clean:
                bonus = 1000
            pts = level * (base + 50 * (self.combo - 1) + bonus)
            self.score += pts
            self.removed += k
            print(f"clear {k} combo {self.combo} points {pts}")

    def drop(self, p: str, moves: str):
        shape = base_shape(p)
        n = len(shape)
        r = 0
        c = (self.W - n) // 2
        if not self.legal(shape, r, c):
            self.over = True
            return
        for m in moves:
            if m == "<":
                if self.legal(shape, r, c - 1):
                    c -= 1
            elif m == ">":
                if self.legal(shape, r, c + 1):
                    c += 1
            elif m == "r" or m == "l":
                ns = rotate(shape, m == "r")
                for dr, dc in [(0, 0), (0, -1), (0, 1), (-1, 0), (0, -2), (0, 2)]:
                    if self.legal(ns, r + dr, c + dc):
                        shape = ns
                        r += dr
                        c += dc
                        break
            elif m == "v":
                if self.legal(shape, r + 1, c):
                    r += 1
                    self.score += 1
                else:
                    self.lock(shape, r, c)
                    return
            elif m == "!":
                while self.legal(shape, r + 1, c):
                    r += 1
                    self.score += 2
                self.lock(shape, r, c)
                return
        while self.legal(shape, r + 1, c):
            r += 1
        self.lock(shape, r, c)

    def garbage(self, k: int, col: int):
        for _ in range(k):
            if self.row_filled(0):
                self.over = True
                return
            for y in range(self.H - 1):
                self.board[y] = self.board[y + 1]
            row = ["#"] * self.W
            row[col] = "."
            self.board[self.H - 1] = row

    def show(self):
        top = self.H
        for y in range(self.H):
            if top == self.H and self.row_filled(y):
                top = y
        for y in range(top, self.H):
            print("|" + "".join(self.board[y]) + "|")
        print("+" + "-" * self.W + "+")

    def stats(self):
        level = 1 + self.removed // 10
        print(f"score {self.score} rows {self.removed} level {level} pieces {self.locked}")
        hs: list[str] = []
        holes = 0
        for x in range(self.W):
            top = self.H
            for y in range(self.H):
                if top == self.H and self.board[y][x] != ".":
                    top = y
            hs.append(str(self.H - top))
            seen = False
            for y in range(self.H):
                if self.board[y][x] != ".":
                    seen = True
                elif seen:
                    holes += 1
        print("heights " + " ".join(hs))
        print(f"holes {holes}")


def main():
    lines = read_lines()
    dims = lines[0].split()
    W = int(dims[0])
    H = int(dims[1])
    board: list[list[str]] = []
    for _ in range(H):
        board.append(["."] * W)
    game = Game(W=W, H=H, board=board)
    n = 0
    for idx in range(1, len(lines)):
        line = lines[idx].strip()
        if line == "":
            continue
        n += 1
        parts = line.split()
        cmd = parts[0]
        if cmd == "drop":
            if game.over:
                continue
            moves = ""
            if len(parts) >= 3:
                moves = parts[2]
            game.drop(parts[1], moves)
            if game.over:
                print(f"game over at command {n}")
        elif cmd == "garbage":
            if game.over:
                continue
            k = int(parts[1])
            col = int(parts[2])
            game.garbage(k, col)
            if game.over:
                print(f"game over at command {n}")
        elif cmd == "show":
            game.show()
        elif cmd == "stats":
            game.stats()
```