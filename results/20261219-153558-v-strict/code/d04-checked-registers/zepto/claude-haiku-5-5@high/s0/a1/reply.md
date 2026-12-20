```zepto
import sys

MAXB: big = big("9223372036854775807")
MINB: big = big("-9223372036854775808")
MAX: int = 9223372036854775807
MIN: int = -9223372036854775807 - 1


def is_reg(tok: str) -> bool:
    return len(tok) == 1 and tok >= "a" and tok <= "z"


def val(regs: list[int], tok: str) -> int:
    if is_reg(tok):
        return regs[ord(tok) - 97]
    return int(big(tok))


def fit(exact: big, mode: str) -> int | None:
    if exact >= MINB and exact <= MAXB:
        return int(exact)
    if mode == "trap":
        return None
    if mode == "wrap":
        return wrap64(exact)
    if exact > MAXB:
        return MAX
    return MIN


def hexstr(v: int) -> str:
    digits = "0123456789abcdef"
    out = ""
    for i in range(16):
        nib = (v >> (60 - 4 * i)) & 15
        out += digits[nib]
    return out


def main() -> None:
    regs: list[int] = []
    for i in range(26):
        regs.append(0)
    mode: str = "trap"
    out: list[str] = []
    errors: int = 0
    lineno: int = 0
    for line in sys.stdin.read().splitlines():
        lineno += 1
        if line == "":
            continue
        parts = line.split(" ")
        op = parts[0]
        if op == "mode":
            mode = parts[1]
        elif op == "set":
            r = ord(parts[1]) - 97
            regs[r] = val(regs, parts[2])
        elif op == "add" or op == "sub" or op == "mul":
            r = ord(parts[1]) - 97
            a = big(regs[r])
            b = big(val(regs, parts[2]))
            if op == "add":
                exact = a + b
            elif op == "sub":
                exact = a - b
            else:
                exact = a * b
            res = fit(exact, mode)
            if res is None:
                out.append(f"line {lineno}: overflow")
                errors += 1
            else:
                regs[r] = res
        elif op == "div" or op == "rem":
            r = ord(parts[1]) - 97
            bv = val(regs, parts[2])
            if bv == 0:
                out.append(f"line {lineno}: division by zero")
                errors += 1
            else:
                A = big(regs[r])
                B = big(bv)
                q = abs(A) // abs(B)
                if (A < 0) != (B < 0):
                    q = -q
                if op == "div":
                    res = fit(q, mode)
                    if res is None:
                        out.append(f"line {lineno}: overflow")
                        errors += 1
                    else:
                        regs[r] = res
                else:
                    rv = A - B * q
                    regs[r] = int(rv)
        elif op == "neg":
            r = ord(parts[1]) - 97
            exact = -big(regs[r])
            res = fit(exact, mode)
            if res is None:
                out.append(f"line {lineno}: overflow")
                errors += 1
            else:
                regs[r] = res
        elif op == "shl":
            r = ord(parts[1]) - 97
            k = int(parts[2])
            regs[r] = wrap64(big(regs[r]) << k)
        elif op == "shr":
            r = ord(parts[1]) - 97
            k = int(parts[2])
            regs[r] = regs[r] >> k
        elif op == "and":
            r = ord(parts[1]) - 97
            regs[r] = regs[r] & val(regs, parts[2])
        elif op == "xor":
            r = ord(parts[1]) - 97
            regs[r] = regs[r] ^ val(regs, parts[2])
        elif op == "print":
            r = ord(parts[1]) - 97
            out.append(str(regs[r]))
        elif op == "hex":
            r = ord(parts[1]) - 97
            out.append(hexstr(regs[r]))
    out.append(f"errors: {errors}")
    print("\n".join(out))


main()
```