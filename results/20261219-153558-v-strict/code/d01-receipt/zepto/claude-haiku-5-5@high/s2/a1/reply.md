```zepto
import sys


def group(n: int) -> str:
    s = str(n)
    out = ""
    count = 0
    i = len(s) - 1
    while i >= 0:
        out = s[i] + out
        count += 1
        if count % 3 == 0 and i > 0:
            out = "," + out
        i -= 1
    return out


def money(c: int) -> str:
    a = abs(c)
    u = a // 100
    f = a % 100
    fs = str(f)
    if f < 10:
        fs = "0" + fs
    s = group(u) + "." + fs
    if c < 0:
        return "-" + s
    return s


def lpad(s: str, w: int) -> str:
    return " " * (w - len(s)) + s


def line2(label: str, amt: str) -> str:
    return label + " " * (50 - len(label) - len(amt)) + amt


def main() -> None:
    lines = sys.stdin.read().splitlines()
    n = int(lines[0].strip())
    rows: list[str] = []
    subtotal = 0
    for i in range(n):
        line = lines[1 + i]
        parts = line.split(" ", 2)
        qty = int(parts[0])
        price = int(parts[1])
        name = parts[2]
        total = qty * price
        subtotal += total
        if len(name) > 18:
            shown = name[:17] + "~"
        else:
            shown = name + " " * (18 - len(name))
        row = shown + lpad(str(qty), 5) + lpad(money(price), 11) + lpad(money(total), 16)
        rows.append(row)
    last = lines[n + 1].split()
    D = int(last[0])
    A = int(last[1])

    rows.append("-" * 50)
    rows.append(line2("Subtotal", money(subtotal)))
    d: int = 0
    if D != 0:
        p = subtotal * D
        if p >= 0:
            d = (p + 50) // 100
        else:
            d = -((-p + 50) // 100)
        rows.append(line2("Discount " + str(D) + "%", money(-d)))
    if A >= 0:
        adj = "+" + money(A)
    else:
        adj = money(A)
    rows.append(line2("Adjustment", adj))
    total_amt = subtotal - d + A
    rows.append(line2("TOTAL", money(total_amt)))

    for r in rows:
        print(r)


main()
```