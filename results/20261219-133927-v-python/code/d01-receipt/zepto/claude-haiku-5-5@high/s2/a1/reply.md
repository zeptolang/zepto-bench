```zepto
# Receipt printer: aligned item lines, a rule, and money summary lines.

def group(n: int) -> str:
    s = str(n)
    out = ""
    cnt = 0
    i = len(s) - 1
    while i >= 0:
        out = s[i] + out
        cnt += 1
        if cnt % 3 == 0 and i > 0:
            out = "," + out
        i -= 1
    return out

def money(c: int) -> str:
    neg = c < 0
    a = c
    if neg:
        a = -c
    u = a // 100
    f = a % 100
    fs = str(f)
    if f < 10:
        fs = "0" + fs
    s = group(u) + "." + fs
    if neg:
        s = "-" + s
    return s

def padl(s: str, w: int) -> str:
    out = s
    while len(out) < w:
        out = " " + out
    return out

def padr(s: str, w: int) -> str:
    out = s
    while len(out) < w:
        out = out + " "
    return out

def sumline(label: str, amt: str) -> str:
    return padr(label, 50 - len(amt)) + amt

def main():
    lines: list[str] = []
    for l in read_lines():
        t = l.strip()
        if len(t) > 0:
            lines.append(t)
    n = int(lines[0])
    out: list[str] = []
    sub = 0
    for i in range(1, n + 1):
        parts = lines[i].split(" ")
        q = int(parts[0])
        p = int(parts[1])
        name = " ".join(parts[2:])
        line_total = q * p
        sub += line_total
        nm = name
        if len(nm) > 18:
            nm = nm[0:17] + "~"
        out.append(padr(nm, 18) + padl(str(q), 5) + padl(money(p), 11) + padl(money(line_total), 16))
    out.append("-" * 50)
    tail = lines[n + 1].split(" ")
    D = int(tail[0])
    A = int(tail[1])
    out.append(sumline("Subtotal", money(sub)))
    disc = 0
    if D != 0:
        absub = sub
        if sub < 0:
            absub = -sub
        pr = absub * D
        q2 = pr // 100
        if pr % 100 >= 50:
            q2 += 1
        if sub >= 0:
            disc = q2
        else:
            disc = -q2
        out.append(sumline("Discount " + str(D) + "%", money(-disc)))
    adj_str = ""
    if A >= 0:
        adj_str = "+" + money(A)
    else:
        adj_str = "-" + money(-A)
    out.append(sumline("Adjustment", adj_str))
    tot = sub - disc + A
    out.append(sumline("TOTAL", money(tot)))
    for line in out:
        print(line)

main()
```