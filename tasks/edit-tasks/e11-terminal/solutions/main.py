# One flat array of cells; character-at-a-time state machine; styles as dictionaries frozen to strings.
import sys

first, *body = sys.stdin.read().split("\n")
W, H = map(int, first.split())
S = {}


def fresh():
    S.update(ch=[" "] * (W * H), st=[""] * (W * H), c=0, r=0, wrap=False, a=0, z=H - 1, auto=True, show=True,
             cur={}, save=(0, 0, False, {}),
             tab=[x % 8 == 0 for x in range(W)], aside={})


fresh()
hist = []
bells = 0


def freeze(d):
    return " ".join([k for k in ("bold", "underline", "reverse") if d.get(k)] + [f"{k}={d[k]}" for k in ("fg", "bg") if k in d])


def wipe(i, j):
    """blanks in cells i..j-1"""
    if j > i:
        S["ch"][i:j] = [" "] * (j - i)
        S["st"][i:j] = [f"bg={S['cur']['bg']}" if "bg" in S["cur"] else ""] * (j - i)


def shift(top, k, hist_ok):
    """k > 0: up, k < 0: down, rows top..z"""
    size = S["z"] - top + 1
    n = min(abs(k), size)
    lo, hi = top * W, (S["z"] + 1) * W
    if k > 0 and hist_ok and top == 0 and not S["aside"]:
        for y in range(n):
            hist.append("".join(S["ch"][y * W:y * W + W]))
    for a in (S["ch"], S["st"]):
        if k > 0:
            a[lo:hi - n * W] = a[lo + n * W:hi]
        else:
            a[lo + n * W:hi] = a[lo:hi - n * W]
    if k > 0:
        wipe(hi - n * W, hi)
    else:
        wipe(lo, lo + n * W)


def index(d):
    if S["r"] == (S["z"] if d > 0 else S["a"]):
        shift(S["a"], d, True)
    elif 0 <= S["r"] + d < H:
        S["r"] += d


def printable(ch):
    if S["wrap"]:
        S["c"], S["wrap"] = 0, False
        index(1)
    i = S["r"] * W + S["c"]
    S["ch"][i] = ch
    S["st"][i] = freeze(S["cur"])
    if S["c"] == W - 1:
        S["wrap"] = S["auto"]
    else:
        S["c"] += 1


def simple(ch):
    if ch == "7":
        S["save"] = (S["c"], S["r"], S["wrap"], dict(S["cur"]))
    if ch == "8":
        S["c"], S["r"], S["wrap"], d = S["save"]
        S["cur"] = dict(d)
    if ch == "c":
        fresh()
    if ch == "H":
        S["tab"][S["c"]] = True
    if ch == "D" or ch == "E":
        S["wrap"] = False
        if ch == "E":
            S["c"] = 0
        index(1)
    if ch == "M":
        S["wrap"] = False
        index(-1)


def sgr(ps):
    ps = list(ps)
    d = S["cur"]
    while ps:
        p = ps.pop(0)
        if p == 0:
            d.clear()
        elif p in (1, 4, 7, 22, 24, 27):
            d[{1: "bold", 4: "underline", 7: "reverse"}[p % 20 if p != 22 else 1]] = p < 10
        elif p in (38, 48):
            if len(ps) < 2 or ps[0] != 5:
                return
            if ps[1] < 256:
                d["fg" if p == 38 else "bg"] = ps[1]
            ps = ps[2:]
        elif p in (39, 49):
            d.pop("fg" if p == 39 else "bg", None)
        elif p // 10 in (3, 4) and p % 10 < 8:
            d["fg" if p < 40 else "bg"] = p % 10
        elif p // 10 in (9, 10) and p % 10 < 8:
            d["fg" if p < 100 else "bg"] = p % 10 + 8


def csi(par, cmd):
    q = par[:1] == "?"
    if q:
        par = par[1:]
    if any(c not in "0123456789;" for c in par):
        return
    ps = [int(x or 0) for x in par.split(";")]
    if q:
        for p in ps:
            if cmd in ("h", "l"):
                if p == 7:
                    S["auto"] = cmd == "h"
                    if not S["auto"]:
                        S["wrap"] = False
                if p == 25:
                    S["show"] = cmd == "h"
                if p == 1049 and cmd == "h" and not S["aside"]:
                    S["aside"] = {k: S[k].copy() if k in ("ch", "st", "cur") else S[k] for k in ("ch", "st", "cur", "c", "r", "wrap")}
                    wipe(0, W * H)
                if p == 1049 and cmd == "l" and S["aside"]:
                    S.update(S["aside"])
                    S["aside"] = {}
        return
    n = max(1, ps[0])
    c, r = S["c"], S["r"]
    here, eol = r * W + c, r * W + W
    moved = True
    if cmd in ("A", "F"):
        limit = S["a"] if r >= S["a"] else 0
        S["r"] = limit if r - n < limit else r - n
        if cmd == "F":
            S["c"] = 0
    elif cmd in ("B", "E"):
        limit = S["z"] if r <= S["z"] else H - 1
        S["r"] = limit if r + n > limit else r + n
        if cmd == "E":
            S["c"] = 0
    elif cmd == "C":
        S["c"] = min(c + n, W - 1)
    elif cmd == "D":
        S["c"] = max(c - n, 0)
    elif cmd == "G":
        S["c"] = min(n - 1, W - 1)
    elif cmd == "d":
        S["r"] = min(n - 1, H - 1)
    elif cmd in ("H", "f"):
        S["r"] = min(n - 1, H - 1)
        S["c"] = min(max(1, (ps + [0])[1]) - 1, W - 1)
    elif cmd == "r":
        z = (ps + [0])[1]
        z = H if z == 0 or z > H else z
        if n >= z:
            return
        S["a"], S["z"], S["c"], S["r"] = n - 1, z - 1, 0, 0
    elif cmd in ("L", "M"):
        if not S["a"] <= r <= S["z"]:
            return
        shift(r, n if cmd == "M" else -n, False)
        S["c"] = 0
    else:
        moved = False
    if moved:
        S["wrap"] = False
    k = min(n, W - c)
    if cmd == "@":
        for a in (S["ch"], S["st"]):
            a[here + k:eol] = a[here:eol - k]
        wipe(here, here + k)
    elif cmd == "P":
        for a in (S["ch"], S["st"]):
            a[here:eol - k] = a[here + k:eol]
        wipe(eol - k, eol)
    elif cmd == "X":
        wipe(here, here + k)
    elif cmd == "S":
        shift(S["a"], n, True)
    elif cmd == "T":
        shift(S["a"], -n, True)
    elif cmd in ("J", "K"):
        lo, hi = (0, W * H) if cmd == "J" else (r * W, eol)
        if ps[0] == 0:
            wipe(here, hi)
        elif ps[0] == 1:
            wipe(lo, here + 1)
        elif ps[0] == 2:
            wipe(lo, hi)
    elif cmd == "m":
        sgr(ps)
    elif cmd == "g" and ps[0] == 0:
        S["tab"][c] = False
    elif cmd == "g" and ps[0] == 3:
        S["tab"] = [False] * W


mode, acc = 0, ""  # 0 text, 1 after ESC, 2 inside CSI
src = "".join(body)
i = 0
while i < len(src):
    ch = src[i]
    i += 1
    ctl = ""
    if ch == "\\":
        ch = src[i]
        i += 1
        if ch != "\\":
            ctl = ch
    if ctl:
        mode = 0
        if ctl == "e":
            mode = 1
        elif ctl == "a":
            bells += 1
        else:
            S["wrap"] = False
            if ctl == "r":
                S["c"] = 0
            elif ctl == "n":
                index(1)
            elif ctl == "b":
                S["c"] -= S["c"] > 0
            else:
                while S["c"] < W - 1:
                    S["c"] += 1
                    if S["tab"][S["c"]]:
                        break
    elif mode == 0:
        printable(ch)
    elif mode == 1:
        mode, acc = (2, "") if ch == "[" else (0, "")
        if mode == 0:
            simple(ch)
    elif 32 <= ord(ch) < 64:
        acc += ch
    else:
        mode = 0
        csi(acc, ch)

print("cursor", S["c"], S["r"], "visible" if S["show"] else "hidden", *(["wrap"] if S["wrap"] else []), *(["alt"] if S["aside"] else []))
print("bells", bells)
print("history", len(hist))
for x in hist:
    print("|" + x + "|")
print("screen")
for y in range(H):
    print("|" + "".join(S["ch"][y * W:y * W + W]) + "|")
print("styles")
for y in range(H):
    start = 0
    row = S["st"][y * W:y * W + W] + [None]
    for x in range(1, W + 1):
        if row[x] != row[x - 1]:
            if row[start]:
                print(f"{y} {start}-{x - 1}: {row[start]}")
            start = x
