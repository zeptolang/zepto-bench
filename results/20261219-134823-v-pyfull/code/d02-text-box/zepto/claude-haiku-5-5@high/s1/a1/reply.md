```zepto
# Text in a box: wrap a text to a width and draw a box around it.

def clen(s: str) -> int:
    # number of characters (code points) in s
    n = 0
    for c in s:
        n += 1
    return n

def wrap(words: list[str], W: int) -> list[str]:
    out: list[str] = []
    cur = ""
    curlen = 0
    for w in words:
        cs = list(w)
        n = len(cs)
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
            rest = n
            while rest > W:
                out.append("".join(cs[start:start + W]))
                start += W
                rest -= W
            cur = "".join(cs[start:])
            curlen = rest
    if curlen > 0:
        out.append(cur)
    return out

def fmt(content: str, W: int, A: str) -> str:
    pad = W - clen(content)
    left = 0
    if A == "R":
        left = pad
    elif A == "C":
        left = pad // 2
    right = pad - left
    return "│ " + " " * left + content + " " * right + " │"

def main():
    lines = read_lines()
    hp = [p for p in lines[0].split(" ") if p != ""]
    W = int(hp[0])
    A = hp[1]

    paragraphs: list[list[str]] = []
    cur_words: list[str] = []
    total_words = 0
    total_chars = 0
    total_bytes = 0
    for i in range(1, len(lines)):
        ws = [p for p in lines[i].split(" ") if p != ""]
        if len(ws) == 0:
            if len(cur_words) > 0:
                paragraphs.append(cur_words)
                cur_words = []
        else:
            for w in ws:
                cur_words.append(w)
                total_words += 1
                total_chars += clen(w)
                total_bytes += len(w)
    if len(cur_words) > 0:
        paragraphs.append(cur_words)

    print("┌" + "─" * (W + 2) + "┐")
    first = True
    for para in paragraphs:
        if not first:
            print("│ " + " " * W + " │")
        first = False
        for line in wrap(para, W):
            print(fmt(line, W, A))
    print("└" + "─" * (W + 2) + "┘")
    print(f"words={total_words} chars={total_chars} bytes={total_bytes}")

main()
```