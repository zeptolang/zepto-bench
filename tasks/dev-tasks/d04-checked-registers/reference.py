import sys

MIN, MAX = -(2**63), 2**63 - 1


def wrap(v: int) -> int:
    return (v - MIN) % 2**64 + MIN


def solve(data: str) -> str:
    regs = {chr(97 + i): 0 for i in range(26)}
    mode = "trap"
    out = []
    errors = 0
    for n, line in enumerate(data.split("\n"), 1):
        t = line.split()
        if not t:
            continue
        op = t[0]
        if op == "mode":
            mode = t[1]
            continue
        r = t[1]
        v = regs[r]
        if op == "print":
            out.append(str(v))
            continue
        if op == "hex":
            out.append(f"{v % 2**64:016x}")
            continue
        x = 0
        if len(t) > 2:
            x = regs[t[2]] if t[2] in regs else int(t[2])
        if op == "set":
            v = x
        elif op == "add":
            v += x
        elif op == "sub":
            v -= x
        elif op == "mul":
            v *= x
        elif op == "neg":
            v = -v
        elif op in ("div", "rem"):
            if x == 0:
                out.append(f"line {n}: division by zero")
                errors += 1
                continue
            q = abs(v) // abs(x)
            if (v < 0) != (x < 0):
                q = -q
            v = q if op == "div" else v - q * x
        elif op == "shl":
            v = wrap(v << x)
        elif op == "shr":
            v >>= x
        elif op == "and":
            v &= x
        elif op == "xor":
            v ^= x
        if not MIN <= v <= MAX:
            if mode == "trap":
                out.append(f"line {n}: overflow")
                errors += 1
                continue
            v = wrap(v) if mode == "wrap" else MAX if v > MAX else MIN
        regs[r] = v
    out.append(f"errors: {errors}")
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    sys.stdout.write(solve(sys.stdin.read()))
