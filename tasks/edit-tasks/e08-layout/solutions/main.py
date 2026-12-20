# Parallel arrays and loops instead of a recursive tree; a visibility mask from whole-screen rectangles.
import heapq
import sys

BIG = float("inf")


def parse(lines):
    N = []
    for l in lines:
        level = 0
        while l[2 * level] == " ":
            level += 1
        l = l[2 * level:]
        n = {"level": level, "kids": [], "parent": None}
        if l[:4] == "text":
            q = l.index('"')
            n["lines"] = l[q + 1:-1].split("\\n")
            l = l[:q - 1]
        for part in l.split(" ")[1:]:
            k, _, v = part.partition("=")
            n[k] = int(v) if k in ("w", "h", "grow", "min", "max", "pad", "gap", "margin") else v
        n["kind"] = l.split(" ")[0]
        n["edge"] = n.get("pad", 0) + (1 if "border" in n else 0)
        for j in range(len(N) - 1, -1, -1):
            if N[j]["level"] == level - 1:
                n["parent"] = j
                if "hidden" in N[j]:
                    n["hidden"] = ""
                if "hidden" not in n:
                    N[j]["kids"].append(len(N))
                break
        N.append(n)
    return N


def spread(N, kids, size, room, main):
    rest = room - sum(size)
    if rest < 0:
        heap = [(-size[i], -i) for i, k in enumerate(kids) if main not in N[k]]
        heapq.heapify(heap)
        need = -rest
        while need and heap:
            s, i = heapq.heappop(heap)
            if -s > max(0, N[kids[-i]].get("min", 0)):
                size[-i] -= 1
                need -= 1
                heapq.heappush(heap, (s + 1, i))
        return
    live = [i for i, k in enumerate(kids) if N[k].get("grow", 0) and size[i] < N[k].get("max", BIG)]
    while rest > 0 and live:
        g = sum(N[kids[i]]["grow"] for i in live)
        stuck = []
        for i in live:
            n = N[kids[i]]
            if size[i] + rest * n["grow"] // g >= n.get("max", BIG):
                stuck.append(i)
        if not stuck:
            base = rest
            for i in live:
                s = base * N[kids[i]]["grow"] // g
                size[i] += s
                rest -= s
            for i in live[:rest]:
                size[i] += 1
            return
        for i in stuck:
            rest += size[i]
            size[i] = N[kids[i]]["max"]
            rest -= size[i]
        live = [i for i in live if i not in stuck]


def run(W, H, N):
    shown = [n for n in N if "hidden" not in n]
    for n in reversed(shown):  # children before parents
        if n["kind"] == "text":
            nw, nh = max(len(x) for x in n["lines"]), len(n["lines"])
        else:
            ws = [N[k]["nat"]["w"] + N[k].get("margin", 0) * 2 for k in n["kids"]]
            hs = [N[k]["nat"]["h"] + N[k].get("margin", 0) * 2 for k in n["kids"]]
            gaps = n.get("gap", 0) * (len(ws) - 1) if ws else 0
            if n["kind"] == "row":
                nw, nh = sum(ws) + gaps, max(hs + [0])
            else:
                nw, nh = max(ws + [0]), sum(hs) + gaps
            nw += 2 * n["edge"]
            nh += 2 * n["edge"]
        n["nat"] = {"w": n.get("w", nw), "h": n.get("h", nh)}
    N[0]["box"] = {"x": 0, "y": 0, "w": W, "h": H}
    for n in shown:  # parents before children
        if n["kind"] == "text" or not n["kids"]:
            continue
        b, e, kids = n["box"], n["edge"], n["kids"]
        mp, ms, cp, cs = ("x", "w", "y", "h") if n["kind"] == "row" else ("y", "h", "x", "w")
        size = [N[k]["nat"][ms] for k in kids]
        gaps = [n.get("gap", 0)] * (len(kids) - 1)
        mar = [N[k].get("margin", 0) for k in kids]
        room = max(0, b[ms] - 2 * e) - sum(gaps) - sum(mar) - sum(mar)
        spread(N, kids, size, room, ms)
        free = max(0, room - sum(size))
        start = b[mp] + e
        j = n.get("justify")
        if j == "center":
            start += free // 2
        if j == "end":
            start += free
        if j == "between" and gaps:
            for t in range(len(gaps)):
                gaps[t] += free // len(gaps) + (1 if t < free % len(gaps) else 0)
        whole = max(0, b[cs] - 2 * e)
        al = n.get("align", "stretch")
        for t, k in enumerate(kids):
            kid = N[k]
            C = whole - 2 * mar[t] if whole > 2 * mar[t] else 0
            s = kid[cs] if cs in kid else C if al == "stretch" else min(C, kid["nat"][cs])
            off = 0
            if s < C:
                off = {"center": (C - s) // 2, "end": C - s}.get(al, 0)
            before = sum(size[:t]) + sum(gaps[:t]) + sum(mar[:t]) * 2 + mar[t]
            kid["box"] = {mp: start + before, ms: size[t], cp: b[cp] + e + mar[t] + off, cs: s}
    scr = [["."] * W for _ in range(H)]
    for n in shown:
        b = n["box"]
        # visible window
        if n["parent"] is None:
            win = [0, 0, W, H]
        else:
            p = N[n["parent"]]
            pb, e, pw = p["box"], p["edge"], p["win"]
            win = [max(pw[0], pb["x"] + e), max(pw[1], pb["y"] + e), min(pw[2], pb["x"] + pb["w"] - e), min(pw[3], pb["y"] + pb["h"] - e)]
            if "border" in p and min(pb["w"], pb["h"]) < 2:
                win = [0, 0, 0, 0]
        n["win"] = win
        vx0, vy0 = max(win[0], b["x"]), max(win[1], b["y"])
        vx1, vy1 = min(win[2], b["x"] + b["w"]), min(win[3], b["y"] + b["h"])
        if n["kind"] == "text":
            for i, l in enumerate(n["lines"]):
                y = b["y"] + i
                if not vy0 <= y < vy1:
                    continue
                w = b["w"]
                if len(l) > w:
                    l = (l[:w - 1] + "~")[:w] if w > 0 else ""
                a = n.get("align")
                x = b["x"] + (w - len(l) if a == "end" else (w - len(l)) // 2 if a == "center" else 0)
                for px in range(max(x, vx0), min(x + len(l), vx1)):
                    scr[y][px] = l[px - x]
        elif "border" in n:
            small = min(b["w"], b["h"]) < 2
            for y in range(vy0, vy1):
                for x in range(vx0, vx1):
                    v = x in (b["x"], b["x"] + b["w"] - 1)
                    h = y in (b["y"], b["y"] + b["h"] - 1)
                    if small:
                        scr[y][x] = "#"
                    elif v or h:
                        scr[y][x] = "+" if v and h else "|" if v else "-"
    print("screen", W, H)
    for r in scr:
        print("".join(r))
    for n in N:
        if "id" in n and "hidden" in n:
            print(n["id"], "hidden")
        elif "id" in n:
            b = n["box"]
            print(n["id"], b["x"], b["y"], b["w"], b["h"])


src = [l for l in sys.stdin.read().split("\n") if l.strip()]
heads = [i for i, l in enumerate(src) if l.startswith("screen ")] + [len(src)]
for a, b in zip(heads, heads[1:]):
    _, w, h = src[a].split()
    run(int(w), int(h), parse(src[a + 1:b]))
