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

def format_line(s: str, w: int, a: str) -> str:
    pad: int = w - len(s)
    left: int = 0
    if a == "R":
        left = pad
    elif a == "C":
        left = pad // 2
    right: int = pad - left
    return "│ " + " " * left + s + " " * right + " │"

def main() -> None:
    data: str = sys.stdin.read()
    lines: list[str] = data.split("\n")
    hp: list[str] = [p for p in lines[0].split(" ") if p != ""]
    w: int = int(hp[0])
    a: str = hp[1]
    paras: list[list[str]] = []
    cur_words: list[str] = []
    for line in lines[1:]:
        ws: list[str] = [p for p in line.split(" ") if p != ""]
        if len(ws) == 0:
            if len(cur_words) > 0:
                paras.append(cur_words)
                cur_words = []
        else:
            cur_words.extend(ws)
    if len(cur_words) > 0:
        paras.append(cur_words)

    out: list[str] = []
    border: str = "─" * (w + 2)
    out.append("┌" + border + "┐")
    total_words: int = 0
    total_chars: int = 0
    total_bytes: int = 0
    for pi in range(len(paras)):
        if pi > 0:
            out.append("│" + " " * (w + 2) + "│")
        for word in paras[pi]:
            total_words += 1
            total_chars += len(word)
            total_bytes += utf8_len(word)
        for s in wrap_para(paras[pi], w):
            out.append(format_line(s, w, a))
    out.append("└" + border + "┘")
    out.append("words=" + str(total_words) + " chars=" + str(total_chars) + " bytes=" + str(total_bytes))
    print("\n".join(out))

main()
```