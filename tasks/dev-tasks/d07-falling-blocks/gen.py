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


def cases() -> list[str]:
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
