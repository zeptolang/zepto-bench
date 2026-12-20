```python
import sys

M64 = 1 << 64
MASK = M64 - 1
MIN = -(1 << 63)
MAX = (1 << 63) - 1


def wrap(v):
    v &= MASK
    if v >= (1 << 63):
        v -= M64
    return v


def main():
    data = sys.stdin.read().split('\n')
    regs = {c: 0 for c in 'abcdefghijklmnopqrstuvwxyz'}
    mode = 'trap'
    out = []
    errs = 0

    def val(t):
        if t in regs:
            return regs[t]
        return int(t)

    for n, line in enumerate(data, 1):
        parts = line.split()
        if not parts:
            continue
        op = parts[0]

        if op == 'mode':
            mode = parts[1]
            continue
        if op == 'print':
            out.append(str(regs[parts[1]]))
            continue
        if op == 'hex':
            out.append(format(regs[parts[1]] & MASK, '016x'))
            continue

        r = parts[1]

        if op == 'set':
            regs[r] = val(parts[2])
            continue
        if op == 'shl':
            k = int(parts[2])
            regs[r] = wrap((regs[r] & MASK) << k)
            continue
        if op == 'shr':
            k = int(parts[2])
            regs[r] = regs[r] >> k
            continue
        if op == 'and':
            regs[r] = regs[r] & val(parts[2])
            continue
        if op == 'xor':
            regs[r] = regs[r] ^ val(parts[2])
            continue

        # Operations that may overflow / divide
        exact = None
        if op == 'neg':
            exact = -regs[r]
        elif op in ('add', 'sub', 'mul'):
            x = val(parts[2])
            a = regs[r]
            if op == 'add':
                exact = a + x
            elif op == 'sub':
                exact = a - x
            else:
                exact = a * x
        elif op in ('div', 'rem'):
            x = val(parts[2])
            if x == 0:
                out.append(f"line {n}: division by zero")
                errs += 1
                continue
            a = regs[r]
            q = abs(a) // abs(x)
            if (a < 0) != (x < 0):
                q = -q
            if op == 'div':
                exact = q
            else:
                exact = a - x * q
                # never overflows; store directly
                regs[r] = exact
                continue
        else:
            continue

        if MIN <= exact <= MAX:
            regs[r] = exact
        elif mode == 'wrap':
            regs[r] = wrap(exact)
        elif mode == 'sat':
            regs[r] = MAX if exact > MAX else MIN
        else:
            out.append(f"line {n}: overflow")
            errs += 1

    out.append(f"errors: {errs}")
    sys.stdout.write('\n'.join(out) + '\n')


if __name__ == '__main__':
    main()
    sys.exit(0)
```