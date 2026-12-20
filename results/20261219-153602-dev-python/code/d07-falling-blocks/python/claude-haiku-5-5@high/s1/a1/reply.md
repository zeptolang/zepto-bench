```python
import sys

def main():
    data = sys.stdin.read().split('\n')
    W, H = map(int, data[0].split())
    shapes = {
        'I': ["....", "IIII", "....", "...."],
        'O': ["OO", "OO"],
        'T': [".T.", "TTT", "..."],
        'S': [".SS", "SS.", "..."],
        'Z': ["ZZ.", ".ZZ", "..."],
        'J': ["J..", "JJJ", "..."],
        'L': ["..L", "LLL", "..."],
    }
    board = [['.'] * W for _ in range(H)]
    state = {'score': 0, 'rows': 0, 'pieces': 0, 'combo': 0}
    over = False
    out = []

    def cells_of(grid):
        n = len(grid)
        return [(r, c) for r in range(n) for c in range(n) if grid[r][c] != '.']

    def legal(cells, row, col):
        for dr, dc in cells:
            r = row + dr
            c = col + dc
            if r < 0 or r >= H or c < 0 or c >= W or board[r][c] != '.':
                return False
        return True

    def rot(grid, cw):
        n = len(grid)
        if cw:
            return [''.join(grid[n - 1 - c][r] for c in range(n)) for r in range(n)]
        else:
            return [''.join(grid[c][n - 1 - r] for c in range(n)) for r in range(n)]

    def lock(letter, cells, row, col):
        nonlocal board
        for dr, dc in cells:
            board[row + dr][col + dc] = letter
        kept = [r for r in board if any(x == '.' for x in r)]
        k = H - len(kept)
        state['pieces'] += 1
        if k == 0:
            state['combo'] = 0
        else:
            state['combo'] += 1
            board = [['.'] * W for _ in range(k)] + kept
            level = 1 + state['rows'] // 10
            B = {1: 100, 2: 300, 3: 500, 4: 800}[k]
            E = 1 if all(x == '.' for r in board for x in r) else 0
            c = state['combo']
            pts = level * (B + 50 * (c - 1) + E)
            state['score'] += pts
            out.append("clear %d combo %d points %d" % (k, c, pts))
            state['rows'] += k

    cmd_no = 0
    for line in data[1:]:
        parts = line.split()
        if not parts:
            continue
        cmd_no += 1
        cmd = parts[0]
        if cmd == 'drop':
            if over:
                continue
            letter = parts[1]
            moves = parts[2] if len(parts) > 2 else ''
            grid = shapes[letter]
            n = len(grid)
            row = 0
            col = (W - n) // 2
            cells = cells_of(grid)
            if not legal(cells, row, col):
                over = True
                out.append("game over at command %d" % cmd_no)
                continue
            locked = False
            for ch in moves:
                if ch == '<':
                    if legal(cells, row, col - 1):
                        col -= 1
                elif ch == '>':
                    if legal(cells, row, col + 1):
                        col += 1
                elif ch in 'rl':
                    cw = (ch == 'r')
                    ng = rot(grid, cw)
                    nc = cells_of(ng)
                    for dr, dc in [(0, 0), (0, -1), (0, 1), (-1, 0), (0, -2), (0, 2)]:
                        if legal(nc, row + dr, col + dc):
                            grid = ng
                            cells = nc
                            row += dr
                            col += dc
                            break
                elif ch == 'v':
                    if legal(cells, row + 1, col):
                        row += 1
                        state['score'] += 1
                    else:
                        lock(letter, cells, row, col)
                        locked = True
                        break
                elif ch == '!':
                    while legal(cells, row + 1, col):
                        row += 1
                        state['score'] += 2
                    lock(letter, cells, row, col)
                    locked = True
                    break
            if not locked:
                while legal(cells, row + 1, col):
                    row += 1
                lock(letter, cells, row, col)
        elif cmd == 'garbage':
            if over:
                continue
            K = int(parts[1])
            C = int(parts[2])
            for _ in range(K):
                if any(x != '.' for x in board[0]):
                    over = True
                    out.append("game over at command %d" % cmd_no)
                    break
                g = ['#'] * W
                g[C] = '.'
                board = board[1:] + [g]
        elif cmd == 'show':
            top = None
            for r in range(H):
                if any(x != '.' for x in board[r]):
                    top = r
                    break
            if top is not None:
                for r in range(top, H):
                    out.append('|' + ''.join(board[r]) + '|')
            out.append('+' + '-' * W + '+')
        elif cmd == 'stats':
            R = state['rows']
            out.append("score %d rows %d level %d pieces %d" % (
                state['score'], R, 1 + R // 10, state['pieces']))
            hs = []
            for c in range(W):
                h = 0
                for r in range(H):
                    if board[r][c] != '.':
                        h = H - r
                        break
                hs.append(h)
            out.append("heights " + ' '.join(map(str, hs)))
            holes = 0
            for c in range(W):
                seen = False
                for r in range(H):
                    if board[r][c] != '.':
                        seen = True
                    elif seen:
                        holes += 1
            out.append("holes %d" % holes)

    sys.stdout.write('\n'.join(out) + ('\n' if out else ''))

main()
```