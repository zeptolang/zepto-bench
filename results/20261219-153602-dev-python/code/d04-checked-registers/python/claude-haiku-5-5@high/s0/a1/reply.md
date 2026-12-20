```python
import sys

MIN = -(1 << 63)
MAX = (1 << 63) - 1
HALF = 1 << 63
MASK = (1 << 64) - 1


def wrap(v):
    return ((v + HALF) & MASK) - HALF


def sat(v):
    if v > MAX:
        return MAX
    if v < MIN:
        return MIN
    return v


def tdiv(a, b):
    q = abs(a) // abs(b)
    if (a < 0) != (b < 0):
        q = -q
    return q


def main():
    data = sys.stdin.read().split("\n")
    regs = {chr(c): 0 for c in range(ord('a'), ord('z') + 1)}
    mode = "trap"
    out = []
    errors = 0

    def getval(tok):
        if tok.isalpha() and len(tok) == 1:
            return regs[tok]
        return int(tok)

    def settle(line_no, reg, exact):
        nonlocal errors
        if MIN <= exact <= MAX:
            regs[reg] = exact
        elif mode == "trap":
            out.append("line %d: overflow" % line_no)
            errors += 1
        elif mode == "wrap":
            regs[reg] = wrap(exact)
        else:
            regs[reg] = sat(exact)

    line_no = 0
    for raw in data:
        line_no += 1
        line = raw.strip()
        if not line:
            continue
        parts = line.split()
        op = parts[0]
        if op == "mode":
            mode = parts[1]
        elif op == "set":
            r = parts[1]
            regs[r] = getval(parts[2])
        elif op in ("add", "sub", "mul"):
            r = parts[1]
            a = regs[r]
            b = getval(parts[2])
            if op == "add":
                ex = a + b
            elif op == "sub":
                ex = a - b
            else:
                ex = a * b
            settle(line_no, r, ex)
        elif op == "div":
            r = parts[1]
            a = regs[r]
            b = getval(parts[2])
            if b == 0:
                out.append("line %d: division by zero" % line_no)
                errors += 1
            else:
                settle(line_no, r, tdiv(a, b))
        elif op == "rem":
            r = parts[1]
            a = regs[r]
            b = getval(parts[2])
            if b == 0:
                out.append("line %d: division by zero" % line_no)
                errors += 1
            else:
                q = tdiv(a, b)
                regs[r] = a - b * q
        elif op == "neg":
            r = parts[1]
            settle(line_no, r, -regs[r])
        elif op == "shl":
            r = parts[1]
            k = int(parts[2])
            v = ((regs[r] & MASK) << k) & MASK
            regs[r] = wrap(v)
        elif op == "shr":
            r = parts[1]
            k = int(parts[2])
            regs[r] = regs[r] >> k
        elif op == "and":
            r = parts[1]
            regs[r] = regs[r] & getval(parts[2])
        elif op == "xor":
            r = parts[1]
            regs[r] = regs[r] ^ getval(parts[2])
        elif op == "print":
            out.append(str(regs[parts[1]]))
        elif op == "hex":
            out.append(format(regs[parts[1]] & MASK, "016x"))
        else:
            pass

    out.append("errors: %d" % errors)
    sys.stdout.write("\n".join(out) + "\n")


main()
```