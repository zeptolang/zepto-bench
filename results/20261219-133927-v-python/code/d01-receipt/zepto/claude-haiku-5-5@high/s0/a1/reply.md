```zepto
# Receipt printer: aligned item lines, a dash rule, and summary lines.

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
    neg = c < 0
    a = c
    if neg:
        a = -c
    units = a // 100
    frac = a % 100
    sign = ""
    if neg:
        sign = "-"
    return sign + group(units) + "." + f"{frac:02d}"

def tokens(s: str) -> list[str]:
    out: list[str] = []
    for t in s.split(" "):
        if t != "":
            out.append(t)
    return out

def pct(s: int, d: int) -> int:
    a = s
    if a < 0:
        a = -a
    r = (a * d + 50) // 100
    if s < 0:
        return -r
    return r

def line2(label: str, amt: str) -> str:
    pad = 50 - len(label) - len(amt)
    return label + " " * pad + amt

def main():
    lines: list[str] = []
    for l in read_lines():
        t = l.strip()
        if t != "":
            lines.append(t)
    n = int(lines[0])
    subtotal = 0
    for i in range(n):
        parts = lines[i + 1].split(" ")
        qty = int(parts[0])
        price = int(parts[1])
        name = " ".join(parts[2:])
        tot = qty * price
        subtotal += tot
        nm = name
        if len(name) > 18:
            nm = name[0:17] + "~"
        ps = money(price)
        ts = money(tot)
        print(f"{nm:<18}{qty:>5}{ps:>11}{ts:>16}")
    print("-" * 50)
    last = tokens(lines[n + 1])
    d = int(last[0])
    adj = int(last[1])
    print(line2("Subtotal", money(subtotal)))
    disc = pct(subtotal, d)
    if d != 0:
        label = "Discount " + str(d) + "%"
        print(line2(label, money(-disc)))
    adjs = ""
    if adj >= 0:
        adjs = "+" + money(adj)
    else:
        adjs = money(adj)
    print(line2("Adjustment", adjs))
    total = subtotal - disc + adj
    print(line2("TOTAL", money(total)))

main()
```