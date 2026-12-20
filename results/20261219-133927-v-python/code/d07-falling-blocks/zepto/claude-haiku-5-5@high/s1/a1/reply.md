```zepto
def box_of(name: str) -> list[str]:
    if name == "I":
        return ["....", "IIII", "....", "...."]
    if name == "O":
        return ["OO", "OO"]
    if name == "T":
        return [".T.", "TTT", "..."]
    if name == "S":
        return [".SS", "SS.", "..."]
    if name == "Z":
        return ["ZZ.", ".ZZ", "..."]
    if name == "J":
        return ["J..", "JJJ", "..."]
    return ["..L", "LLL", "..."]

def rotate(box: list[str], cw: bool) -> list[str]:
    n = len(box)
    out: list[str] = []
    for r in range(n):
        row = ""
        for c in range(n):
            if cw:
                row += box[n - 1 - c][r]
            else:
                row += box[c][n - 1 - r]
        out.append(row)
    return out

class Game:
    W: int
    H: int
    board: list[list[str]]
    score: int = 0
    rows: int = 0
    pieces: int = 0
    combo: int = 0
    over: bool = False

    def legal(self, box: list[str], pr: int, pc: int) -> bool:
        n = len(box)
        for i in range(n):
            for j in range(n):
                if box[i][j] != ".":
                    br = pr + i
                    bc = pc + j
                    if br < 0 or br >= self.H or bc < 0 or bc >= self.W:
                        return False
                    if self.board[br][bc] != ".":
                        return False
        return True

    def lock(self, box: list[str], r: int, c: int, gained: int):
        n = len(box)
        for i in range(n):
            for j in range(n):
                if box[i][j] != ".":
                    self.board[r + i][c + j] = box[i][j]
        self.score += gained
        self.pieces += 1
        keep: list[list[str]] = []
        k = 0
        for row in self.board:
            full = True
            for cell in row:
                if cell == ".":
                    full = False
            if full:
                k += 1
            else:
                keep.append(row)
        if k == 0:
            self.combo = 0
            return
        self.combo += 1
        level = 1 + self.rows // 10
        base = 100
        if k == 2:
            base = 300
        if k == 3:
            base = 500
        if k == 4:
            base = 800
        empty = True
        for row in keep:
            for cell in row:
                if cell != ".":
                    empty = False
        extra = 0
        if empty:
            extra = 1000
        pts = level * (base + 50 * (self.combo - 1) + extra)
        self.score += pts
        self.rows += k
        newb: list[list[str]] = []
        for i in range(k):
            fresh: list[str] = []
            for j in range(self.W):
                fresh.append(".")
            newb.append(fresh)
        for row in keep:
            newb.append(row)
        self.board = newb
        print(f"clear {k} combo {self.combo} points {pts}")

    def drop(self, name: str, moves: str) -> bool:
        box = box_of(name)
        n = len(box)
        r = 0
        c = (self.W - n) // 2
        if not self.legal(box, r, c):
            return False
        gained = 0
        locked = False
        dr_list: list[int] = [0, 0, 0, -1, 0, 0]
        dc_list: list[int] = [0, -1, 1, 0, -2, 2]
        for ch in moves:
            if ch == "<":
                if self.legal(box, r, c - 1):
                    c -= 1
            elif ch == ">":
                if self.legal(box, r, c + 1):
                    c += 1
            elif ch == "r" or ch == "l":
                nb = rotate(box, ch == "r")
                for k in range(6):
                    if self.legal(nb, r + dr_list[k], c + dc_list[k]):
                        r += dr_list[k]
                        c += dc_list[k]
                        box = nb
                        break
            elif ch == "v":
                if self.legal(box, r + 1, c):
                    r += 1
                    gained += 1
                else:
                    locked = True
                    break
            elif ch == "!":
                while self.legal(box, r + 1, c):
                    r += 1
                    gained += 2
                locked = True
                break
        if not locked:
            while self.legal(box, r + 1, c):
                r += 1
        self.lock(box, r, c, gained)
        return True

    def garbage(self, k: int, col: int) -> bool:
        for t in range(k):
            for j in range(self.W):
                if self.board[0][j] != ".":
                    return False
            for i in range(self.H - 1):
                self.board[i] = self.board[i + 1]
            row: list[str] = []
            for j in range(self.W):
                row.append("#")
            row[col] = "."
            self.board[self.H - 1] = row
        return True

    def show(self):
        top = self.H
        for i in range(self.H):
            filled = False
            for cell in self.board[i]:
                if cell != ".":
                    filled = True
            if filled and top == self.H:
                top = i
        for i in range(top, self.H):
            line = "|"
            for cell in self.board[i]:
                line += cell
            line += "|"
            print(line)
        print("+" + "-" * self.W + "+")

    def stats(self):
        level = 1 + self.rows // 10
        print(f"score {self.score} rows {self.rows} level {level} pieces {self.pieces}")
        line = "heights"
        holes = 0
        for j in range(self.W):
            h = 0
            seen = False
            for i in range(self.H):
                if self.board[i][j] != ".":
                    if not seen:
                        seen = True
                        h = self.H - i
                elif seen:
                    holes += 1
            line += " " + str(h)
        print(line)
        print(f"holes {holes}")

def main():
    lines = read_lines()
    wh = lines[0].strip().split(" ")
    W = int(wh[0])
    H = int(wh[1])
    board: list[list[str]] = []
    for i in range(H):
        row: list[str] = []
        for j in range(W):
            row.append(".")
        board.append(row)
    g = Game(W, H, board)
    n = 0
    for raw in lines[1:]:
        line = raw.strip()
        if line == "":
            continue
        n += 1
        parts = line.split(" ")
        cmd = parts[0]
        if cmd == "drop":
            if not g.over:
                moves = ""
                if len(parts) >= 3:
                    moves = parts[2]
                if not g.drop(parts[1], moves):
                    g.over = True
                    print(f"game over at command {n}")
        elif cmd == "garbage":
            if not g.over:
                if not g.garbage(int(parts[1]), int(parts[2])):
                    g.over = True
                    print(f"game over at command {n}")
        elif cmd == "show":
            g.show()
        elif cmd == "stats":
            g.stats()
```