```zepto
import sys

MAXV: int = 9223372036854775807
MINV: int = -9223372036854775807 - 1

def is_over(v: big) -> bool:
    return v > big(MAXV) or v < big(MINV)

def getval(t: str, regs: list[int]) -> int:
    c: int = ord(t[0])
    if c >= 97 and c <= 122:
        return regs[c - 97]
    return int(t)

def regidx(t: str) -> int:
    return ord(t[0]) - 97

def hexstr(r: int) -> str:
    digits: str = "0123456789abcdef"
    out: str = ""
    for i in range(16):
        nib: int = (r >> (4 * (15 - i))) & 15
        out += digits[nib]
    return out

def store_result(v: big, ri: int, mode: str, lineno: int, regs: list[int]) -> int:
    if is_over(v):
        if mode == "trap":
            print(f"line {lineno}: overflow")
            return 1
        if mode == "wrap":
            regs[ri] = wrap64(v)
        elif v > big(MAXV):
            regs[ri] = MAXV
        else:
            regs[ri] = MINV
    else:
        regs[ri] = int(v)
    return 0

def div_trunc(a: big, b: big) -> big:
    q: big = abs(a) // abs(b)
    if (a < 0) != (b < 0):
        q = -q
    return q

def main() -> None:
    regs: list[int] = []
    for i in range(26):
        regs.append(0)
    mode: str = "trap"
    errors: int = 0
    lineno: int = 0
    ri: int = 0
    k: int = 0
    x: int = 0
    v: big = big(0)
    a: big = big(0)
    b: big = big(0)
    q: big = big(0)
    r: big = big(0)
    for line in sys.stdin.read().splitlines():
        lineno += 1
        parts: list[str] = line.split(" ")
        op: str = parts[0]
        if op == "mode":
            mode = parts[1]
        elif op == "set":
            regs[regidx(parts[1])] = getval(parts[2], regs)
        elif op == "add" or op == "sub" or op == "mul":
            ri = regidx(parts[1])
            a = big(regs[ri])
            b = big(getval(parts[2], regs))
            v = a + b
            if op == "sub":
                v = a - b
            elif op == "mul":
                v = a * b
            errors += store_result(v, ri, mode, lineno, regs)
        elif op == "neg":
            ri = regidx(parts[1])
            v = -big(regs[ri])
            errors += store_result(v, ri, mode, lineno, regs)
        elif op == "div" or op == "rem":
            ri = regidx(parts[1])
            x = getval(parts[2], regs)
            if x == 0:
                print(f"line {lineno}: division by zero")
                errors += 1
            else:
                a = big(regs[ri])
                b = big(x)
                q = div_trunc(a, b)
                if op == "div":
                    errors += store_result(q, ri, mode, lineno, regs)
                else:
                    r = a - b * q
                    regs[ri] = int(r)
        elif op == "shl":
            ri = regidx(parts[1])
            k = int(parts[2])
            regs[ri] = wrap64(big(regs[ri]) << k)
        elif op == "shr":
            ri = regidx(parts[1])
            k = int(parts[2])
            regs[ri] = regs[ri] >> k
        elif op == "and":
            ri = regidx(parts[1])
            x = getval(parts[2], regs)
            regs[ri] = regs[ri] & x
        elif op == "xor":
            ri = regidx(parts[1])
            x = getval(parts[2], regs)
            regs[ri] = regs[ri] ^ x
        elif op == "print":
            print(regs[regidx(parts[1])])
        elif op == "hex":
            print(hexstr(regs[regidx(parts[1])]))
    print(f"errors: {errors}")

main()
```