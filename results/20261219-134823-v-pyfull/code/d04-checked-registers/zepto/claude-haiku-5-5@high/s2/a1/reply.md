```zepto
# Checked register machine: 26 signed 64-bit registers with trap / wrap / sat overflow modes.
# Exact results are computed with big integers, then resolved against the 64-bit range.

MINI = -9223372036854775807 - 1
MAXI = 9223372036854775807
TWO63 = big(1) << 63
TWO64 = big(1) << 64


def tdiv(a: big, b: big) -> big:
    # Truncated division (toward zero) on big integers.
    q = abs(a) // abs(b)
    if (a < 0) != (b < 0):
        q = -q
    return q


def to_signed(u: big) -> int:
    # u is in 0..2^64-1; map to signed 64-bit range.
    if u >= TWO63:
        u = u - TWO64
    return int(u)


def resolve(exact: big, mode: str, lineno: int, errs: list[int]) -> int | None:
    # Returns the value to store, or None if a trap-mode overflow occurred.
    if exact >= big(MINI) and exact <= big(MAXI):
        return int(exact)
    if mode == "trap":
        print(f"line {lineno}: overflow")
        errs[0] += 1
        return None
    if mode == "wrap":
        u = exact % TWO64
        return to_signed(u)
    if exact > big(MAXI):
        return MAXI
    return MINI


def operand(tok: str, regs: list[int]) -> int:
    if tok.isalpha():
        return regs[ord(tok) - 97]
    return int(tok)


def main():
    regs: list[int] = [0] * 26
    mode = "trap"
    errs = [0]
    lines = read_lines()
    for idx, line in enumerate(lines):
        lineno = idx + 1
        if line == "":
            continue
        parts = line.split(" ")
        op = parts[0]
        if op == "mode":
            mode = parts[1]
        elif op == "print":
            print(regs[ord(parts[1]) - 97])
        elif op == "hex":
            r = ord(parts[1]) - 97
            u = big(regs[r]) % TWO64
            print(f"{u:016x}")
        elif op == "set":
            r = ord(parts[1]) - 97
            regs[r] = operand(parts[2], regs)
        elif op == "add" or op == "sub" or op == "mul":
            r = ord(parts[1]) - 97
            x = operand(parts[2], regs)
            a = big(regs[r])
            b = big(x)
            if op == "add":
                exact = a + b
            elif op == "sub":
                exact = a - b
            else:
                exact = a * b
            v = resolve(exact, mode, lineno, errs)
            if v is not None:
                regs[r] = v
        elif op == "div":
            r = ord(parts[1]) - 97
            x = operand(parts[2], regs)
            if x == 0:
                print(f"line {lineno}: division by zero")
                errs[0] += 1
            else:
                exact = tdiv(big(regs[r]), big(x))
                v = resolve(exact, mode, lineno, errs)
                if v is not None:
                    regs[r] = v
        elif op == "rem":
            r = ord(parts[1]) - 97
            x = operand(parts[2], regs)
            if x == 0:
                print(f"line {lineno}: division by zero")
                errs[0] += 1
            else:
                a = big(regs[r])
                b = big(x)
                q = tdiv(a, b)
                regs[r] = int(a - b * q)
        elif op == "neg":
            r = ord(parts[1]) - 97
            v = resolve(-big(regs[r]), mode, lineno, errs)
            if v is not None:
                regs[r] = v
        elif op == "shl":
            r = ord(parts[1]) - 97
            k = int(parts[2])
            u = big(regs[r]) % TWO64
            u = (u << k) % TWO64
            regs[r] = to_signed(u)
        elif op == "shr":
            r = ord(parts[1]) - 97
            k = int(parts[2])
            regs[r] = int(big(regs[r]) >> k)
        elif op == "and":
            r = ord(parts[1]) - 97
            x = operand(parts[2], regs)
            regs[r] = regs[r] & x
        elif op == "xor":
            r = ord(parts[1]) - 97
            x = operand(parts[2], regs)
            regs[r] = regs[r] ^ x
    print(f"errors: {errs[0]}")


main()
```