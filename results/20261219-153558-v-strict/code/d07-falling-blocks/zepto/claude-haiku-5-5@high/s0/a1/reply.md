```zepto
import sys

class Game:
    w: int
    h: int
    board: list[list[str]]
    score: int
    rows: int
    combo: int
    pieces: int
    over: bool

BOXES: dict[str, list[str]] = {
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
BONUS: list[int] = [0, 100, 300, 500, 800]

def rotate_cw(box: list[str], n: int) -> list[str]:
    res: list[str] = []
    for r in range(n):
        line = ""
        for c in range(n):
            line += box[n - 1 - c][r]
        res.append(line)
    return res

def rotate_ccw(box: list[str], n: int) -> list[str]:
    res: list[str] = []
    for r in range(n):
        line = ""
        for c in range(n):
            line += box[c][n - 1 - r]
        res.append(line)
    return res

def legal(g: Game, box: list[str], n: int, pr: int, pc: int) -> bool:
    for r in range(n):
        for c in range(n):
            if box[r][c] != ".":
                br = pr + r
                bc = pc + c
                if br < 0 or br >= g.h or bc < 0 or bc >= g.w:
                    return False
                if g.board[br][bc] != ".":
                    return False
    return True

def empty_row(w: int) -> list[str]:
    res: list[str] = []
    for _ in range(w):
        res.append(".")
    return res

def row_full(line: list[str]) -> bool:
    for ch in line:
        if ch == ".":
            return False
    return True

def row_empty(line: list[str]) -> bool:
    for ch in line:
        if ch != ".":
            return False
    return True

def lock(g: Game, box: list[str], n: int, pr: int, pc: int) -> None:
    for r in range(n):
        for c in range(n):
            if box[r][c] != ".":
                g.board[pr + r][pc + c] = box[r][c]
    kept: list[list[str]] = []
    k = 0
    for line in g.board:
        if row_full(line):
            k += 1
        else:
            kept.append(line)
    g.pieces += 1
    if k == 0:
        g.combo = 0
        return
    g.combo += 1
    level = 1 + g.rows // 10
    new_board: list[list[str]] = []
    for _ in range(k):
        new_board.append(empty_row(g.w))
    for line in kept:
        new_board.append(line)
    g.board = new_board
    empty_all = True
    for line in new_board:
        if not row_empty(line):
            empty_all = False
    e = 0
    if empty_all:
        e = 1000
    pts = level * (BONUS[k] + 50 * (g.combo - 1) + e)
    g.score += pts
    print(f"clear {k} combo {g.combo} points {pts}")
    g.rows += k

def drop(g: Game, letter: str, moves: str) -> bool:
    box = BOXES[letter]
    n = len(box)
    row = 0
    col = (g.w - n) // 2
    if not legal(g, box, n, row, col):
        return True
    for ch in moves:
        if ch == "<":
            if legal(g, box, n, row, col - 1):
                col -= 1
        elif ch == ">":
            if legal(g, box, n, row, col + 1):
                col += 1
        elif ch == "r" or ch == "l":
            nb = box
            if ch == "r":
                nb = rotate_cw(box, n)
            else:
                nb = rotate_ccw(box, n)
            for k in range(6):
                if legal(g, nb, n, row + DR[k], col + DC[k]):
                    box = nb
                    row += DR[k]
                    col += DC[k]
                    break
        elif ch == "v":
            if legal(g, box, n, row + 1, col):
                row += 1
                g.score += 1
            else:
                break
        elif ch == "!":
            while legal(g, box, n, row + 1, col):
                row += 1
                g.score += 2
            break
    while legal(g, box, n, row + 1, col):
        row += 1
    lock(g, box, n, row, col)
    return False

def garbage(g: Game, k: int, c: int) -> bool:
    for _ in range(k):
        if not row_empty(g.board[0]):
            return True
        g.board.pop(0)
        newrow: list[str] = []
        for j in range(g.w):
            if j == c:
                newrow.append(".")
            else:
                newrow.append("#")
        g.board.append(newrow)
    return False

def show(g: Game) -> None:
    top = -1
    for r in range(g.h):
        if not row_empty(g.board[r]):
            top = r
            break
    if top >= 0:
        for r in range(top, g.h):
            print("|" + "".join(g.board[r]) + "|")
    print("+" + "-" * g.w + "+")

def stats(g: Game) -> None:
    print(f"score {g.score} rows {g.rows} level {1 + g.rows // 10} pieces {g.pieces}")
    hs: list[str] = []
    for c in range(g.w):
        hh = 0
        for r in range(g.h):
            if g.board[r][c] != ".":
                hh = g.h - r
                break
        hs.append(str(hh))
    print("heights " + " ".join(hs))
    holes = 0
    for c in range(g.w):
        seen = False
        for r in range(g.h):
            if g.board[r][c] != ".":
                seen = True
            elif seen:
                holes += 1
    print(f"holes {holes}")

def main() -> None:
    lines = sys.stdin.read().splitlines()
    first = lines[0].split()
    w = int(first[0])
    h = int(first[1])
    board: list[list[str]] = []
    for _ in range(h):
        board.append(empty_row(w))
    g = Game(w=w, h=h, board=board, score=0, rows=0, combo=0, pieces=0, over=False)
    cmd = 0
    for line in lines[1:]:
        parts = line.split()
        if len(parts) == 0:
            continue
        cmd += 1
        op = parts[0]
        if op == "drop":
            if g.over:
                continue
            letter = parts[1]
            moves = ""
            if len(parts) > 2:
                moves = parts[2]
            if drop(g, letter, moves):
                g.over = True
                print(f"game over at command {cmd}")
        elif op == "garbage":
            if g.over:
                continue
            gk = int(parts[1])
            gc = int(parts[2])
            if garbage(g, gk, gc):
                g.over = True
                print(f"game over at command {cmd}")
        elif op == "show":
            show(g)
        elif op == "stats":
            stats(g)

main()
```