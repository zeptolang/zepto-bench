```zepto
def shape(ch: str) -> list[str]:
    if ch == "I":
        return ["....", "IIII", "....", "...."]
    if ch == "O":
        return ["OO", "OO"]
    if ch == "T":
        return [".T.", "TTT", "..."]
    if ch == "S":
        return [".SS", "SS.", "..."]
    if ch == "Z":
        return ["ZZ.", ".ZZ", "..."]
    if ch == "J":
        return ["J..", "JJJ", "..."]
    return ["..L", "LLL", "..."]


def cells_of(rows: list[str]) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for r in range(len(rows)):
        for c in range(len(rows[r])):
            if rows[r][c] != ".":
                out.append((r, c))
    return out


def rotate(cells: list[tuple[int, int]], n: int, cw: bool) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for rc in cells:
        r = rc[0]
        c = rc[1]
        if cw:
            out.append((c, n - 1 - r))
        else:
            out.append((n - 1 - c, r))
    return out


def row_filled(row: list[str]) -> bool:
    for x in row:
        if x != ".":
            return True
    return False


class Game:
    W: int
    H: int
    board: list[list[str]]
    score: int = 0
    removed: int = 0
    combo: int = 0
    pieces: int = 0
    over: bool = False

    def legal(self, cells: list[tuple[int, int]], row: int, col: int) -> bool:
        for rc in cells:
            r = row + rc[0]
            c = col + rc[1]
            if r < 0 or r >= self.H or c < 0 or c >= self.W:
                return False
            if self.board[r][c] != ".":
                return False
        return True

    def lock(self, ch: str, cells: list[tuple[int, int]], row: int, col: int):
        for rc in cells:
            self.board[row + rc[0]][col + rc[1]] = ch
        self.pieces += 1
        kept: list[list[str]] = []
        k = 0
        for r in range(self.H):
            full = True
            for x in self.board[r]:
                if x == ".":
                    full = False
            if full:
                k += 1
            else:
                kept.append(self.board[r])
        if k == 0:
            self.combo = 0
            return
        nb: list[list[str]] = []
        for _ in range(k):
            nb.append(["." for _ in range(self.W)])
        for row2 in kept:
            nb.append(row2)
        self.board = nb
        empty = True
        for rowx in self.board:
            for x in rowx:
                if x != ".":
                    empty = False
        level = 1 + self.removed // 10
        self.removed += k
        self.combo += 1
        B = [0, 100, 300, 500, 800][k]
        E = 0
        if empty:
            E = 1000
        pts = level * (B + 50 * (self.combo - 1) + E)
        self.score += pts
        print(f"clear {k} combo {self.combo} points {pts}")

    def drop(self, ch: str, moves: str, cmd: int):
        rows = shape(ch)
        n = len(rows)
        cells = cells_of(rows)
        row = 0
        col = (self.W - n) // 2
        if not self.legal(cells, row, col):
            self.over = True
            print(f"game over at command {cmd}")
            return
        locked = False
        for mv in moves:
            if mv == "<":
                if self.legal(cells, row, col - 1):
                    col -= 1
            elif mv == ">":
                if self.legal(cells, row, col + 1):
                    col += 1
            elif mv == "r" or mv == "l":
                nc = rotate(cells, n, mv == "r")
                for off in [(0, 0), (0, -1), (0, 1), (-1, 0), (0, -2), (0, 2)]:
                    if self.legal(nc, row + off[0], col + off[1]):
                        cells = nc
                        row += off[0]
                        col += off[1]
                        break
            elif mv == "v":
                if self.legal(cells, row + 1, col):
                    row += 1
                    self.score += 1
                else:
                    self.lock(ch, cells, row, col)
                    locked = True
                    break
            elif mv == "!":
                while self.legal(cells, row + 1, col):
                    row += 1
                    self.score += 2
                self.lock(ch, cells, row, col)
                locked = True
                break
        if not locked:
            while self.legal(cells, row + 1, col):
                row += 1
            self.lock(ch, cells, row, col)

    def garbage(self, K: int, C: int, cmd: int):
        for _ in range(K):
            if row_filled(self.board[0]):
                self.over = True
                print(f"game over at command {cmd}")
                return
            nb = self.board[1:]
            gr: list[str] = []
            for c in range(self.W):
                if c == C:
                    gr.append(".")
                else:
                    gr.append("#")
            nb.append(gr)
            self.board = nb

    def show(self):
        top = self.H
        for r in range(self.H):
            if top == self.H and row_filled(self.board[r]):
                top = r
        for r in range(top, self.H):
            print("|" + "".join(self.board[r]) + "|")
        print("+" + "-" * self.W + "+")

    def stats(self):
        level = 1 + self.removed // 10
        print(f"score {self.score} rows {self.removed} level {level} pieces {self.pieces}")
        hs: list[str] = []
        for c in range(self.W):
            h = 0
            for r in range(self.H):
                if self.board[r][c] != "." and h == 0:
                    h = self.H - r
            hs.append(str(h))
        print("heights " + " ".join(hs))
        holes = 0
        for c in range(self.W):
            seen = False
            for r in range(self.H):
                if self.board[r][c] != ".":
                    seen = True
                elif seen:
                    holes += 1
        print(f"holes {holes}")


def main():
    first = read_line()
    dims = first!.strip().split()
    W = int(dims[0])
    H = int(dims[1])
    board: list[list[str]] = []
    for _ in range(H):
        board.append(["." for _ in range(W)])
    g = Game(W, H, board)
    cmd = 0
    line = read_line()
    while line is not None:
        t = line.strip()
        if t != "":
            cmd += 1
            tok = t.split()
            op = tok[0]
            if op == "drop":
                if not g.over:
                    moves = ""
                    if len(tok) > 2:
                        moves = tok[2]
                    g.drop(tok[1], moves, cmd)
            elif op == "garbage":
                if not g.over:
                    g.garbage(int(tok[1]), int(tok[2]), cmd)
            elif op == "show":
                g.show()
            elif op == "stats":
                g.stats()
        line = read_line()


main()
```