import sys

LIMIT = 500


def solve(data: str) -> str:
    lines = data.split("\n")
    w, h = map(int, lines[0].split())
    img = [list(lines[1 + y]) for y in range(h)]
    clip = None
    out = []
    number = 0
    for line in lines[1 + h:]:
        if not line:
            continue
        number += 1
        cmd, *a = line.split()
        w, h = len(img[0]), len(img)
        ok = True
        if cmd == "rotate":
            if a[0] == "90":
                img = [list(c) for c in zip(*img[::-1])]
            elif a[0] == "180":
                img = [row[::-1] for row in img[::-1]]
            else:
                img = [list(c) for c in zip(*img)][::-1]
        elif cmd == "flip":
            img = [row[::-1] for row in img] if a[0] == "h" else img[::-1]
        elif cmd == "crop":
            x, y, cw, ch = map(int, a)
            if cw == 0 or ch == 0 or x + cw > w or y + ch > h:
                ok = False
            else:
                img = [row[x:x + cw] for row in img[y:y + ch]]
        elif cmd == "scale":
            k = int(a[0])
            if k == 0 or w * k > LIMIT or h * k > LIMIT:
                ok = False
            else:
                img = [[c for c in row for _ in range(k)] for row in img for _ in range(k)]
        elif cmd == "fill":
            x, y, c = int(a[0]), int(a[1]), a[2]
            if x >= w or y >= h:
                ok = False
            else:
                old = img[y][x]
                if old != c:
                    img[y][x] = c
                    stack = [(x, y)]
                    while stack:
                        x, y = stack.pop()
                        for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                            if 0 <= nx < w and 0 <= ny < h and img[ny][nx] == old:
                                img[ny][nx] = c
                                stack.append((nx, ny))
        elif cmd == "trim":
            c = img[0][0]
            while len(img) > 1 and all(p == c for p in img[0]):
                img = img[1:]
            while len(img) > 1 and all(p == c for p in img[-1]):
                img = img[:-1]
            while len(img[0]) > 1 and all(row[0] == c for row in img):
                img = [row[1:] for row in img]
            while len(img[0]) > 1 and all(row[-1] == c for row in img):
                img = [row[:-1] for row in img]
        elif cmd == "stamp":
            if clip is None:
                ok = False
            else:
                x, y = int(a[0]), int(a[1])
                for dy, row in enumerate(clip):
                    if y + dy >= h:
                        break
                    target = img[y + dy]
                    for dx, p in enumerate(row[:max(0, w - x)]):
                        if p != ".":
                            target[x + dx] = p
        elif cmd == "copy":
            clip = ["".join(row) for row in img]
        elif cmd == "count":
            out.append(str(sum(row.count(a[0]) for row in img)))
        elif cmd == "print":
            out.append(f"{w} {h}")
            out.extend("".join(row) for row in img)
        if not ok:
            out.append(f"error {number}")
    return "".join(x + "\n" for x in out)


if __name__ == "__main__":
    sys.stdout.write(solve(sys.stdin.read()))
