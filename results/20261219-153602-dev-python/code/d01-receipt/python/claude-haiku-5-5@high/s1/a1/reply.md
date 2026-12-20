```python
import sys


def money(c):
    sign = '-' if c < 0 else ''
    a = abs(c)
    return sign + f"{a // 100:,}.{a % 100:02d}"


def main():
    data = sys.stdin.read().split('\n')
    data = [line.rstrip('\r') for line in data]
    idx = 0
    # skip leading empty lines, if any
    while idx < len(data) and data[idx].strip() == '':
        idx += 1
    n = int(data[idx].strip())
    idx += 1

    items = []
    for _ in range(n):
        line = data[idx]
        idx += 1
        parts = line.split(' ', 2)
        qty = int(parts[0])
        price = int(parts[1])
        name = parts[2]
        items.append((qty, price, name))

    # last line with D and A
    while idx < len(data) and data[idx].strip() == '':
        idx += 1
    tail = data[idx].split()
    D = int(tail[0])
    A = int(tail[1])

    out = []
    subtotal = 0
    for qty, price, name in items:
        total = qty * price
        subtotal += total
        if len(name) > 18:
            nm = name[:17] + '~'
        else:
            nm = name.ljust(18)
        line = nm + f"{qty:>5}" + f"{money(price):>11}" + f"{money(total):>16}"
        out.append(line)

    out.append('-' * 50)

    def summary(label, amount_str):
        return label + amount_str.rjust(50 - len(label))

    out.append(summary("Subtotal", money(subtotal)))

    num = subtotal * D
    m = (abs(num) + 50) // 100
    disc = m if num >= 0 else -m

    if D != 0:
        label = f"Discount {D}%"
        out.append(summary(label, money(-disc)))

    adj_str = ('+' if A >= 0 else '') + money(A)
    out.append(summary("Adjustment", adj_str))

    total = subtotal - disc + A
    out.append(summary("TOTAL", money(total)))

    sys.stdout.write('\n'.join(out) + '\n')


if __name__ == '__main__':
    main()
```