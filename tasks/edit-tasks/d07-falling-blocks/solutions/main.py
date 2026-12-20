# Second solution, written from the statement only. The board is a dict of filled cells; pieces are coordinate lists.
import sys

BOX = {"I": 4, "O": 2, "B": 1}
CELLS = {
    "B": [(0, 0)],
    "I": [(1, 0), (1, 1), (1, 2), (1, 3)],
    "O": [(0, 0), (0, 1), (1, 0), (1, 1)],
    "T": [(0, 1), (1, 0), (1, 1), (1, 2)],
    "S": [(0, 1), (0, 2), (1, 0), (1, 1)],
    "Z": [(0, 0), (0, 1), (1, 1), (1, 2)],
    "J": [(0, 0), (1, 0), (1, 1), (1, 2)],
    "L": [(0, 2), (1, 0), (1, 1), (1, 2)],
}


def main():
    lines = sys.stdin.read().splitlines()
    W, H = map(int, lines[0].split())
    board = {}
    score = rows = combo = pieces = 0
    over = announced = False
    pocket = ""

    def ok(cells, r, c):
        return all(0 <= r + y < H and 0 <= c + x < W and (r + y, c + x) not in board for y, x in cells)

    for number, line in enumerate(lines[1:], 1):
        cmd, *args = line.split()
        if cmd == "show":
            first = min([y for y, _ in board], default=H)
            for y in range(first, H):
                print("|" + "".join(board.get((y, x), ".") for x in range(W)) + "|")
            print("+" + "-" * W + "+")
        elif cmd == "stats":
            print(f"score {score} rows {rows} level {1 + rows // 10} pieces {pieces}")
            tops = [min([y for y in range(H) if (y, x) in board], default=H) for x in range(W)]
            print("heights", *[H - t for t in tops])
            print("holes", sum((y, x) not in board for x in range(W) for y in range(tops[x], H)))
            print("held", pocket or "-")
        elif over:
            continue
        elif cmd == "garbage":
            for _ in range(int(args[0])):
                if any(y == 0 for y, _ in board):
                    over = True
                    break
                board = {(y - 1, x): ch for (y, x), ch in board.items()}
                for x in range(W):
                    if x != int(args[1]):
                        board[H - 1, x] = "#"
        else:
            p = args[0]
            n = BOX.get(p, 3)
            cells = CELLS[p]
            r, c = 0, (W - n) // 2
            if not ok(cells, r, c):
                over = True
            else:
                locked = False
                swaps = 0
                for m in args[1] if len(args) > 1 else "":
                    if m == "h":
                        swaps += 1
                        if swaps == 1:
                            p, pocket = pocket, p
                            if not p:
                                break
                            n, cells = BOX.get(p, 3), CELLS[p]
                            r, c = 0, (W - n) // 2
                            if not ok(cells, r, c):
                                over = True
                                break
                    elif m == "<" and ok(cells, r, c - 1):
                        c -= 1
                    elif m == ">" and ok(cells, r, c + 1):
                        c += 1
                    elif m in "rl":
                        turned = [(x, n - 1 - y) if m == "r" else (n - 1 - x, y) for y, x in cells]
                        for dy, dx in ((0, 0), (0, -1), (0, 1), (-1, 0), (0, -2), (0, 2)):
                            if ok(turned, r + dy, c + dx):
                                cells, r, c = turned, r + dy, c + dx
                                break
                    elif m == "v":
                        if ok(cells, r + 1, c):
                            r += 1
                            score += 1
                        else:
                            locked = True
                    elif m == "!":
                        while ok(cells, r + 1, c):
                            r += 1
                            score += 2
                        locked = True
                    if locked:
                        break
                if over or not p:
                    if over:
                        print(f"game over at command {number}")
                        announced = True
                    continue
                while not locked and ok(cells, r + 1, c):
                    r += 1
                pieces += 1
                if p == "B":
                    hit = [k for k in board if abs(k[0] - r) < 2 and abs(k[1] - c) < 2]
                    for k in hit:
                        del board[k]
                    print("blast", len(hit))
                    score += len(hit) * 10 * (rows // 10 + 1)
                    combo = 0
                    continue
                for y, x in cells:
                    board[r + y, c + x] = p
                full = [y for y in range(H) if all((y, x) in board for x in range(W))]
                if not full:
                    combo = 0
                else:
                    board = {(y + sum(f > y for f in full), x): ch for (y, x), ch in board.items() if y not in full}
                    combo += 1
                    k = len(full)
                    pts = (1 + rows // 10) * ({1: 100, 2: 300, 3: 500, 4: 800}[k] + 50 * (combo - 1) + (0 if board else 1000))
                    rows += k
                    score += pts
                    print(f"clear {k} combo {combo} points {pts}")
        if over and not announced:
            print(f"game over at command {number}")
            announced = True


main()
