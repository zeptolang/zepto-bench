```zepto
def shape(p: str) -> list[str]:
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

def grid_of(rows: list[str]) -> list[list[str]]:
    g: list[list[str]] = []
    for s in rows:
        row: list[str] = []
        for ch in s:
            row.append(ch)
        g.append(row)
    return g

def rot_cw(g: list[list[str]], n: int) -> list[list[str]]:
    res: list[list[str]] = []
    for r in range(n):
        row: list[str] = []
        for c in range(n):
            row.append(g[n - 1 - c][r])
        res.append(row)
    return res

def rot_ccw(g: list[list[str]], n: int) -> list[list[str]]:
    res: list[list[str]] = []
    for r in range(n):
        row: list[str] = []
        for c in range(n):
            row.append(g[c][n - 1 - r])
        res.append(row)
    return res

def empty_row(w: int) -> list[str]:
    row: list[str] = []
    for x in range(w):
        row.append(".")
    return row

class Game:
    W: int
    H: int
    board: list[list[str]] = []
    score: int = 0
    removed: int = 0
    combo: int = 0
    locked: int = 0
    over: bool = False

    def legal(self, g: list[list[str]], n: int, R: int, C: int) -> bool:
        for r in range(n):
            for c in range(n):
                if g[r][c] != ".":
                    y = R + r
                    x = C + c
                    if y < 0 or y >= self.H or x < 0 or x >= self.W:
                        return False
                    if self.board[y][x] != ".":
                        return False
        return True

    def lock(self, g: list[list[str]], n: int, R: int, C: int, p: str):
        for r in range(n):
            for c in range(n):
                if g[r][c] != ".":
                    self.board[R + r][C + c] = p
        self.locked += 1
        keep: list[list[str]] = []
        k = 0
        for y in range(self.H):
            full = True
            for x in range(self.W):
                if self.board[y][x] == ".":
                    full = False
            if full:
                k += 1
            else:
                keep.append(self.board[y])
        nb: list[list[str]] = []
        for i in range(k):
            nb.append(empty_row(self.W))
        for row in keep:
            nb.append(row)
        self.board = nb
        level = 1 + self.removed // 10
        self.removed += k
        if k == 0:
            self.combo = 0
        else:
            self.combo += 1
            board_empty = True
            for y in range(self.H):
                for x in range(self.W):
                    if self.board[y][x] != ".":
                        board_empty = False
            B = 800
            if k == 1:
                B = 100
            elif k == 2:
                B = 300
            elif k == 3:
                B = 500
            E = 0
            if board_empty:
                E = 1000
            pts = level * (B + 50 * (self.combo - 1) + E)
            self.score += pts
            print("clear " + str(k) + " combo " + str(self.combo) + " points " + str(pts))

    def drop(self, p: str, moves: str, cmd_no: int):
        if self.over:
            return
        g = grid_of(shape(p))
        n = len(g)
        R = 0
        C = (self.W - n) // 2
        if not self.legal(g, n, R, C):
            self.over = True
            print("game over at command " + str(cmd_no))
            return
        locked = False
        for ch in moves:
            if ch == "<":
                if self.legal(g, n, R, C - 1):
                    C -= 1
            elif ch == ">":
                if self.legal(g, n, R, C + 1):
                    C += 1
            elif ch == "r" or ch == "l":
                if ch == "r":
                    ng = rot_cw(g, n)
                else:
                    ng = rot_ccw(g, n)
                drs = [0, 0, 0, -1, 0, 0]
                dcs = [0, -1, 1, 0, -2, 2]
                for k in range(6):
                    if self.legal(ng, n, R + drs[k], C + dcs[k]):
                        g = ng
                        R += drs[k]
                        C += dcs[k]
                        break
            elif ch == "v":
                if self.legal(g, n, R + 1, C):
                    R += 1
                    self.score += 1
                else:
                    locked = True
                    break
            elif ch == "!":
                while self.legal(g, n, R + 1, C):
                    R += 1
                    self.score += 2
                locked = True
                break
        if not locked:
            while self.legal(g, n, R + 1, C):
                R += 1
        self.lock(g, n, R, C, p)

    def garbage(self, K: int, C: int, cmd_no: int):
        if self.over:
            return
        for t in range(K):
            for x in range(self.W):
                if self.board[0][x] != ".":
                    self.over = True
                    print("game over at command " + str(cmd_no))
                    return
            for y in range(self.H - 1):
                self.board[y] = self.board[y + 1]
            row: list[str] = []
            for x in range(self.W):
                if x == C:
                    row.append(".")
                else:
                    row.append("#")
            self.board[self.H - 1] = row

    def show(self):
        top = self.H
        for y in range(self.H):
            if top == self.H:
                for x in range(self.W):
                    if self.board[y][x] != ".":
                        top = y
        for y in range(top, self.H):
            s = "|"
            for x in range(self.W):
                s += self.board[y][x]
            s += "|"
            print(s)
        dash = "+"
        for x in range(self.W):
            dash += "-"
        dash += "+"
        print(dash)

    def stats(self):
        print("score " + str(self.score) + " rows " + str(self.removed) + " level " + str(1 + self.removed // 10) + " pieces " + str(self.locked))
        s = "heights"
        for x in range(self.W):
            h = 0
            for y in range(self.H):
                if h == 0 and self.board[y][x] != ".":
                    h = self.H - y
            s += " " + str(h)
        print(s)
        holes = 0
        for x in range(self.W):
            seen = False
            for y in range(self.H):
                if self.board[y][x] != ".":
                    seen = True
                elif seen:
                    holes += 1
        print("holes " + str(holes))

def main():
    lines = read_lines()
    first = lines[0].strip().split(" ")
    W = int(first[0])
    H = int(first[1])
    game = Game(W, H)
    for y in range(H):
        game.board.append(empty_row(W))
    cmd = 0
    for raw in lines[1:]:
        line = raw.strip()
        if line == "":
            continue
        cmd += 1
        t = line.split(" ")
        if t[0] == "drop":
            moves = ""
            if len(t) > 2:
                moves = t[2]
            game.drop(t[1], moves, cmd)
        elif t[0] == "garbage":
            game.garbage(int(t[1]), int(t[2]), cmd)
        elif t[0] == "show":
            game.show()
        else:
            game.stats()
```