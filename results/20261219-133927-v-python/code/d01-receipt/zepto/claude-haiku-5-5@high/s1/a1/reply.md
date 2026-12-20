```zepto
# Receipt printer: fixed-width item lines, a dashed rule, and summary lines.

def pad_left(s: str, w: int) -> str:
    if len(s) >= w:
        return s
    return " " * (w - len(s)) + s

def pad_right(s: str, w: int) -> str:
    if len(s) >= w:
        return s
    return s + " " * (w - len(s))

# Groups the digits of a non-negative integer with commas.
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

# Money format for an amount in cents.
def money(c: int) -> str:
    neg = c < 0
    a = c
    if neg:
        a = -c
    ip = a // 100
    fp = a % 100
    fs = str(fp)
    if fp < 10:
        fs = "0" + fs
    s = group(ip) + "." + fs
    if neg:
        return "-" + s
    return s

# A label on the left and an amount on the right, 50 columns in total.
def summary_line(label: str, amt: str) -> str:
    return label + pad_left(amt, 50 - len(label))

def main():
    lines = read_lines()
    n = int(lines[0].strip())
    subtotal = 0
    for i in range(n):
        line = lines[1 + i].strip()
        parts = line.split(" ")
        qty = int(parts[0])
        price = int(parts[1])
        name = ""
        for k in range(2, len(parts)):
            if k > 2:
                name += " "
            name += parts[k]
        shown = name
        if len(name) > 18:
            shown = name[0:17] + "~"
        total = qty * price
        subtotal += total
        row = pad_right(shown, 18) + pad_left(str(qty), 5) + pad_left(money(price), 11) + pad_left(money(total), 16)
        print(row)

    print("-" * 50)

    last = lines[n + 1].strip().split(" ")
    D = int(last[0])
    A = int(last[1])

    # Discount: D percent of the subtotal, rounded half away from zero.
    prod = subtotal * D
    disc = 0
    if prod >= 0:
        disc = (prod + 50) // 100
    else:
        disc = -((-prod + 50) // 100)

    print(summary_line("Subtotal", money(subtotal)))
    if D != 0:
        print(summary_line("Discount " + str(D) + "%", money(-disc)))
    adj_str = money(A)
    if A >= 0:
        adj_str = "+" + money(A)
    print(summary_line("Adjustment", adj_str))
    grand = subtotal - disc + A
    print(summary_line("TOTAL", money(grand)))

main()
```