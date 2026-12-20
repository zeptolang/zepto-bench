import sys

SHAPES = {
    "I": ["....", "IIII", "....", "...."],
    "O": ["OO", "OO"],
    "T": [".T.", "TTT", "..."],
    "S": [".SS", "SS.", "..."],
    "Z": ["ZZ.", ".ZZ", "..."],
    "J": ["J..", "JJJ", "..."],
    "L": ["..L", "LLL", "..."],
    "B": ["B"],
}
KICKS = [(0, 0), (0, -1), (0, 1), (-1, 0), (0, -2), (0, 2)]


def clockwise(box):
    return ["".join(col) for col in zip(*box[::-1])]


class Game:
    def __init__(self, w, h):
        self.w, self.h = w, h
        self.board = [["."] * w for _ in range(h)]
        self.score = self.rows = self.combo = self.pieces = 0
        self.over = False
        self.held = None

    def legal(self, box, r, c):
        for i, line in enumerate(box):
            for j, ch in enumerate(line):
                if ch != ".":
                    y, x = r + i, c + j
                    if not (0 <= y < self.h and 0 <= x < self.w) or self.board[y][x] != ".":
                        return False
        return True

    def start(self, piece):
        box = SHAPES[piece]
        c = (self.w - len(box)) // 2
        if self.legal(box, 0, c):
            return box, 0, c
        self.over = True
        return None

    def blast(self, r, c):
        n = 0
        for row in self.board[max(0, r - 1):r + 2]:
            for x in range(max(0, c - 1), min(self.w, c + 2)):
                n += row[x] != "."
                row[x] = "."
        self.score += 10 * n * (1 + self.rows // 10)
        self.combo = 0
        self.pieces += 1
        return [f"blast {n}"]

    def drop(self, piece, moves):
        """Returns None if the piece cannot start, else the list of printed lines."""
        start = self.start(piece)
        if not start:
            return None
        box, r, c = start
        exchanged = False
        for m in moves:
            if m == "h":
                if exchanged:
                    continue
                exchanged = True
                piece, self.held = self.held, piece
                if piece is None:
                    return []
                start = self.start(piece)
                if not start:
                    return None
                box, r, c = start
            elif m in "<>":
                d = -1 if m == "<" else 1
                if self.legal(box, r, c + d):
                    c += d
            elif m in "rl":
                nb = box
                for _ in range(1 if m == "r" else 3):
                    nb = clockwise(nb)
                for dr, dc in KICKS:
                    if self.legal(nb, r + dr, c + dc):
                        box, r, c = nb, r + dr, c + dc
                        break
            elif m == "v":
                if not self.legal(box, r + 1, c):
                    break
                r += 1
                self.score += 1
            else:
                while self.legal(box, r + 1, c):
                    r += 1
                    self.score += 2
                break
        else:
            while self.legal(box, r + 1, c):
                r += 1
        if piece == "B":
            return self.blast(r, c)
        for i, line in enumerate(box):
            for j, ch in enumerate(line):
                if ch != ".":
                    self.board[r + i][c + j] = ch
        self.pieces += 1
        left = [row for row in self.board if "." in row]
        k = self.h - len(left)
        if not k:
            self.combo = 0
            return []
        self.board = [["."] * self.w for _ in range(k)] + left
        self.combo += 1
        level = 1 + self.rows // 10
        empty = all(ch == "." for row in self.board for ch in row)
        pts = level * ([0, 100, 300, 500, 800][k] + 50 * (self.combo - 1) + (1000 if empty else 0))
        self.rows += k
        self.score += pts
        return [f"clear {k} combo {self.combo} points {pts}"]

    def garbage(self, k, c):
        for _ in range(k):
            if any(ch != "." for ch in self.board[0]):
                self.over = True
                return
            row = ["#"] * self.w
            row[c] = "."
            self.board = self.board[1:] + [row]

    def show(self):
        top = next((i for i, row in enumerate(self.board) if any(ch != "." for ch in row)), self.h)
        return ["|" + "".join(row) + "|" for row in self.board[top:]] + ["+" + "-" * self.w + "+"]

    def stats(self):
        heights = []
        holes = 0
        for col in zip(*self.board):
            top = next((i for i, ch in enumerate(col) if ch != "."), self.h)
            heights.append(self.h - top)
            holes += col[top:].count(".")
        return [
            f"score {self.score} rows {self.rows} level {1 + self.rows // 10} pieces {self.pieces}",
            "heights " + " ".join(map(str, heights)),
            f"holes {holes}",
            f"held {self.held or '-'}",
        ]


def solve(data: str) -> str:
    lines = data.split("\n")
    g = Game(*map(int, lines[0].split()))
    out = []
    for n, line in enumerate(lines[1:], 1):
        t = line.split()
        if not t:
            continue
        if t[0] == "show":
            out += g.show()
        elif t[0] == "stats":
            out += g.stats()
        elif not g.over:
            if t[0] == "drop":
                out += g.drop(t[1], t[2] if len(t) > 2 else "") or []
            else:
                g.garbage(int(t[1]), int(t[2]))
            if g.over:
                out.append(f"game over at command {n}")
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    sys.stdout.write(solve(sys.stdin.read()))
