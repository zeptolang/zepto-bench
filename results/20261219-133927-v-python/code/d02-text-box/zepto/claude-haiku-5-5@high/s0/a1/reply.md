```zepto
# Text in a box: wrap text to width W, align each line, and draw a box around it.

def split_words(s: str) -> list[str]:
    res: list[str] = []
    for p in s.split(" "):
        if p != "":
            res.append(p)
    return res

def pad_line(content: str, n: int, w: int, align: str) -> str:
    pad = w - n
    if align == "L":
        return "│ " + content + " " * pad + " │"
    if align == "R":
        return "│ " + " " * pad + content + " │"
    left = pad // 2
    right = pad - left
    return "│ " + " " * left + content + " " * right + " │"

def main():
    data = read_all()
    lines = data.split("\n")
    hp = split_words(lines[0])
    W = int(hp[0])
    A = hp[1]

    # Collect paragraphs: groups of consecutive non-blank lines.
    paras: list[list[str]] = []
    cur_para: list[str] = []
    for i in range(1, len(lines)):
        ws = split_words(lines[i])
        if len(ws) == 0:
            if len(cur_para) > 0:
                paras.append(cur_para)
                cur_para = []
        else:
            for w in ws:
                cur_para.append(w)
    if len(cur_para) > 0:
        paras.append(cur_para)

    all_t: list[str] = []
    all_n: list[int] = []
    tw = 0
    tc = 0
    tb = 0

    for pi in range(len(paras)):
        if pi > 0:
            all_t.append("")
            all_n.append(0)
        cur = ""
        curlen = 0
        for word in paras[pi]:
            cs = list(word)
            wl = len(cs)
            tw += 1
            tc += wl
            tb += len(word)
            if wl <= W:
                if curlen == 0:
                    cur = word
                    curlen = wl
                elif curlen + 1 + wl <= W:
                    cur = cur + " " + word
                    curlen = curlen + 1 + wl
                else:
                    all_t.append(cur)
                    all_n.append(curlen)
                    cur = word
                    curlen = wl
            else:
                if curlen > 0:
                    all_t.append(cur)
                    all_n.append(curlen)
                    cur = ""
                    curlen = 0
                start = 0
                while wl - start > W:
                    piece = ""
                    for k in range(start, start + W):
                        piece += cs[k]
                    all_t.append(piece)
                    all_n.append(W)
                    start += W
                rest = ""
                for k in range(start, wl):
                    rest += cs[k]
                cur = rest
                curlen = wl - start
        if curlen > 0:
            all_t.append(cur)
            all_n.append(curlen)

    bar = "─" * (W + 2)
    print("┌" + bar + "┐")
    for i in range(len(all_t)):
        print(pad_line(all_t[i], all_n[i], W, A))
    print("└" + bar + "┘")
    print(f"words={tw} chars={tc} bytes={tb}")
```