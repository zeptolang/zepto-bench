# Flat one-dimensional buffer with index arithmetic; scanline-free BFS by index; bounding box for trim.
import sys


def main():
    toks = sys.stdin.read().split("\n")
    W, H = (int(v) for v in toks[0].split())
    buf = "".join(toks[1:H + 1])
    clip = None
    res = []
    for no, line in enumerate([t for t in toks[H + 1:] if t], 1):
        p = line.split(" ")
        op = p[0]
        if op == "rotate":
            for _ in range(int(p[1]) // 90):
                buf = "".join(buf[(H - 1) * W + x::-W] if H > 1 else buf[x] for x in range(W))
                W, H = H, W
        elif op == "flip":
            rows = range(H) if p[1] == "h" else range(H - 1, -1, -1)
            if p[1] == "h":
                buf = "".join(buf[y * W:(y + 1) * W][::-1] for y in rows)
            else:
                buf = "".join(buf[y * W:(y + 1) * W] for y in rows)
        elif op == "crop":
            x, y, a, b = (int(v) for v in p[1:])
            if a > 0 and b > 0 and x + a <= W and y + b <= H:
                buf = "".join(buf[(y + i) * W + x:(y + i) * W + x + a] for i in range(b))
                W, H = a, b
            else:
                res.append("error %d" % no)
        elif op == "scale":
            k = int(p[1])
            if 1 <= k and max(W, H) * k <= 500:
                parts = []
                for y in range(H):
                    parts += ["".join(ch * k for ch in buf[y * W:y * W + W])] * k
                buf = "".join(parts)
                W, H = W * k, H * k
            else:
                res.append("error %d" % no)
        elif op == "fill":
            x, y, c = int(p[1]), int(p[2]), p[3]
            if x < W and y < H:
                b = list(buf)
                old = buf[y * W + x]
                seen = bytearray(W * H)
                seen[y * W + x] = 1
                frontier = [y * W + x]
                while frontier:
                    nxt = []
                    for i in frontier:
                        b[i] = c
                        col = i % W
                        for j, good in ((i - 1, col > 0), (i + 1, col < W - 1), (i - W, i >= W), (i + W, i + W < W * H)):
                            if good and not seen[j] and buf[j] == old:
                                seen[j] = 1
                                nxt.append(j)
                    frontier = nxt
                buf = "".join(b)
            else:
                res.append("error %d" % no)
        elif op == "trim":
            c = buf[0]
            other = [i for i, ch in enumerate(buf) if ch != c]
            if not other:
                buf, W, H = c, 1, 1
            else:
                y0, y1 = other[0] // W, other[-1] // W
                xs = [i % W for i in other]
                x0, x1 = min(xs), max(xs)
                buf = "".join(buf[y * W + x0:y * W + x1 + 1] for y in range(y0, y1 + 1))
                W, H = x1 - x0 + 1, y1 - y0 + 1
        elif op == "copy":
            clip = (W, H, buf)
        elif op == "stamp":
            if clip is None:
                res.append("error %d" % no)
                continue
            x, y = int(p[1]), int(p[2])
            b = list(buf)
            for i, ch in enumerate(clip[2]):
                cx, cy = x + i % clip[0], y + i // clip[0]
                if ch != "." and cx < W and cy < H:
                    b[cy * W + cx] = ch
            buf = "".join(b)
        elif op == "count":
            res.append(str(buf.count(p[1])))
        else:
            res.append("%d %d" % (W, H))
            res += [buf[y * W:y * W + W] for y in range(H)]
    print("\n".join(res))


main()
