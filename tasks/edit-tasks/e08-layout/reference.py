import re
import sys


class Node:
    def __init__(self, line):
        self.content = None
        if line.startswith("text "):
            line, _, rest = line.partition(' "')
            self.content = rest[:-1].split("\\n")
        kind, *attrs = line.split(" ")
        self.kind = kind
        a = dict(x.split("=") if "=" in x else (x, "1") for x in attrs)
        num = lambda k, d: int(a[k]) if k in a else d
        self.id = a.get("id")
        self.fixed = (num("w", None), num("h", None))
        self.grow = num("grow", 0)
        self.min = num("min", 0)
        self.max = num("max", 10**9)
        self.gap = num("gap", 0)
        self.border = "border" in a
        self.edge = num("pad", 0) + self.border
        self.justify = a.get("justify", "start")
        self.align = a.get("align", "start" if kind == "text" else "stretch")
        self.margin = num("margin", 0)
        self.hidden = "hidden" in a     # the node itself or one above it
        self.kids = []                  # without hidden ones

    def measure(self):
        for k in self.kids:
            k.measure()
        if self.kind == "text":
            size = [max(map(len, self.content)), len(self.content)]
        else:
            m = self.kind == "col"
            size = [0, 0]
            size[m] = sum(k.natural[m] + 2 * k.margin for k in self.kids) + self.gap * max(0, len(self.kids) - 1) + 2 * self.edge
            size[not m] = max((k.natural[not m] + 2 * k.margin for k in self.kids), default=0) + 2 * self.edge
        self.natural = [size[i] if self.fixed[i] is None else self.fixed[i] for i in (0, 1)]

    def place(self, pos, size):
        self.pos, self.size = pos, size
        self.inner_pos = [p + self.edge for p in pos]
        self.inner = [max(0, s - 2 * self.edge) for s in size]
        kids = self.kids
        if not kids:
            return
        m = int(self.kind == "col")
        c = 1 - m
        space = self.inner[m] - self.gap * (len(kids) - 1) - sum(2 * k.margin for k in kids)
        sizes = [k.natural[m] for k in kids]
        rest = space - sum(sizes)
        if rest > 0:
            distribute(kids, sizes, rest)
        elif rest < 0:
            soft = [i for i, k in enumerate(kids) if k.fixed[m] is None]
            while sum(sizes) > space:
                able = [i for i in soft if sizes[i] > kids[i].min]
                if not able:
                    break
                sizes[max(able, key=lambda i: (sizes[i], i))] -= 1
        free = space - sum(sizes)
        at = self.inner_pos[m]
        extra = [0] * len(kids)
        if free > 0:
            if self.justify == "center":
                at += free // 2
            elif self.justify == "end":
                at += free
            elif self.justify == "between" and len(kids) > 1:
                q, r = divmod(free, len(kids) - 1)
                extra = [q + (i < r) for i in range(len(kids))]
        for i, k in enumerate(kids):
            cross = max(0, self.inner[c] - 2 * k.margin)
            if k.fixed[c] is not None:
                s = k.fixed[c]
            elif self.align == "stretch":
                s = cross
            else:
                s = min(cross, k.natural[c])
            d = max(0, cross - s)
            off = d // 2 if self.align == "center" else d if self.align == "end" else 0
            p, z = [0, 0], [0, 0]
            p[m], p[c] = at + k.margin, self.inner_pos[c] + k.margin + off
            z[m], z[c] = sizes[i], s
            k.place(p, z)
            at += sizes[i] + 2 * k.margin + self.gap + extra[i]

    def draw(self, canvas, clip):
        x0, y0, x1, y1 = clip
        (x, y), (w, h) = self.pos, self.size

        def put(px, py, ch):
            if x0 <= px < x1 and y0 <= py < y1:
                canvas[py][px] = ch

        if self.kind == "text":
            for i, line in enumerate(self.content[:h]):
                if len(line) > w:
                    line = line[:w - 1] + "~" if w else ""
                d = w - len(line)
                off = d // 2 if self.align == "center" else d if self.align == "end" else 0
                for j, ch in enumerate(line):
                    put(x + off + j, y + i, ch)
            return
        if self.border:
            if w < 2 or h < 2:
                for py in range(y, y + h):
                    for px in range(x, x + w):
                        put(px, py, "#")
                return
            for px in range(x, x + w):
                put(px, y, "-")
                put(px, y + h - 1, "-")
            for py in range(y, y + h):
                put(x, py, "|")
                put(x + w - 1, py, "|")
            for px in (x, x + w - 1):
                for py in (y, y + h - 1):
                    put(px, py, "+")
        (ix, iy), (iw, ih) = self.inner_pos, self.inner
        clip = (max(x0, ix), max(y0, iy), min(x1, ix + iw), min(y1, iy + ih))
        for k in self.kids:
            k.draw(canvas, clip)


def distribute(kids, sizes, rest):
    active = [i for i, k in enumerate(kids) if k.grow > 0 and sizes[i] < k.max]
    while active and rest > 0:
        total = sum(kids[i].grow for i in active)
        share = {i: rest * kids[i].grow // total for i in active}
        full = [i for i in active if sizes[i] + share[i] >= kids[i].max]
        if full:
            for i in full:
                rest -= kids[i].max - sizes[i]
                sizes[i] = kids[i].max
                active.remove(i)
            continue
        rest -= sum(share.values())
        for n, i in enumerate(active):
            sizes[i] += share[i] + (n < rest)
        return


def solve(data: str) -> str:
    out = []
    lines = [x for x in data.split("\n") if x]
    i = 0
    while i < len(lines):
        w, h = map(int, lines[i].split()[1:])
        out.append(lines[i])
        i += 1
        nodes, path = [], []
        while i < len(lines) and not re.match(r"screen [0-9]", lines[i]):
            body = lines[i].lstrip(" ")
            level = (len(lines[i]) - len(body)) // 2
            node = Node(body)
            del path[level:]
            if path:
                node.hidden |= path[-1].hidden
                if not node.hidden:
                    path[-1].kids.append(node)
            path.append(node)
            nodes.append(node)
            i += 1
        root = nodes[0]
        root.measure()
        root.place([0, 0], [w, h])
        canvas = [["."] * w for _ in range(h)]
        if not root.hidden:
            root.draw(canvas, (0, 0, w, h))
        out.extend("".join(row) for row in canvas)
        for n in nodes:
            if n.id:
                out.append(f"{n.id} hidden" if n.hidden else f"{n.id} {n.pos[0]} {n.pos[1]} {n.size[0]} {n.size[1]}")
    return "".join(x + "\n" for x in out)


if __name__ == "__main__":
    sys.stdout.write(solve(sys.stdin.read()))
