```zepto
def shape_of(p: int) -> str:
    if p == 0:
        return "....XXXX........"
    if p == 1:
        return "XXXX"
    if p == 2:
        return ".X.XXX..."
    if p == 3:
        return ".XXXX...."
    if p == 4:
        return "XX..XX..."
    if p == 5:
        return "X..XXX..."
    return "..XXXX..."


def size_of(p: int) -> int:
    if p == 0:
        return 4
    if p == 1:
        return 2
    return 3


def letter_of(p: int) -> str:
    letters = "IOTSZJL"
    return letters[p]


def index_of(name: str) -> int:
    letters = "IOTSZJL"
    for i in range(7):
        if letters[i] == name:
            return i
    return 0


def rot_cw(s: str, n: int) -> str:
    out = ""
    for i in range(n):
        for j in range(n):
            out += s[(n - 1 - j) * n + i]
    return out


def rot_ccw(s: str, n: int) -> str:
    out = ""
    for i in range(n):
        for j in range(n):
            out += s[j * n + (n - 1 - i)]
    return out


def empty_row(w: int) -> list[str]:
    row: list[str] = []
    for c in range(w):
        row.append(".")
    return row


def garbage_row(w: int, gap: int) -> list[str]:
    row: list[str] = []
    for c in range(w):
        if c == gap:
            row.append(".")
        else:
            row.append("#")
    return row


class Game:
    W: int
    H: int
    board: list[list[str]] = []
    score: int = 0
    rows_removed: int = 0
    combo: int = 0
    pieces: int = 0
    over: bool = False

    def make_board(self):
        for r in range(self.H):
            self.board.append(empty_row(self.W))

    def legal(self, s: str, n: int, row: int, col: int) -> bool:
        for r in range(n):
            for c in range(n):
                if s[r * n + c] != ".":
                    br = row + r
                    bc = col + c
                    if br < 0 or br >= self.H or bc < 0 or bc >= self.W:
                        return False
                    if self.board[br][bc] != ".":
                        return False
        return True

    def lock(self, s: str, n: int, row: int, col: int, letter: str):
        for r in range(n):
            for c in range(n):
                if s[r * n + c] != ".":
                    self.board[row + r][col + c] = letter
        is_full: list[bool] = []
        k = 0
        for r in range(self.H):
            full_row = True
            for c in range(self.W):
                if self.board[r][c] == ".":
                    full_row = False
            is_full.append(full_row)
            if full_row:
                k += 1
        if k == 0:
            self.combo = 0
        else:
            self.combo += 1
            level = 1 + self.rows_removed // 10
            base = 800
            if k == 1:
                base = 100
            elif k == 2:
                base = 300
            elif k == 3:
                base = 500
            newb: list[list[str]] = []
            for r in range(k):
                newb.append(empty_row(self.W))
            for r in range(self.H):
                if not is_full[r]:
                    newb.append(self.board[r])
            self.board = newb
            all_empty = True
            for r in range(self.H):
                for c in range(self.W):
                    if self.board[r][c] != ".":
                        all_empty = False
            e = 0
            if all_empty:
                e = 1000
            pts = level * (base + 50 * (self.combo - 1) + e)
            self.score += pts
            print(f"clear {k} combo {self.combo} points {pts}")
        self.rows_removed += k
        self.pieces += 1

    def drop(self, p: int, moves: str):
        if self.over:
            return
        s = shape_of(p)
        n = size_of(p)
        letter = letter_of(p)
        row = 0
        col = (self.W - n) // 2
        if not self.legal(s, n, row, col):
            self.over = True
            return
        locked = False
        for ch in moves:
            if ch == "<":
                if self.legal(s, n, row, col - 1):
                    col -= 1
            elif ch == ">":
                if self.legal(s, n, row, col + 1):
                    col += 1
            elif ch == "r" or ch == "l":
                ns = ""
                if ch == "r":
                    ns = rot_cw(s, n)
                else:
                    ns = rot_ccw(s, n)
                drs: list[int] = [0, 0, 0, -1, 0, 0]
                dcs: list[int] = [0, -1, 1, 0, -2, 2]
                rotated = False
                for i in range(6):
                    if not rotated:
                        nr = row + drs[i]
                        nc = col + dcs[i]
                        if self.legal(ns, n, nr, nc):
                            s = ns
                            row = nr
                            col = nc
                            rotated = True
            elif ch == "v":
                if self.legal(s, n, row + 1, col):
                    row += 1
                    self.score += 1
                else:
                    locked = True
                    break
            elif ch == "!":
                while self.legal(s, n, row + 1, col):
                    row += 1
                    self.score += 2
                locked = True
                break
        if not locked:
            while self.legal(s, n, row + 1, col):
                row += 1
        self.lock(s, n, row, col, letter)

    def garbage(self, k: int, c: int):
        if self.over:
            return
        for i in range(k):
            for j in range(self.W):
                if self.board[0][j] != ".":
                    self.over = True
                    return
            for r in range(self.H - 1):
                self.board[r] = self.board[r + 1]
            self.board[self.H - 1] = garbage_row(self.W, c)

    def row_filled(self, r: int) -> bool:
        for c in range(self.W):
            if self.board[r][c] != ".":
                return True
        return False

    def show(self):
        top = self.H
        for r in range(self.H):
            if top == self.H and self.row_filled(r):
                top = r
        for r in range(top, self.H):
            line = "|"
            for c in range(self.W):
                line += self.board[r][c]
            line += "|"
            print(line)
        print("+" + "-" * self.W + "+")

    def stats(self):
        level = 1 + self.rows_removed // 10
        print(f"score {self.score} rows {self.rows_removed} level {level} pieces {self.pieces}")
        hs = ""
        holes = 0
        for c in range(self.W):
            top = self.H
            for r in range(self.H):
                if top == self.H and self.board[r][c] != ".":
                    top = r
            h = self.H - top
            if c > 0:
                hs += " "
            hs += str(h)
            seen = False
            for r in range(self.H):
                if self.board[r][c] != ".":
                    seen = True
                elif seen:
                    holes += 1
        print("heights " + hs)
        print(f"holes {holes}")


def main():
    lines = read_lines()
    first = lines[0].strip().split(" ")
    W = int(first[0])
    H = int(first[1])
    g = Game(W=W, H=H)
    g.make_board()
    cnum = 0
    for i in range(1, len(lines)):
        line = lines[i].strip()
        if line == "":
            continue
        cnum += 1
        parts = line.split(" ")
        cmd = parts[0]
        before = g.over
        if cmd == "drop":
            if not g.over:
                p = index_of(parts[1])
                moves = ""
                if len(parts) > 2:
                    moves = parts[2]
                g.drop(p, moves)
        elif cmd == "garbage":
            g.garbage(int(parts[1]), int(parts[2]))
        elif cmd == "show":
            g.show()
        elif cmd == "stats":
            g.stats()
        if g.over and not before:
            print(f"game over at command {cnum}")
```