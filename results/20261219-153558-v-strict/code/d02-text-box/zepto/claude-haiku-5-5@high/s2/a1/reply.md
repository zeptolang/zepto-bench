```zepto
import sys


def utf8_len(s: str) -> int:
    total: int = 0
    for c in s:
        o: int = ord(c)
        if o < 128:
            total += 1
        elif o < 2048:
            total += 2
        elif o < 65536:
            total += 3
        else:
            total += 4
    return total


def wrap_para(words: list[str], w: int) -> list[str]:
    out: list[str] = []
    cur: str = ""
    for word in words:
        n: int = len(word)
        if n <= w:
            if cur == "":
                cur = word
            elif len(cur) + 1 + n <= w:
                cur = cur + " " + word
            else:
                out.append(cur)
                cur = word
        else:
            if cur != "":
                out.append(cur)
                cur = ""
            rest: str = word
            while len(rest) > w:
                out.append(rest[:w])
                rest = rest[w:]
            cur = rest
    if cur != "":
        out.append(cur)
    return out


def row(content: str, w: int, a: str) -> str:
    pad: int = w - len(content)
    left: int = 0
    if a == "L":
        left = 0
    elif a == "R":
        left = pad
    else:
        left = pad // 2
    right: int = pad - left
    return "│ " + " " * left + content + " " * right + " │"


def main() -> None:
    data: str = sys.stdin.read()
    lines: list[str] = data.split("\n")
    head: list[str] = [t for t in lines[0].split(" ") if t != ""]
    w: int = int(head[0])
    a: str = head[1]

    paragraphs: list[list[str]] = []
    cur: list[str] = []
    for line in lines[1:]:
        ws: list[str] = [t for t in line.split(" ") if t != ""]
        if len(ws) == 0:
            if len(cur) > 0:
                paragraphs.append(cur)
                cur = []
        else:
            for t in ws:
                cur.append(t)
    if len(cur) > 0:
        paragraphs.append(cur)

    out: list[str] = []
    out.append("┌" + "─" * (w + 2) + "┐")

    total_words: int = 0
    total_chars: int = 0
    total_bytes: int = 0
    first: bool = True
    for para in paragraphs:
        if not first:
            out.append(row("", w, a))
        first = False
        for t in para:
            total_words += 1
            total_chars += len(t)
            total_bytes += utf8_len(t)
        for ln in wrap_para(para, w):
            out.append(row(ln, w, a))

    out.append("└" + "─" * (w + 2) + "┘")
    out.append(f"words={total_words} chars={total_chars} bytes={total_bytes}")
    print("\n".join(out))


main()
```