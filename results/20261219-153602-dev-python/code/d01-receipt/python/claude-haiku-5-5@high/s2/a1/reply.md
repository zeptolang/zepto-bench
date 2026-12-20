```python
import sys


def money(c):
    neg = c < 0
    a = abs(c)
    u, f = divmod(a, 100)
    s = f"{u:,}.{f:02d}"
    return ('-' if neg and a != 0 else '') + s


def main():
    data = sys.stdin.read()
    lines = data.split('\n')
    lines = [l.rstrip('\r') for l in lines]
    n = int(lines[0].strip())
    out = []
    subtotal = 0
    for i in range(1, n + 1):
        line = lines[i]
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
    tail = ' '.join(lines[n + 1:]).split()
    D = int(tail[0])
    A = int(tail[1])

    out.append('-' * 50)

    def summary(label, amount_str):
        return label.ljust(50 - len(amount_str)) + amount_str

    out.append(summary('Subtotal', money(subtotal)))

    # discount: D% of subtotal, rounded half away from zero
    a = abs(subtotal) * D
    q = (a + 50) // 100
    sign = 0
    if subtotal * D > 0:
        sign = 1
    elif subtotal * D < 0:
        sign = -1
    disc = sign * q

    if D != 0:
        out.append(summary('Discount %d%%' % D, money(-disc)))

    adj_str = ('+' if A >= 0 else '-') + money(abs(A))
    out.append(summary('Adjustment', adj_str))

    total = subtotal - disc + A
    out.append(summary('TOTAL', money(total)))

    sys.stdout.write('\n'.join(out) + '\n')


main()
```