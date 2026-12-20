```python
import sys

def main():
    data = sys.stdin.read().split('\n')
    first = data[0].split()
    W = int(first[0])
    H = int(first[1])

    shapes = {
        'I': (4, [(1, 0), (1, 1), (1, 2), (1, 3)]),
        'O': (2, [(0, 0), (0, 1), (1, 0), (1, 1)]),
        'T': (3, [(0, 1), (1, 0), (1, 1), (1, 2)]),
        'S': (3, [(0, 1), (0, 2), (1, 0), (1, 1)]),
        'Z': (3, [(0, 0), (0, 1), (1, 1), (1, 2)]),
        'J': (3, [(0, 0), (1, 0), (1, 1), (1, 2)]),
        'L': (3, [(0, 2), (1, 0), (1, 1), (1, 2)]),
    }
    BASE = {1: 100, 2: 300, 3: 500, 4: 800}
    OFFS = [(0, 0), (0, -1), (0, 1), (-1, 0), (0, -2), (0, 2)]

    grid = [[None] * W for _ in range(H)]
    st = {'score': 0, 'rows': 0, 'pieces': 0, 'combo': 0}
    over = [False]
    out = []

    def legal(cells, R, C):
        for i, j in cells:
            y = R + i
            x = C + j
            if y < 0 or y >= H or x < 0 or x >= W or grid[y][x] is not None:
                return False
        return True

    def rot(cells, n, ch):
        if ch == 'r':
            return [(j, n - 1 - i) for i, j in cells]
        else:
            return [(n - 1 - j, i) for i, j in cells]

    def lock(cells, R, C, letter):
        for i, j in cells:
            grid[R + i][C + j] = letter
        full = [r for r in range(H) if all(x is not None for x in grid[r])]
        k = len(full)
        if k:
            kept = [row for row in grid if all(x is not None for x in row) is False]
            empty_rows = [[None] * W for _ in range(k)]
            grid[:] = empty_rows + kept
        st['pieces'] += 1
        if k == 0:
            st['combo'] = 0
        else:
            st['combo'] += 1
            level = 1 + st['rows'] // 10
            E = 0
            if all(all(x is None for x in row) for row in grid):
                E = 1000
            pts = level * (BASE[k] + 50 * (st['combo'] - 1) + E)
            st['score'] += pts
            out.append("clear %d combo %d points %d" % (k, st['combo'], pts))
            st['rows'] += k

    def drop(p, moves):
        n, cells = shapes[p]
        shape = cells
        R = 0
        C = (W - n) // 2
        if not legal(shape, R, C):
            return False  # game over
        locked = False
        for ch in moves:
            if ch == '<':
                if legal(shape, R, C - 1):
                    C -= 1
            elif ch == '>':
                if legal(shape, R, C + 1):
                    C += 1
            elif ch == 'r' or ch == 'l':
                ns = rot(shape, n, ch)
                for dr, dc in OFFS:
                    if legal(ns, R + dr, C + dc):
                        shape = ns
                        R += dr
                        C += dc
                        break
            elif ch == 'v':
                if legal(shape, R + 1, C):
                    R += 1
                    st['score'] += 1
                else:
                    lock(shape, R, C, p)
                    locked = True
                    break
            elif ch == '!':
                while legal(shape, R + 1, C):
                    R += 1
                    st['score'] += 2
                lock(shape, R, C, p)
                locked = True
                break
        if not locked:
            while legal(shape, R + 1, C):
                R += 1
            lock(shape, R, C, p)
        return True

    cmd_no = 0
    for raw in data[1:]:
        line = raw.strip()
        if not line:
            continue
        cmd_no += 1
        parts = line.split()
        op = parts[0]
        if op == 'drop':
            if over[0]:
                continue
            p = parts[1]
            moves = parts[2] if len(parts) > 2 else ''
            if not drop(p, moves):
                over[0] = True
                out.append("game over at command %d" % cmd_no)
        elif op == 'garbage':
            if over[0]:
                continue
            K = int(parts[1])
            C = int(parts[2])
            for _ in range(K):
                if any(x is not None for x in grid[0]):
                    over[0] = True
                    out.append("game over at command %d" % cmd_no)
                    break
                grid.pop(0)
                grid.append([('#' if x != C else None) for x in range(W)])
        elif op == 'show':
            top = -1
            for r in range(H):
                if any(x is not None for x in grid[r]):
                    top = r
                    break
            if top >= 0:
                for r in range(top, H):
                    out.append("|" + ''.join(x if x is not None else '.' for x in grid[r]) + "|")
            out.append("+" + "-" * W + "+")
        elif op == 'stats':
            out.append("score %d rows %d level %d pieces %d" % (
                st['score'], st['rows'], 1 + st['rows'] // 10, st['pieces']))
            hs = []
            for c in range(W):
                h = 0
                for r in range(H):
                    if grid[r][c] is not None:
                        h = H - r
                        break
                hs.append(h)
            out.append("heights " + ' '.join(str(h) for h in hs))
            holes = 0
            for c in range(W):
                seen = False
                for r in range(H):
                    if grid[r][c] is not None:
                        seen = True
                    elif seen:
                        holes += 1
            out.append("holes %d" % holes)

    sys.stdout.write('\n'.join(out) + ('\n' if out else ''))

main()
```