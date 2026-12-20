```zepto
# Text in a box: wrap text to width W and draw a box around it.

def clen(s: str) -> int:
    return len(list(s))

def wrap(words: list[str], w: int) -> list[str]:
    out: list[str] = []
    cur = ""
    curn = 0
    for word in words:
        chars = list(word)
        n = len(chars)
        if n <= w:
            if curn == 0:
                cur = word
                curn = n
            elif curn + 1 + n <= w:
                cur = cur + " " + word
                curn = curn + 1 + n
            else:
                out.append(cur)
                cur = word
                curn = n
        else:
            if curn > 0:
                out.append(cur)
                cur = ""
                curn = 0
            start = 0
            while n - start > w:
                out.append("".join(chars[start:start + w]))
                start += w
            cur = "".join(chars[start:])
            curn = n - start
    if curn > 0:
        out.append(cur)
    return out

def boxline(s: str, w: int, a: str) -> str:
    n = clen(s)
    pad = w - n
    body = s
    if a == "L":
        body = s + " " * pad
    elif a == "R":
        body = " " * pad + s
    else:
        left = pad // 2
        right = pad - left
        body = " " * left + s + " " * right
    return "│ " + body + " │"

def main():
    data = read_all()
    lines = data.split("\n")
    head = [p for p in lines[0].split(" ") if p != ""]
    W = int(head[0])
    a = head[1]
    paras: list[list[str]] = []
    cur: list[str] = []
    words_total = 0
    chars_total = 0
    bytes_total = 0
    for line in lines[1:]:
        if line.replace(" ", "") == "":
            if len(cur) > 0:
                paras.append(cur)
                cur = []
        else:
            for word in line.split(" "):
                if word != "":
                    cur.append(word)
                    words_total += 1
                    chars_total += clen(word)
                    bytes_total += len(word)
    if len(cur) > 0:
        paras.append(cur)

    border = "─" * (W + 2)
    print("┌" + border + "┐")
    first = True
    for para in paras:
        if not first:
            print("│ " + " " * W + " │")
        first = False
        for ln in wrap(para, W):
            print(boxline(ln, W, a))
    print("└" + border + "┘")
    print(f"words={words_total} chars={chars_total} bytes={bytes_total}")
```