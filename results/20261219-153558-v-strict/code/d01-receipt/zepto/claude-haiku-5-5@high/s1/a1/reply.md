```zepto
import sys

class Item:
    name: str
    qty: int
    price: int

def money(c: int) -> str:
    neg: bool = c < 0
    a: int = abs(c)
    units: int = a // 100
    frac: int = a % 100
    digits: str = str(units)
    n: int = len(digits)
    out: str = ""
    for i in range(n):
        if i > 0 and (n - i) % 3 == 0:
            out += ","
        out += digits[i]
    sign: str = "-" if neg else ""
    fr: str = f"{frac:02d}"
    return sign + out + "." + fr

def half_up_div100(num: int) -> int:
    if num >= 0:
        return (num + 50) // 100
    return -((-num + 50) // 100)

def summary(label: str, amt: str) -> str:
    pad: int = 50 - len(label) - len(amt)
    return label + " " * pad + amt

def main() -> None:
    lines: list[str] = sys.stdin.read().splitlines()
    n: int = int(lines[0].strip())
    items: list[Item] = []
    for i in range(n):
        ln: str = lines[1 + i].strip()
        parts: list[str] = ln.split(" ", 2)
        items.append(Item(parts[2], int(parts[0]), int(parts[1])))
    fin: list[str] = lines[n + 1].split()
    D: int = int(fin[0])
    A: int = int(fin[1])

    out: list[str] = []
    subtotal: int = 0
    for it in items:
        tot: int = it.qty * it.price
        subtotal += tot
        nm: str = it.name
        if len(nm) > 18:
            nm = nm[:17] + "~"
        qs: str = f"{it.qty:>5}"
        up: str = f"{money(it.price):>11}"
        tt: str = f"{money(tot):>16}"
        nmf: str = f"{nm:<18}"
        out.append(nmf + qs + up + tt)

    out.append("-" * 50)
    out.append(summary("Subtotal", money(subtotal)))
    d: int = half_up_div100(subtotal * D)
    if D != 0:
        out.append(summary("Discount " + str(D) + "%", money(-d)))
    adj_s: str = money(A) if A < 0 else "+" + money(A)
    out.append(summary("Adjustment", adj_s))
    total: int = subtotal - d + A
    out.append(summary("TOTAL", money(total)))

    for ln2 in out:
        print(ln2)

main()
```