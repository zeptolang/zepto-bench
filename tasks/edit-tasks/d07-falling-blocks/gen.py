import random

SHAPES = {
    "I": ["....", "IIII", "....", "...."], "O": ["OO", "OO"], "T": [".T.", "TTT", "..."], "S": [".SS", "SS.", "..."],
    "Z": ["ZZ.", ".ZZ", "..."], "J": ["J..", "JJJ", "..."], "L": ["..L", "LLL", "..."],
}


class Player:
    """A simple greedy player (own small board model), so that the games clear rows and last long."""

    def __init__(self, r, w, h):
        self.r, self.w, self.h = r, w, h
        self.b = [[0] * w for _ in range(h)]

    def cells(self, p, rot):
        box = SHAPES[p]
        for _ in range(rot):
            box = ["".join(c) for c in zip(*box[::-1])]
        return [(i, j) for i, l in enumerate(box) for j, ch in enumerate(l) if ch != "."]

    def move(self, p, noise):
        n = len(SHAPES[p])
        start = (self.w - n) // 2
        best = None
        for rot in range(4):
            cs = self.cells(p, rot)
            for c in range(-2, self.w):
                if any(not 0 <= c + j < self.w for _, j in cs):
                    continue
                y = 0
                fits = lambda y: all(i + y < self.h and not self.b[i + y][c + j] for i, j in cs)
                if not fits(0):
                    continue
                while fits(y + 1):
                    y += 1
                nb = [row[:] for row in self.b]
                for i, j in cs:
                    nb[i + y][c + j] = 1
                nb = [row for row in nb if not all(row)]
                k = self.h - len(nb)
                nb = [[0] * self.w for _ in range(k)] + nb
                cost = -3 * k + self.r.random() * noise
                prev = None
                for col in zip(*nb):
                    t = col.index(1) if 1 in col else self.h
                    cost += (self.h - t) * 1.5 + 12 * col[t:].count(0)
                    cost += 0 if prev is None else abs(t - prev)
                    prev = t
                if best is None or cost < best[0]:
                    best = (cost, rot, c, nb)
        if best is None:
            return ""
        _, rot, c, self.b = best
        turn = "r" * rot if rot < 3 or self.r.random() < 0.5 else "l"
        shift = ("<" if c < start else ">") * abs(c - start)
        end = self.r.choice(["!", "!", "", "vv", "v!", "v" * (self.h + 2), "!<<r"])
        return turn + shift + end

    def garbage(self, k, c):
        for _ in range(k):
            if any(self.b[0]):
                return
            self.b = self.b[1:] + [[int(x != c) for x in range(self.w)]]


def old_cases() -> list[str]:
    r = random.Random(207)
    cs = [
        "4 4\nshow\nstats\ngarbage 5 3\nshow\nstats\ndrop I\ngarbage 1 0\n",
        # perfect clears and combos on a board as wide as the I piece
        "4 4\n" + "drop I\ndrop I !\ndrop O <!\ndrop O >!\nshow\n" * 4 + "drop I l<<!\ndrop I l<!\ndrop I r!\nshow\ndrop I r>!\nstats\n",
        # game over by a blocked start
        "5 4\ndrop O\ndrop O\nshow\ndrop T v\ndrop I !\nshow\nstats\n",
        "5 6\ndrop O vvvvvvvvv\nstats\ndrop T >>r!\ndrop L r<<<l!\nshow\ndrop S\ndrop Z ll!\nshow\ndrop J\nshow\ndrop J\ndrop J\ndrop J\nstats\nshow\n",
        # kicks at the walls, the floor and next to garbage
        "7 14\ndrop I r<<<<<<l!\nshow\ndrop I l>>>>>>r!\nshow\ngarbage 4 3\ndrop I rvvvvvvvvvvrrr\nshow\ndrop T vvvvvvvrrrr!\nshow\ndrop J r<<<<<rvvvvrl!\ndrop L l>>>>>lvvvvlr!\nshow\nstats\n",
        # a well: garbage with one column, cleared with upright I pieces, level goes up
        "10 20\n" + ("garbage 4 9\ndrop I r" + ">" * 9 + "!\n") * 7 + "stats\n" + "garbage 3 0\ndrop I l" + "<" * 9 + "!\nshow\nstats\n",
        # garbage pushes blocks out of the top
        "6 5\ndrop O <<!\ngarbage 2 5\nshow\ngarbage 2 5\nshow\ndrop O\nstats\nshow\n",
    ]
    for w, h, n, noise, garb, dump in [(6, 12, 60, 2, 0, 0.2), (10, 20, 300, 2, 0.02, 0.05), (8, 30, 1000, 1, 0.04, 0.03), (20, 30, 600, 3, 0.03, 0.03)]:
        p = Player(r, w, h)
        ls = []
        for _ in range(n):
            x = r.random()
            if x < dump:
                ls.append(r.choice(["show", "stats"]))
            elif x < dump + garb:
                k, c = r.randint(1, 3), r.randrange(w)
                p.garbage(k, c)
                ls.append(f"garbage {k} {c}")
            else:
                q = r.choice("IOTSZJL")
                ls.append(f"drop {q} {p.move(q, noise)}".rstrip())
        cs.append(f"{w} {h}\n" + "\n".join(ls) + "\nshow\nstats\n")
    # random wiggling next to stacks: many kicks, short games
    for w, h in ((9, 16), (5, 30), (12, 7)):
        ls = []
        for i in range(40):
            ls.append(f"drop {r.choice('IOTSZJL')} " + "".join(r.choice("<>rlvv<>rlvvv") for _ in range(r.randint(1, 70))))
            if i % 3 == 0:
                ls.append("show")
        cs.append(f"{w} {h}\n" + "\n".join(ls) + "\nstats\n")
    return cs


def no_stats(text):
    return "\n".join(x for x in text.split("\n") if x != "stats")


def game(r, w, h, n, noise, hold, bomb, garb=0.02, dump=0.06, wild=0.1):
    """the greedy player; holds and bombs in between, sometimes wild moves"""
    p = Player(r, w, h)
    ls = []
    for _ in range(n):
        x = r.random()
        if x < dump:
            ls.append(r.choice(["show", "stats"]))
        elif x < dump + garb:
            k, c = r.randint(1, 3), r.randrange(w)
            p.garbage(k, c)
            ls.append(f"garbage {k} {c}")
        elif r.random() < wild:
            ls.append(f"drop {r.choice('IOTSZJLB')} " + "".join(r.choice("<>rlv<>rlvvh") for _ in range(r.randint(1, 25))))
        elif r.random() < bomb:
            ls.append("drop B " + r.choice("<>") * r.randint(0, w // 2) + r.choice(["!", "", "r!", "v!", "v" * h]))
        else:
            q = r.choice("IOTSZJL")
            m = p.move(q, noise)
            if r.random() < hold:
                i = r.randint(0, len(m))
                m = m[:i] + "h" + m[i:]
                if r.random() < 0.2:
                    m += "h<h"
            ls.append(f"drop {q} {m}".rstrip())
    return f"{w} {h}\n" + "\n".join(ls) + "\nshow\nstats\n"


def long_game(r, w, h, n, noise, hold, bomb, garb, dump):
    """the greedy player keeps its own board up to date, also with holds and bombs, so the game lasts"""
    p = Player(r, w, h)
    ls = []
    held = None
    for _ in range(n):
        x = r.random()
        if x < dump:
            ls.append(r.choice(["show", "stats"]))
            continue
        if x < dump + garb:
            k, c = r.randint(1, 2), r.randrange(w)
            p.garbage(k, c)
            ls.append(f"garbage {k} {c}")
            continue
        q = "B" if r.random() < bomb else r.choice("IOTSZJL")
        line = f"drop {q} "
        if r.random() < hold:
            line += r.choice(["h", "h", "vh", "<rh"])
            q, held = held, q
            if q is None:
                ls.append(line)
                continue
        if q != "B":
            m = p.move(q, noise)
            ls.append((line + (m.replace("l", "lh", 1) if "h" in line else m)).rstrip())
            continue
        # a bomb on the highest column
        tops = [next((y for y in range(h) if p.b[y][c]), h) for c in range(w)]
        c = tops.index(min(tops))
        y = max(0, tops[c] - 1)
        for i in range(max(0, y - 1), min(h, y + 2)):
            for j in range(max(0, c - 1), min(w, c + 2)):
                p.b[i][j] = 0
        start = (w - 1) // 2
        ls.append(line + ("<" if c < start else ">") * abs(c - start) + r.choice(["", "!", "v!"]))
    return f"{w} {h}\n" + "\n".join(x.rstrip() for x in ls) + "\nshow\nstats\n"


def fuzz(r):
    if r.random() < 0.3:
        return long_game(r, r.randint(5, 10), r.randint(8, 20), 80, 1, r.choice([0.1, 0.4]), r.choice([0.05, 0.2]), 0.03, 0.1)
    return game(r, r.randint(4, 10), r.randint(4, 16), r.choice([10, 30, 60]), r.choice([1, 4]), r.choice([0.1, 0.4]), r.choice([0, 0.1, 0.3]), wild=r.choice([0, 0.1, 0.6]))


def cases() -> list[str]:
    r = random.Random(8207)
    old = old_cases()
    cs = [no_stats(old[i]) for i in (1, 4, 5, 8, 11)]
    cs += [
        # hold: first time, exchange, twice, with points for moves before, at the end of the moves, combo stays
        "6 8\ndrop I h\nstats\ndrop I <!\ndrop O >>>>!\ndrop T vvh<<!\nstats\nshow\ndrop J hh>h!\nshow\ndrop S r>vh\nstats\ndrop Z h!\ndrop I vvvvvvvvvh!\nshow\nstats\n",
        "4 6\ndrop I !\ndrop T h\ndrop I !\nstats\ndrop I h!\ndrop I h\ndrop L !h\nshow\nstats\n",
        # game over because the held piece cannot start; the pieces are exchanged all the same; later commands do not count
        "5 4\ndrop I h\ndrop O !\ndrop O\nstats\ndrop B <h>\nstats\ndrop O h!\nshow\nstats\n",
        "6 4\ndrop O !\ndrop J <<<h\ndrop S >>>r!\ngarbage 1 0\nshow\ndrop B <<vh!\nstats\ndrop T\nshow\n",
        "4 5\ndrop T vvh\ndrop O\ndrop B v<h!\nstats\nshow\ndrop B >>vvv!\nshow\nstats\ndrop B vh!\ndrop B h!\nstats\nshow\n",
        # bombs: corners, garbage, empty board, rotation at the wall, level, no row removal afterwards, combo
        "7 10\ndrop B\ndrop B <<<<<<rl!\ngarbage 5 3\ndrop B <<<<<l!\nshow\ndrop B >>>>>rrr!\ndrop B vvvvvvvvvvvvvvvvv>>\nshow\nstats\ndrop B !\nshow\ndrop I r!\nshow\nstats\n",
        "10 20\n" + ("garbage 4 9\ndrop I r" + ">" * 9 + "!\n") * 6 + "drop B >>>>!\ngarbage 3 0\ndrop B !\nstats\ndrop I l" + "<" * 9 + "h\ndrop B <<<<<<h" + "l" + "<" * 9 + "!\nshow\nstats\ndrop O h>>!\nshow\nstats\n",
    ]
    cs.append(game(r, 6, 12, 80, 2, 0.3, 0.15))
    cs.append(long_game(r, 10, 20, 500, 1, 0.2, 0.08, 0.03, 0.04))
    cs.append(long_game(r, 8, 30, 900, 1, 0.1, 0.05, 0.04, 0.03))
    return cs
