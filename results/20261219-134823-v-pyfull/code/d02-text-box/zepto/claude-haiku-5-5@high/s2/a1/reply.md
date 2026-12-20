```zepto
# Text in a box: wrap text to a width and draw a box around it.

def clen(s: str) -> int:
    # number of characters (code points) in s
    n = 0
    for c in s:
        n += 1
    return n

def wrap(words: list[str], width: int) -> list[str]:
    out: list[str] = []
    cur = ""
    curlen = 0
    for w in words:
        cs = list(w)
        n = len(cs)
        if n <= width:
            if curlen == 0:
                cur = w
                curlen = n
            elif curlen + 1 + n <= width:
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
            while n - start > width:
                out.append("".join(cs[start:start + width]))
                start += width
            cur = "".join(cs[start:])
            curlen = n - start
    if curlen > 0:
        out.append(cur)
    return out

def boxline(content: str, cl: int, width: int, align: str) -> str:
    pad = width - cl
    left = 0
    if align == "L":
        left = 0
    elif align == "R":
        left = pad
    else:
        left = pad // 2
    right = pad - left
    return "│ " + " " * left + content + " " * right + " │"

def main():
    data = read_all()
    lines = data.split("\n")
    head = lines[0].split()
    width = int(head[0])
    align = head[1]

    paras: list[list[str]] = []
    cur_words: list[str] = []
    total_words = 0
    total_chars = 0
    total_bytes = 0
    for i in range(1, len(lines)):
        ws = [x for x in lines[i].split(" ") if x != ""]
        if len(ws) == 0:
            if len(cur_words) > 0:
                paras.append(cur_words)
                cur_words = []
        else:
            for w in ws:
                cur_words.append(w)
                total_words += 1
                total_chars += clen(w)
                total_bytes += len(w)
    if len(cur_words) > 0:
        paras.append(cur_words)

    print("┌" + "─" * (width + 2) + "┐")
    for k in range(len(paras)):
        if k > 0:
            print(boxline("", 0, width, align))
        for ln in wrap(paras[k], width):
            print(boxline(ln, clen(ln), width, align))
    print("└" + "─" * (width + 2) + "┘")
    print(f"words={total_words} chars={total_chars} bytes={total_bytes}")

```