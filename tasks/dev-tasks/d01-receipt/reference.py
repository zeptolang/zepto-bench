import sys


def money(c: int) -> str:
    a = abs(c)
    return f"{'-' if c < 0 else ''}{a // 100:,}.{a % 100:02d}"


def solve(data: str) -> str:
    lines = data.split("\n")
    n = int(lines[0])
    out = []
    sub = 0
    for ln in lines[1 : n + 1]:
        q, p, name = ln.split(" ", 2)
        q, p = int(q), int(p)
        if len(name) > 18:
            name = name[:17] + "~"
        sub += q * p
        out.append(f"{name:<18}{q:>5}{money(p):>11}{money(q * p):>16}")
    d, a = map(int, lines[n + 1].split())
    out.append("-" * 50)
    disc = (abs(sub) * d + 50) // 100
    if sub < 0:
        disc = -disc

    def row(label, val):
        out.append(label + val.rjust(50 - len(label)))

    row("Subtotal", money(sub))
    if d:
        row(f"Discount {d}%", money(-disc))
    row("Adjustment", ("+" if a >= 0 else "") + money(a))
    row("TOTAL", money(sub - disc + a))
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    sys.stdout.write(solve(sys.stdin.read()))
