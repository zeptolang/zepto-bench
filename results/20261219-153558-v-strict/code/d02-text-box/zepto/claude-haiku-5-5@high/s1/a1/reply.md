```zepto
import sys


def wrap(words: list[str], W: int) -> list[str]:
    out: list[str] = []
    cur: str = ""
    for w in words:
        n: int = len(w)
        if n <= W:
            if cur == "":
                cur = w
            elif len(cur) + 1 + n <= W:
                cur = cur + " " + w
            else:
                out.append(cur)
                cur = w
        else:
            if cur != "":
                out.append(cur)
                cur = ""
            rest: str = w
            while len(rest) > W:
                out.append(rest[:W])
                rest = rest[W:]
            cur = rest
    if cur != "":
        out.append(cur)
    return out


def utf8len(s: str) -> int:
    total: int = 0
    for ch in s:
        o: int = ord(ch)
        if o < 128:
            total += 1
        elif o < 2048:
            total += 2
        elif o < 65536:
            total += 3
        else:
            total += 4
    return total


def main() -> None:
    data: str = sys.stdin.read()
    lines: list[str] = data.split("\n")
    head: list[str] = lines[0].split()
    W: int = int(head[0])
    A: str = head[1]

    paragraphs: list[list[str]] = []
    cur_words: list[str] = []
    for line in lines[1:]:
        ws: list[str] = [w for w in line.split(" ") if w != ""]
        if len(ws) == 0:
            if len(cur_words) > 0:
                paragraphs.append(cur_words)
                cur_words = []
        else:
            cur_words.extend(ws)
    if len(cur_words) > 0:
        paragraphs.append(cur_words)

    nwords: int = 0
    nchars: int = 0
    nbytes: int = 0
    for p in paragraphs:
        for w in p:
            nwords += 1
            nchars += len(w)
            nbytes += utf8len(w)

    out: list[str] = []
    out.append("┌" + "─" * (W + 2) + "┐")
    first: bool = True
    for p in paragraphs:
        if not first:
            out.append("│ " + " " * W + " │")
        first = False
        for c in wrap(p, W):
            pad: int = W - len(c)
            left: int = 0
            if A == "R":
                left = pad
            elif A == "C":
                left = pad // 2
            right: int = pad - left
            out.append("│ " + " " * left + c + " " * right + " │")
    out.append("└" + "─" * (W + 2) + "┘")
    out.append(f"words={nwords} chars={nchars} bytes={nbytes}")
    print("\n".join(out))


main()
```