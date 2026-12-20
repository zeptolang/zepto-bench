import random


def picture(r, w, h, chars, weights=None):
    return [f"{w} {h}"] + ["".join(r.choices(chars, weights, k=w)) for _ in range(h)]


def blobs(r, w, h, n, chars):
    g = [["."] * w for _ in range(h)]
    for _ in range(n):
        c = r.choice(chars)
        x0, y0 = r.randrange(w), r.randrange(h)
        for y in range(y0, min(h, y0 + r.randint(1, max(1, h // 3)))):
            for x in range(x0, min(w, x0 + r.randint(1, max(1, w // 3)))):
                g[y][x] = c
    return [f"{w} {h}"] + ["".join(row) for row in g]


def command(r, size, chars, heavy):
    k = r.random()
    n = lambda: str(r.randint(0, size))
    if k < 0.15:
        return "rotate " + r.choice(["90", "180", "270"])
    if k < 0.25:
        return "flip " + r.choice("hv")
    if k < 0.35:
        return f"crop {r.randint(0, size // 6)} {r.randint(0, size // 6)} {r.randint(0, size)} {r.randint(size // 2, size)}"
    if k < 0.42:
        return f"scale {r.choice([0, 1, 2, 2, 2, 3])}"
    if k < 0.6:
        return f"fill {n()} {n()} {r.choice(chars)}"
    if k < 0.65:
        return "trim"
    if k < 0.77:
        return f"stamp {n()} {n()}"
    if k < 0.83:
        return "copy"
    if k < 0.93 or heavy:
        return "count " + r.choice(chars)
    return "print"


def cases() -> list[str]:
    r = random.Random(7102)
    j = lambda rows: "\n".join(rows) + "\n"
    cs = [
        "1 1\nQ\nprint\ntrim\nprint\nstamp 0 0\nrotate 90\ncrop 0 0 1 1\ncrop 0 0 0 1\ncrop 1 0 1 1\nfill 1 0 a\nfill 0 1 a\nfill 0 0 Q\nscale 501\nscale 0\nscale 4\nprint\n",
        "3 2\nabc\ndef\nrotate 90\nprint\nrotate 180\nprint\nrotate 270\nprint\nrotate 270\nprint\nflip h\nprint\nflip v\nprint\n",
        # trim: the colour comes from (0, 0); a picture of one colour shrinks to one pixel
        "4 4\naaaa\naaaa\naaaa\naaaa\ntrim\nprint\n",
        "5 4\nzzzzz\nz.z.z\nzzzzz\n..z..\ntrim\nprint\nflip v\ntrim\nprint\nrotate 90\ntrim\nprint\n",
        "4 3\n....\n....\n..x.\ntrim\nprint\n",
        "3 3\nxxx\nx.x\nxxx\ncopy\nscale 2\nstamp 1 1\nstamp 4 5\nstamp 6 0\nstamp 1000000 1000000\nprint\nscale 84\nscale 83\ncount x\ncount .\nfill 0 0 .\ncount x\n",
        "6 5\naabbaa\nabbbba\nabaaba\nabbbba\naabbaa\nfill 2 2 c\nprint\nfill 0 0 b\nprint\nfill 5 4 b\nprint\nfill 0 0 d\nprint\n",
    ]
    for size, n in [(6, 40), (12, 80), (12, 80), (20, 150)]:
        rows = blobs(r, size, size - 2, 6, "abX")
        rows += [command(r, size, "abX.", False) for _ in range(n)] + ["print"]
        cs.append(j(rows))
    rows = blobs(r, 120, 80, 40, "pqrs0") + [command(r, 90, "pqrs0.", True) for _ in range(300)] + ["print"]
    cs.append(j(rows))
    # one region of almost the whole maximal picture
    w = h = 500
    g = []
    for y in range(h):
        if y % 2 == 0:
            g.append("." * w)
        else:
            g.append("W" * (w - 1) + "." if y % 4 == 1 else "." + "W" * (w - 1))
    cs.append(j(["500 500"] + g + ["fill 0 0 o", "count o", "rotate 90", "fill 499 0 W", "count W", "fill 250 250 k", "count k", "trim", "print"]))
    rows = blobs(r, 250, 200, 60, "pqrs0")
    rows += ["scale 2", "copy"]
    for _ in range(10):
        rows += [f"stamp {r.randint(0, 400)} {r.randint(0, 400)}", f"fill {r.randint(0, 399)} {r.randint(0, 399)} {r.choice('pqrs')}", "flip v", "rotate 90", f"count {r.choice('pqrs')}"]
    rows += ["crop 100 100 300 250", "print"]
    cs.append(j(rows))
    return cs
