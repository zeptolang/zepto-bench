```zepto
# Text in a box: wrap text to a width, align it, and draw a box around it.

def clen(s: str) -> int:
    return len(list(s))

def wrap_para(words: list[str], W: int) -> list[str]:
    out: list[str] = []
    cur = ""
    curlen = 0
    for w in words:
        chars = list(w)
        n = len(chars)
        if n <= W:
            if curlen == 0:
                cur = w
                curlen = n
            elif curlen + 1 + n <= W:
                cur = cur + " " + w
                curlen = curlen + 1 + n
            else:
                out.append(cur)
                cur = w
                curlen = n
        else:
            if curlen > 0:
                out.append(cur)
                cur = ""
                curlen = 0
            start = 0
            while n - start > W:
                out.append("".join(chars[start:start + W]))
                start += W
            cur = "".join(chars[start:])
            curlen = n - start
    if curlen > 0:
        out.append(cur)
    return out

def boxline(s: str, W: int, A: str) -> str:
    pad = W - clen(s)
    left = 0
    if A == "R":
        left = pad
    elif A == "C":
        left = pad // 2
    right = pad - left
    return "│ " + " " * left + s + " " * right + " │"

def main():
    lines = read_lines()
    parts = [p for p in lines[0].strip().split(" ") if p != ""]
    W = int(parts[0])
    A = parts[1]

    paras: list[list[str]] = []
    cur_words: list[str] = []
    for line in lines[1:]:
        ws = [w for w in line.split(" ") if w != ""]
        if len(ws) == 0:
            if len(cur_words) > 0:
                paras.append(cur_words)
                cur_words = []
        else:
            for w in ws:
                cur_words.append(w)
    if len(cur_words) > 0:
        paras.append(cur_words)

    tw = 0
    tc = 0
    tb = 0
    for p in paras:
        for w in p:
            tw += 1
            tc += clen(w)
            tb += len(w)

    print("┌" + "─" * (W + 2) + "┐")
    for pi, p in enumerate(paras):
        if pi > 0:
            print(boxline(" " * W, W, A))
        for s in wrap_para(p, W):
            print(boxline(s, W, A))
    print("└" + "─" * (W + 2) + "┘")
    print(f"words={tw} chars={tc} bytes={tb}")

main()
```