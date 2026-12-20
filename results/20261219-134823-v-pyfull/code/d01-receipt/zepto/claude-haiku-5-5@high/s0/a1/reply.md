```zepto
# Receipt printer: aligned item lines, subtotal, discount, adjustment and total.

def group(n: int) -> str:
    # Insert a comma between every group of three digits.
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
    s = group(a // 100) + "." + str(a % 100).zfill(2)
    if c < 0:
        return "-" + s
    return s

def summary(label: str, value: str) -> str:
    return label + value.rjust(50 - len(label))

def main():
    raw = read_lines()
    lines: list[str] = []
    for r in raw:
        t = r.strip()
        if t != "":
            lines.append(t)

    n = int(lines[0])
    subtotal = 0
    for i in range(n):
        line = lines[1 + i]
        sp = line.find(" ")
        q = int(line[:sp])
        rest = line[sp + 1:]
        sp2 = rest.find(" ")
        price = int(rest[:sp2])
        name = rest[sp2 + 1:]
        tot = q * price
        subtotal += tot
        shown = name
        if len(name) > 18:
            shown = name[:17] + "~"
        print(shown.ljust(18) + str(q).rjust(5) + money(price).rjust(11) + money(tot).rjust(16))

    print("-" * 50)

    last = lines[n + 1].split(" ")
    D = int(last[0])
    A = int(last[1])

    print(summary("Subtotal", money(subtotal)))

    disc = 0
    if D != 0:
        a = abs(subtotal) * D
        d = (a + 50) // 100
        if subtotal >= 0:
            disc = d
        else:
            disc = -d
        print(summary("Discount " + str(D) + "%", money(-disc)))

    sign = "+"
    if A < 0:
        sign = "-"
    print(summary("Adjustment", sign + money(abs(A))))

    total = subtotal - disc + A
    print(summary("TOTAL", money(total)))

main()
```