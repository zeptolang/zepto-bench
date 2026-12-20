```zepto
import sys

MAXV: int = 9223372036854775807
MINV: int = -9223372036854775807 - 1
MAXB: big = big("9223372036854775807")
MINB: big = big("-9223372036854775808")
BZERO: big = big(0)


def operand_big(tok: str, regs: list[int]) -> big:
    c = tok[0]
    if c >= "a" and c <= "z":
        return big(regs[ord(c) - 97])
    return big(tok)


def operand_int(tok: str, regs: list[int]) -> int:
    c = tok[0]
    if c >= "a" and c <= "z":
        return regs[ord(c) - 97]
    return int(big(tok))


def tdiv(a: big, b: big) -> big:
    q = a // b
    if q * b != a and ((a < BZERO) != (b < BZERO)):
        q = q + 1
    return q


def arith(cmd: str, a: big, b: big) -> big:
    if cmd == "add":
        return a + b
    if cmd == "sub":
        return a - b
    if cmd == "mul":
        return a * b
    return tdiv(a, b)


def fit(exact: big, mode: str) -> int | None:
    if exact > MAXB or exact < MINB:
        if mode == "trap":
            return None
        if mode == "wrap":
            return wrap64(exact)
        if exact > MAXB:
            return MAXV
        return MINV
    return int(exact)


def hexstr(v: int) -> str:
    chars: list[str] = []
    for i in range(16):
        shift = 60 - 4 * i
        d = (v >> shift) & 15
        chars.append("0123456789abcdef"[d])
    return "".join(chars)


def main() -> None:
    regs: list[int] = [0] * 26
    mode: str = "trap"
    out: list[str] = []
    errs: int = 0
    lineno: int = 0
    for line in sys.stdin.read().splitlines():
        lineno += 1
        if len(line) == 0:
            continue
        p = line.split(" ")
        cmd = p[0]
        if cmd == "mode":
            mode = p[1]
        elif cmd == "set":
            idx = ord(p[1][0]) - 97
            regs[idx] = int(operand_big(p[2], regs))
        elif cmd == "add" or cmd == "sub" or cmd == "mul" or cmd == "div" or cmd == "rem":
            idx = ord(p[1][0]) - 97
            a = big(regs[idx])
            b = operand_big(p[2], regs)
            if b == BZERO and (cmd == "div" or cmd == "rem"):
                out.append(f"line {lineno}: division by zero")
                errs += 1
            elif cmd == "rem":
                regs[idx] = int(a - b * tdiv(a, b))
            else:
                exact = arith(cmd, a, b)
                r = fit(exact, mode)
                if r is None:
                    out.append(f"line {lineno}: overflow")
                    errs += 1
                else:
                    regs[idx] = r
        elif cmd == "neg":
            idx = ord(p[1][0]) - 97
            exact = -big(regs[idx])
            r = fit(exact, mode)
            if r is None:
                out.append(f"line {lineno}: overflow")
                errs += 1
            else:
                regs[idx] = r
        elif cmd == "shl":
            idx = ord(p[1][0]) - 97
            k = int(p[2])
            regs[idx] = wrap64(big(regs[idx]) << k)
        elif cmd == "shr":
            idx = ord(p[1][0]) - 97
            k = int(p[2])
            regs[idx] = regs[idx] >> k
        elif cmd == "and":
            idx = ord(p[1][0]) - 97
            y = operand_int(p[2], regs)
            regs[idx] = regs[idx] & y
        elif cmd == "xor":
            idx = ord(p[1][0]) - 97
            y = operand_int(p[2], regs)
            regs[idx] = regs[idx] ^ y
        elif cmd == "print":
            idx = ord(p[1][0]) - 97
            out.append(str(regs[idx]))
        elif cmd == "hex":
            idx = ord(p[1][0]) - 97
            out.append(hexstr(regs[idx]))
    out.append("errors: " + str(errs))
    print("\n".join(out))


main()
```