```python
import sys

def main():
    data = sys.stdin.read().split('\n')
    first = data[0].split()
    W = int(first[0])
    H = int(first[1])
    grid = [[None] * W for _ in range(H)]

    SHAPES = {
        'I': ['....', 'IIII', '....', '....'],
        'O': ['OO', 'OO'],
        'T': ['.T.', 'TTT', '...'],
        'S': ['.SS', 'SS.', '...'],
        'Z': ['ZZ.', '.ZZ', '...'],
        'J': ['J..', 'JJJ', '...'],
        'L': ['..L', 'LLL', '...'],
    }
    BASE = {}
    for name, rows in SHAPES.items():
        n = len(rows)
        cells = [(r, c) for r in range(n) for c in range(n) if rows[r][c] != '.']
        BASE[name] = (n, cells)

    B = {1: 100, 2: 300, 3: 500, 4: 800}
    OFFSETS = [(0, 0), (0, -1), (0, 1), (-1, 0), (0, -2), (0, 2)]

    out = []
    state = {'score': 0, 'rows': 0, 'combo': 0, 'pieces': 0, 'over': False}

    def legal(cells, pr, pc):
        for r, c in cells:
            R = pr + r
            C = pc + c
            if R < 0 or R >= H or C < 0 or C >= W:
                return False
            if grid[R][C] is not None:
                return False
        return True

    def lock(name, cells, pr, pc):
        for r, c in cells:
            grid[pr + r][pc + c] = name
        state['pieces'] += 1
        full = [r for r in range(H) if all(x is not None for x in grid[r])]
        k = len(full)
        if k > 0:
            level = 1 + state['rows'] // 10
            fullset = set(full)
            keep = [row for r, row in enumerate(grid) if r not in fullset]
            grid[:] = [[None] * W for _ in range(k)] + keep
            state['rows'] += k
            state['combo'] += 1
            c = state['combo']
            E = all(x is None for row in grid for x in row)
            pts = level * (B[k] + 50 * (c - 1) + (1000 if E else 0))
            state['score'] += pts
            out.append("clear %d combo %d points %d" % (k, c, pts))
        else:
            state['combo'] = 0

    def drop(name, moves):
        n, cells = BASE[name]
        pr = 0
        pc = (W - n) // 2
        if not legal(cells, pr, pc):
            return False
        locked = False
        for ch in moves:
            if ch == '<':
                if legal(cells, pr, pc - 1):
                    pc -= 1
            elif ch == '>':
                if legal(cells, pr, pc + 1):
                    pc += 1
            elif ch == 'r' or ch == 'l':
                if ch == 'r':
                    ncells = [(c, n - 1 - r) for r, c in cells]
                else:
                    ncells = [(n - 1 - c, r) for r, c in cells]
                for dr, dc in OFFSETS:
                    if legal(ncells, pr + dr, pc + dc):
                        cells = ncells
                        pr += dr
                        pc += dc
                        break
            elif ch == 'v':
                if legal(cells, pr + 1, pc):
                    pr += 1
                    state['score'] += 1
                else:
                    lock(name, cells, pr, pc)
                    locked = True
                    break
            elif ch == '!':
                while legal(cells, pr + 1, pc):
                    pr += 1
                    state['score'] += 2
                lock(name, cells, pr, pc)
                locked = True
                break
        if not locked:
            while legal(cells, pr + 1, pc):
                pr += 1
            lock(name, cells, pr, pc)
        return True

    def garbage(K, C):
        for _ in range(K):
            if any(x is not None for x in grid[0]):
                return False
            newrow = ['#'] * W
            newrow[C] = None
            grid[:] = grid[1:] + [newrow]
        return True

    def show():
        top = H
        for r in range(H):
            if any(x is not None for x in grid[r]):
                top = r
                break
        for r in range(top, H):
            out.append('|' + ''.join('.' if x is None else x for x in grid[r]) + '|')
        out.append('+' + '-' * W + '+')

    def stats():
        out.append("score %d rows %d level %d pieces %d" % (
            state['score'], state['rows'], 1 + state['rows'] // 10, state['pieces']))
        hs = []
        for c in range(W):
            h = 0
            for r in range(H):
                if grid[r][c] is not None:
                    h = H - r
                    break
            hs.append(h)
        out.append("heights " + ' '.join(map(str, hs)))
        holes = 0
        for c in range(W):
            seen = False
            for r in range(H):
                if grid[r][c] is not None:
                    seen = True
                elif seen:
                    holes += 1
        out.append("holes %d" % holes)

    cmdno = 0
    for line in data[1:]:
        line = line.strip()
        if not line:
            continue
        cmdno += 1
        tok = line.split()
        cmd = tok[0]
        if cmd == 'drop':
            if state['over']:
                continue
            name = tok[1]
            moves = tok[2] if len(tok) > 2 else ''
            if not drop(name, moves):
                state['over'] = True
                out.append("game over at command %d" % cmdno)
        elif cmd == 'garbage':
            if state['over']:
                continue
            K = int(tok[1])
            C = int(tok[2])
            if not garbage(K, C):
                state['over'] = True
                out.append("game over at command %d" % cmdno)
        elif cmd == 'show':
            show()
        elif cmd == 'stats':
            stats()

    if out:
        sys.stdout.write('\n'.join(out) + '\n')

main()
```