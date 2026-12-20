```python
import sys

MIN = -(1 << 63)
MAX = (1 << 63) - 1
M = 1 << 64
UMASK = M - 1
LETTERS = "abcdefghijklmnopqrstuvwxyz"


def wrap(v):
    return ((v + (1 << 63)) % M) - (1 << 63)


def clamp(v):
    if v > MAX:
        return MAX
    if v < MIN:
        return MIN
    return v


def to_signed(u):
    u &= UMASK
    if u >= (1 << 63):
        u -= M
    return u


def main():
    data = sys.stdin.read().split("\n")
    regs = [0] * 26
    mode = "trap"
    out = []
    err = 0

    def val(t):
        if t[0] in LETTERS:
            return regs[ord(t[0]) - 97]
        return int(t)

    def store(r, exact, lineno):
        nonlocal err
        if MIN <= exact <= MAX:
            regs[r] = exact
            return
        if mode == "trap":
            out.append("line %d: overflow" % lineno)
            err += 1
        elif mode == "wrap":
            regs[r] = wrap(exact)
        else:
            regs[r] = clamp(exact)

    def divzero(lineno):
        nonlocal err
        out.append("line %d: division by zero" % lineno)
        err += 1

    for idx, raw in enumerate(data):
        lineno = idx + 1
        line = raw.strip()
        if not line:
            continue
        parts = line.split()
        cmd = parts[0]

        if cmd == "mode":
            mode = parts[1]
        elif cmd == "set":
            r = ord(parts[1][0]) - 97
            regs[r] = val(parts[2])
        elif cmd in ("add", "sub", "mul"):
            r = ord(parts[1][0]) - 97
            a = regs[r]
            b = val(parts[2])
            if cmd == "add":
                ex = a + b
            elif cmd == "sub":
                ex = a - b
            else:
                ex = a * b
            store(r, ex, lineno)
        elif cmd == "div" or cmd == "rem":
            r = ord(parts[1][0]) - 97
            a = regs[r]
            b = val(parts[2])
            if b == 0:
                divzero(lineno)
                continue
            q = abs(a) // abs(b)
            if (a < 0) != (b < 0):
                q = -q
            if cmd == "div":
                store(r, q, lineno)
            else:
                regs[r] = a - b * q
        elif cmd == "neg":
            r = ord(parts[1][0]) - 97
            store(r, -regs[r], lineno)
        elif cmd == "shl":
            r = ord(parts[1][0]) - 97
            k = int(parts[2])
            regs[r] = to_signed((regs[r] << k) & UMASK)
        elif cmd == "shr":
            r = ord(parts[1][0]) - 97
            k = int(parts[2])
            regs[r] = regs[r] >> k
        elif cmd == "and":
            r = ord(parts[1][0]) - 97
            b = val(parts[2])
            regs[r] = regs[r] & b
        elif cmd == "xor":
            r = ord(parts[1][0]) - 97
            b = val(parts[2])
            regs[r] = regs[r] ^ b
        elif cmd == "print":
            r = ord(parts[1][0]) - 97
            out.append(str(regs[r]))
        elif cmd == "hex":
            r = ord(parts[1][0]) - 97
            out.append(format(regs[r] & UMASK, "016x"))

    out.append("errors: %d" % err)
    sys.stdout.write("\n".join(out) + "\n")


main()
```