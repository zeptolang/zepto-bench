```zepto
# Receipt printer: formats item lines, a dashed rule and the summary block.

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
    s = group(u)
    if c < 0:
        return f"-{s}.{f:02d}"
    return f"{s}.{f:02d}"

def main():
    lines = read_lines()
    n = int(lines[0].strip())
    subtotal = 0
    out: list[str] = []
    for i in range(n):
        line = lines[i + 1].strip()
        sp = line.find(" ")
        qty = int(line[:sp])
        rest = line[sp + 1:]
        sp2 = rest.find(" ")
        price = int(rest[:sp2])
        name = rest[sp2 + 1:]
        lt = qty * price
        subtotal += lt
        if len(name) > 18:
            shown = name[:17] + "~"
        else:
            shown = name
        row = shown.ljust(18) + str(qty).rjust(5) + money(price).rjust(11) + money(lt).rjust(16)
        out.append(row)
    out.append("-" * 50)
    last = lines[n + 1].split()
    D = int(last[0])
    A = int(last[1])
    out.append("Subtotal".ljust(8) + money(subtotal).rjust(42))
    disc = 0
    if D != 0:
        num = subtotal * D
        disc = (abs(num) + 50) // 100
        if num < 0:
            disc = -disc
        label = f"Discount {D}%"
        out.append(label.ljust(50 - len(money(-disc))) + money(-disc))
    if A >= 0:
        adj = "+" + money(A)
    else:
        adj = money(A)
    out.append("Adjustment".ljust(50 - len(adj)) + adj)
    total = subtotal - disc + A
    tt = money(total)
    out.append("TOTAL".ljust(50 - len(tt)) + tt)
    for row in out:
        print(row)

main()
```