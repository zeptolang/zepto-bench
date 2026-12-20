import sys


def solve(data: str) -> str:
    first, _, text = data.partition("\n")
    w_s, align = first.split()
    W = int(w_s)
    paras = []
    cur = []
    for ln in text.split("\n"):
        words = [w for w in ln.split(" ") if w]
        if words:
            cur += words
        elif cur:
            paras.append(cur)
            cur = []
    if cur:
        paras.append(cur)
    body = []
    nw = nc = nb = 0
    for i, p in enumerate(paras):
        if i:
            body.append("")
        line = ""
        for w in p:
            nw += 1
            nc += len(w)
            nb += len(w.encode("utf-8"))
            if len(w) > W:
                if line:
                    body.append(line)
                while len(w) > W:
                    body.append(w[:W])
                    w = w[W:]
                line = w
            elif not line:
                line = w
            elif len(line) + 1 + len(w) <= W:
                line += " " + w
            else:
                body.append(line)
                line = w
        body.append(line)
    out = ["┌" + "─" * (W + 2) + "┐"]
    for ln in body:
        pad = W - len(ln)
        left = {"L": 0, "R": pad, "C": pad // 2}[align]
        out.append("│ " + " " * left + ln + " " * (pad - left) + " │")
    out.append("└" + "─" * (W + 2) + "┘")
    out.append(f"words={nw} chars={nc} bytes={nb}")
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stdout.write(solve(sys.stdin.read()))
