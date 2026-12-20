```python
import sys


def wrap(words, W):
    res = []
    cur = ""
    for w in words:
        n = len(w)
        if n <= W:
            if cur == "":
                cur = w
            elif len(cur) + 1 + n <= W:
                cur += " " + w
            else:
                res.append(cur)
                cur = w
        else:
            if cur != "":
                res.append(cur)
                cur = ""
            i = 0
            while n - i > W:
                res.append(w[i:i + W])
                i += W
            cur = w[i:]
    if cur != "":
        res.append(cur)
    return res


def main():
    data = sys.stdin.buffer.read().decode("utf-8")
    nl = data.find("\n")
    if nl == -1:
        first = data
        text = ""
    else:
        first = data[:nl]
        text = data[nl + 1:]
    parts = first.split()
    W = int(parts[0])
    A = parts[1] if len(parts) > 1 else "L"

    paragraphs = []
    current = None  # list of words for the open paragraph
    for line in text.split("\n"):
        lw = [x for x in line.split(" ") if x]
        if lw:
            if current is None:
                current = []
            current.extend(lw)
        else:
            if current is not None:
                paragraphs.append(current)
                current = None
    if current is not None:
        paragraphs.append(current)

    all_words = []
    for p in paragraphs:
        all_words.extend(p)

    wcount = len(all_words)
    ccount = sum(len(w) for w in all_words)
    bcount = sum(len(w.encode("utf-8")) for w in all_words)

    out = []
    out.append("┌" + "─" * (W + 2) + "┐")

    def fmt(s):
        l = W - len(s)
        if A == "R":
            left = l
        elif A == "C":
            left = l // 2
        else:
            left = 0
        right = l - left
        return "│ " + " " * left + s + " " * right + " │"

    blank_line = "│ " + " " * W + " │"
    for idx, p in enumerate(paragraphs):
        if idx > 0:
            out.append(blank_line)
        for s in wrap(p, W):
            out.append(fmt(s))

    out.append("└" + "─" * (W + 2) + "┘")
    out.append(f"words={wcount} chars={ccount} bytes={bcount}")

    sys.stdout.buffer.write(("\n".join(out) + "\n").encode("utf-8"))


main()
```