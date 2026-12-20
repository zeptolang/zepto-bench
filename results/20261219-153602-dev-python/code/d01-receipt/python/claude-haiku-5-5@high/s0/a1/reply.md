```python
import sys


def money(c):
    sign = '-' if c < 0 else ''
    a = abs(c)
    units = a // 100
    frac = a % 100
    return f"{sign}{units:,}.{frac:02d}"


def main():
    data = sys.stdin.read().split('\n')
    n = int(data[0].strip())
    out = []
    subtotal = 0
    for i in range(n):
        line = data[1 + i].rstrip('\r')
        parts = line.split(' ', 2)
        qty = int(parts[0])
        price = int(parts[1])
        name = parts[2]
        total = qty * price
        subtotal += total
        if len(name) > 18:
            nm = name[:17] + '~'
        else:
            nm = name.ljust(18)
        out.append(
            nm
            + str(qty).rjust(5)
            + money(price).rjust(11)
            + money(total).rjust(16)
        )
    out.append('-' * 50)

    rest = '\n'.join(data[n + 1:]).split()
    D = int(rest[0])
    A = int(rest[1])

    def summary(label, amount_str):
        pad = 50 - len(label) - len(amount_str)
        if pad < 1:
            pad = 1
        return label + ' ' * pad + amount_str

    out.append(summary("Subtotal", money(subtotal)))

    # discount = D% of subtotal, rounded half away from zero
    num = subtotal * D
    sign = -1 if num < 0 else 1
    a = abs(num)
    q = (2 * a + 100) // 200
    disc = sign * q

    if D != 0:
        out.append(summary(f"Discount {D}%", money(-disc)))

    if A >= 0:
        adj_str = '+' + money(A)
    else:
        adj_str = money(A)
    out.append(summary("Adjustment", adj_str))

    total = subtotal - disc + A
    out.append(summary("TOTAL", money(total)))

    sys.stdout.write('\n'.join(out) + '\n')


main()
```