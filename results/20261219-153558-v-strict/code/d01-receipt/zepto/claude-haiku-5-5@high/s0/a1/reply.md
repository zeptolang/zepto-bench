```zepto
import sys

def fmt(c: int) -> str:
    neg: bool = c < 0
    a: int = abs(c)
    units: int = a // 100
    cents: int = a % 100
    digits: str = str(units)
    res: str = ""
    for i in range(len(digits)):
        ch: str = digits[len(digits) - 1 - i]
        if i > 0 and i % 3 == 0:
            res = "," + res
        res = ch + res
    s: str = res + "." + f"{cents:02d}"
    if neg and a != 0:
        return "-" + s
    return s

def sumline(label: str, amt: str) -> str:
    return label + " " * (50 - len(label) - len(amt)) + amt

def main() -> None:
    lines: list[str] = sys.stdin.read().splitlines()
    n: int = int(lines[0].strip())
    subtotal: int = 0
    for i in range(1, n + 1):
        parts: list[str] = lines[i].split(" ", 2)
        qty: int = int(parts[0])
        price: int = int(parts[1])
        name: str = parts[2]
        if len(name) > 18:
            name = name[:17] + "~"
        total: int = qty * price
        subtotal += total
        print(f"{name:<18}{qty:>5}{fmt(price):>11}{fmt(total):>16}")
    print("-" * 50)
    last: list[str] = lines[n + 1].split()
    d: int = int(last[0])
    adj: int = int(last[1])
    disc_num: int = subtotal * d
    mag: int = abs(disc_num)
    disc_abs: int = (mag + 50) // 100
    disc: int = disc_abs
    if disc_num < 0:
        disc = -disc_abs
    print(sumline("Subtotal", fmt(subtotal)))
    if d != 0:
        print(sumline(f"Discount {d}%", fmt(-disc)))
    adj_s: str = fmt(adj)
    if adj >= 0:
        adj_s = "+" + fmt(adj)
    print(sumline("Adjustment", adj_s))
    grand: int = subtotal - disc + adj
    print(sumline("TOTAL", fmt(grand)))

main()
```