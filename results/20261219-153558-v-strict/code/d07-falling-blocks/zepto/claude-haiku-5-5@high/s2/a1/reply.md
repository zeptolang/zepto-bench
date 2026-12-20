```zepto
import sys

class St:
    W: int
    H: int
    grid: list[list[str]]
    score: int
    rows: int
    pieces: int
    combo: int

OFFS: list[tuple[int, int]] = [(0, 0), (0, -1), (0, 1), (-1, 0), (0, -2), (0, 2)]
BONUS: list[int] = [0, 100, 300, 500, 800]

def new_row(w: int, fill: str) -> list[str]:
    res: list[str] = []
    for c in range(w):
        res.append(fill)
    return res

def base_box(letter: str) -> list[str]:
    if letter == "I":
        return ["....", "IIII", "....", "...."]
    if letter == "O":
        return ["OO", "OO"]
    if letter == "T":
        return [".T.", "TTT", "..."]
    if letter == "S":
        return [".SS", "SS.", "..."]
    if letter == "Z":
        return ["ZZ.", ".ZZ", "..."]
    if letter == "J":
        return ["J..", "JJJ", "..."]
    return ["..L", "LLL", "..."]

def rot(box: list[str], cw: bool) -> list[str]:
    n = len(box)
    res: list[str] = []
    for r in range(n):
        s = ""
        for c in range(n):
            if cw:
                s += box[n - 1 - c][r]
            else:
                s += box[c][n - 1 - r]
        res.append(s)
    return res

def legal(g: St, box: list[str], row: int, col: int) -> bool:
    n = len(box)
    for r in range(n):
        for c in range(n):
            if box[r][c] != ".":
                br = row + r
                bc = col + c
                if br < 0 or br >= g.H or bc < 0 or bc >= g.W:
                    return False
                if g.grid[br][bc] != ".":
                    return False
    return True

def lock(g: St, box: list[str], letter: str, row: int, col: int) -> None:
    n = len(box)
    for r in range(n):
        for c in range(n):
            if box[r][c] != ".":
                g.grid[row + r][col + c] = letter
    g.pieces += 1
    W = g.W
    H = g.H
    kept: list[list[str]] = []
    k = 0
    for r in range(H):
        full = True
        for c in range(W):
            if g.grid[r][c] == ".":
                full = False
        if full:
            k += 1
        else:
            kept.append(g.grid[r])
    if k == 0:
        g.combo = 0
        return
    newgrid: list[list[str]] = []
    for i in range(k):
        newgrid.append(new_row(W, "."))
    for rw in kept:
        newgrid.append(rw)
    g.grid = newgrid
    g.combo += 1
    level = 1 + g.rows // 10
    empty_board = True
    for r in range(H):
        for c in range(W):
            if g.grid[r][c] != ".":
                empty_board = False
    e = 1000 if empty_board else 0
    pts = level * (BONUS[k] + 50 * (g.combo - 1) + e)
    g.score += pts
    g.rows += k
    print(f"clear {k} combo {g.combo} points {pts}")

def drop(g: St, letter: str, moves: str) -> bool:
    box = base_box(letter)
    n = len(box)
    row = 0
    col = (g.W - n) // 2
    if not legal(g, box, row, col):
        return False
    locked = False
    for ch in moves:
        if ch == "<":
            if legal(g, box, row, col - 1):
                col -= 1
        elif ch == ">":
            if legal(g, box, row, col + 1):
                col += 1
        elif ch == "r" or ch == "l":
            nb = rot(box, ch == "r")
            for t in OFFS:
                if legal(g, nb, row + t[0], col + t[1]):
                    box = nb
                    row += t[0]
                    col += t[1]
                    break
        elif ch == "v":
            if legal(g, box, row + 1, col):
                row += 1
                g.score += 1
            else:
                locked = True
                break
        elif ch == "!":
            while legal(g, box, row + 1, col):
                row += 1
                g.score += 2
            locked = True
            break
    if not locked:
        while legal(g, box, row + 1, col):
            row += 1
    lock(g, box, letter, row, col)
    return True

def garbage(g: St, K: int, C: int) -> bool:
    for i in range(K):
        for c in range(g.W):
            if g.grid[0][c] != ".":
                return False
        for r in range(g.H - 1):
            g.grid[r] = g.grid[r + 1]
        newrow = new_row(g.W, "#")
        newrow[C] = "."
        g.grid[g.H - 1] = newrow
    return True

def show(g: St) -> None:
    top = -1
    for r in range(g.H):
        if top < 0:
            for c in range(g.W):
                if g.grid[r][c] != ".":
                    top = r
    dashes = ""
    for c in range(g.W):
        dashes += "-"
    if top >= 0:
        for r in range(top, g.H):
            line = "|"
            for c in range(g.W):
                line += g.grid[r][c]
            line += "|"
            print(line)
    print("+" + dashes + "+")

def stats(g: St) -> None:
    print(f"score {g.score} rows {g.rows} level {1 + g.rows // 10} pieces {g.pieces}")
    line = "heights"
    for c in range(g.W):
        h = 0
        for r in range(g.H):
            if g.grid[r][c] != "." and h == 0:
                h = g.H - r
        line += " " + str(h)
    print(line)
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
    head = lines[0].strip().split(" ")
    W = int(head[0])
    H = int(head[1])
    grid: list[list[str]] = []
    for r in range(H):
        grid.append(new_row(W, "."))
    g = St(W=W, H=H, grid=grid, score=0, rows=0, pieces=0, combo=0)
    over = False
    cmd_no = 0
    for raw in lines[1:]:
        line = raw.strip()
        if line == "":
            continue
        cmd_no += 1
        parts = line.split(" ")
        op = parts[0]
        if op == "drop":
            if not over:
                moves = ""
                if len(parts) > 2:
                    moves = parts[2]
                if not drop(g, parts[1], moves):
                    over = True
                    print(f"game over at command {cmd_no}")
        elif op == "garbage":
            if not over:
                if not garbage(g, int(parts[1]), int(parts[2])):
                    over = True
                    print(f"game over at command {cmd_no}")
        elif op == "show":
            show(g)
        elif op == "stats":
            stats(g)

main()
```