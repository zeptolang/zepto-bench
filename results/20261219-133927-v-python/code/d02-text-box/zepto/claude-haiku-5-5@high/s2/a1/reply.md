```zepto
# Text in a box: wrap text to width W and draw a box around it.

def clen(s: str) -> int:
    n = 0
    for c in s:
        n += 1
    return n

def wrap(words: list[str], W: int) -> list[str]:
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
            pos = 0
            while n - pos > W:
                out.append("".join(chars[pos:pos + W]))
                pos += W
            cur = "".join(chars[pos:])
            curlen = n - pos
    if curlen > 0:
        out.append(cur)
    return out

def main():
    lines = read_lines()
    head = [p for p in lines[0].split(" ") if p != ""]
    W = int(head[0])
    A = head[1]

    paras: list[list[str]] = []
    cur_p: list[str] = []
    for i in range(1, len(lines)):
        line = lines[i]
        ws = [p for p in line.split(" ") if p != ""]
        if len(ws) == 0:
            if len(cur_p) > 0:
                paras.append(cur_p)
                cur_p = []
        else:
            for w in ws:
                cur_p.append(w)
    if len(cur_p) > 0:
        paras.append(cur_p)

    nwords = 0
    nchars = 0
    nbytes = 0
    for p in paras:
        for w in p:
            nwords += 1
            nchars += clen(w)
            nbytes += len(w)

    print("┌" + "─" * (W + 2) + "┐")
    first = True
    for p in paras:
        if not first:
            print("│ " + " " * W + " │")
        first = False
        for content in wrap(p, W):
            k = clen(content)
            pad = W - k
            left = 0
            if A == "L":
                left = 0
            elif A == "R":
                left = pad
            else:
                left = pad // 2
            right = pad - left
            print("│ " + " " * left + content + " " * right + " │")
    print("└" + "─" * (W + 2) + "┘")
    print(f"words={nwords} chars={nchars} bytes={nbytes}")
```