```zepto
import sys


class Game:
    W: int
    H: int
    grid: list[list[str]]
    score: int
    removed: int
    combo: int
    locked: int
    over: bool


PIECES: dict[str, list[str]] = {
    "I": ["....", "IIII", "....", "...."],
    "O": ["OO", "OO"],
    "T": [".T.", "TTT", "..."],
    "S": [".SS", "SS.", "..."],
    "Z": ["ZZ.", ".ZZ", "..."],
    "J": ["J..", "JJJ", "..."],
    "L": ["..L", "LLL", "..."],
}

DR: list[int] = [0, 0, 0, -1, 0, 0]
DC: list[int] = [0, -1, 1, 0, -2, 2]


def make_row(w: int, ch: str) -> list[str]:
    res: list[str] = []
    for i in range(w):
        res.append(ch)
    return res


def row_has_filled(row: list[str]) -> bool:
    for ch in row:
        if ch != ".":
            return True
    return False


def row_full(row: list[str]) -> bool:
    for ch in row:
        if ch == ".":
            return False
    return True


def board_empty(g: Game) -> bool:
    for r in range(g.H):
        if row_has_filled(g.grid[r]):
            return False
    return True


def legal(g: Game, box: list[str], row: int, col: int) -> bool:
    n = len(box)
    for i in range(n):
        for j in range(n):
            if box[i][j] != ".":
                rr = row + i
                cc = col + j
                if rr < 0 or rr >= g.H or cc < 0 or cc >= g.W:
                    return False
                if g.grid[rr][cc] != ".":
                    return False
    return True


def rotate(box: list[str], cw: bool) -> list[str]:
    n = len(box)
    res: list[str] = []
    for i in range(n):
        s = ""
        for j in range(n):
            if cw:
                s += box[n - 1 - j][i]
            else:
                s += box[j][n - 1 - i]
        res.append(s)
    return res


def lock(g: Game, box: list[str], row: int, col: int, letter: str) -> None:
    n = len(box)
    for i in range(n):
        for j in range(n):
            if box[i][j] != ".":
                g.grid[row + i][col + j] = letter
    kept: list[list[str]] = []
    k = 0
    for r in range(g.H):
        if row_full(g.grid[r]):
            k += 1
        else:
            kept.append(g.grid[r])
    g.locked += 1
    if k == 0:
        g.combo = 0
    else:
        g.combo += 1
        lvl = 1 + g.removed // 10
        g.removed += k
        newg: list[list[str]] = []
        for t in range(k):
            newg.append(make_row(g.W, "."))
        for rr in kept:
            newg.append(rr)
        g.grid = newg
        b = 800
        if k == 1:
            b = 100
        elif k == 2:
            b = 300
        elif k == 3:
            b = 500
        e = 0
        if board_empty(g):
            e = 1000
        c = g.combo
        pts = lvl * (b + 50 * (c - 1) + e)
        g.score += pts
        print(f"clear {k} combo {c} points {pts}")


def drop(g: Game, letter: str, moves: str, cmd_no: int) -> None:
    if g.over:
        return
    box = PIECES[letter]
    n = len(box)
    row = 0
    col = (g.W - n) // 2
    if not legal(g, box, row, col):
        g.over = True
        print(f"game over at command {cmd_no}")
        return
    for ch in moves:
        if ch == "<":
            if legal(g, box, row, col - 1):
                col -= 1
        elif ch == ">":
            if legal(g, box, row, col + 1):
                col += 1
        elif ch == "r" or ch == "l":
            nb = rotate(box, ch == "r")
            for k in range(6):
                if legal(g, nb, row + DR[k], col + DC[k]):
                    box = nb
                    row += DR[k]
                    col += DC[k]
                    break
        elif ch == "v":
            if legal(g, box, row + 1, col):
                row += 1
                g.score += 1
            else:
                break
        elif ch == "!":
            while legal(g, box, row + 1, col):
                row += 1
                g.score += 2
            break
    while legal(g, box, row + 1, col):
        row += 1
    lock(g, box, row, col, letter)


def garbage(g: Game, k: int, c: int, cmd_no: int) -> None:
    if g.over:
        return
    for t in range(k):
        if row_has_filled(g.grid[0]):
            g.over = True
            print(f"game over at command {cmd_no}")
            return
        for r in range(g.H - 1):
            g.grid[r] = g.grid[r + 1]
        bottom: list[str] = []
        for j in range(g.W):
            if j == c:
                bottom.append(".")
            else:
                bottom.append("#")
        g.grid[g.H - 1] = bottom


def show(g: Game) -> None:
    top = -1
    for r in range(g.H):
        if row_has_filled(g.grid[r]):
            top = r
            break
    if top >= 0:
        for r in range(top, g.H):
            print("|" + "".join(g.grid[r]) + "|")
    print("+" + "-" * g.W + "+")


def stats(g: Game) -> None:
    lvl = 1 + g.removed // 10
    print(f"score {g.score} rows {g.removed} level {lvl} pieces {g.locked}")
    hs: list[str] = []
    for c in range(g.W):
        h = 0
        for r in range(g.H):
            if g.grid[r][c] != ".":
                h = g.H - r
                break
        hs.append(str(h))
    print("heights " + " ".join(hs))
    holes = 0
    for c in range(g.W):
        seen = False
        for r in range(g.H):
            if g.grid[r][c] != ".":
                seen = True
            elif seen:
                holes += 1
    print(f"holes {holes}")


def main() -> None:
    lines = sys.stdin.read().splitlines()
    head = lines[0].split()
    W = int(head[0])
    H = int(head[1])
    grid: list[list[str]] = []
    for r in range(H):
        grid.append(make_row(W, "."))
    g = Game(W, H, grid, 0, 0, 0, 0, False)
    cmd_no = 0
    for idx in range(1, len(lines)):
        line = lines[idx].strip()
        if line == "":
            continue
        cmd_no += 1
        parts = line.split()
        op = parts[0]
        if op == "drop":
            letter = parts[1]
            moves = ""
            if len(parts) > 2:
                moves = parts[2]
            drop(g, letter, moves, cmd_no)
        elif op == "garbage":
            kk = int(parts[1])
            cc = int(parts[2])
            garbage(g, kk, cc, cmd_no)
        elif op == "show":
            show(g)
        elif op == "stats":
            stats(g)


main()
```