```zepto
# Checked register machine: 26 int registers with trap, wrap and sat overflow modes.

def val(regs: list[int], tok: str) -> int:
    if tok.isalpha():
        return regs[ord(tok) - 97]
    return int(tok)

def fit(ex: big, mode: str) -> int | None:
    lo = big(-9223372036854775807) - 1
    hi = big(9223372036854775807)
    if ex < lo or ex > hi:
        if mode == "wrap":
            return wrap64(ex)
        if mode == "sat":
            if ex > hi:
                return 9223372036854775807
            return -9223372036854775807 - 1
        return None
    return int(ex)

def put(regs: list[int], ri: int, ex: big, mode: str, ln: int) -> int:
    r = fit(ex, mode)
    if r is None:
        print(f"line {ln}: overflow")
        return 1
    regs[ri] = r
    return 0

def main():
    regs: list[int] = [0] * 26
    mode = "trap"
    errors = 0
    lineno = 0
    for line in read_lines():
        lineno += 1
        parts = line.split(" ")
        cmd = parts[0]
        if cmd == "mode":
            mode = parts[1]
        elif cmd == "set":
            ri = ord(parts[1]) - 97
            regs[ri] = val(regs, parts[2])
        elif cmd == "print":
            ri = ord(parts[1]) - 97
            print(regs[ri])
        elif cmd == "hex":
            ri = ord(parts[1]) - 97
            u: big = big(regs[ri]) % (big(1) << 64)
            print(f"{u:016x}")
        elif cmd == "neg":
            ri = ord(parts[1]) - 97
            ex: big = -big(regs[ri])
            errors += put(regs, ri, ex, mode, lineno)
        elif cmd == "shl":
            ri = ord(parts[1]) - 97
            k = int(parts[2])
            regs[ri] = wrap64(big(regs[ri]) << k)
        elif cmd == "shr":
            ri = ord(parts[1]) - 97
            k = int(parts[2])
            regs[ri] = regs[ri] >> k
        elif cmd == "and" or cmd == "xor":
            ri = ord(parts[1]) - 97
            a = regs[ri]
            b = val(regs, parts[2])
            if cmd == "and":
                regs[ri] = a & b
            else:
                regs[ri] = a ^ b
        elif cmd == "add" or cmd == "sub" or cmd == "mul" or cmd == "div" or cmd == "rem":
            ri = ord(parts[1]) - 97
            a = regs[ri]
            b = val(regs, parts[2])
            if cmd == "rem":
                if b == 0:
                    print(f"line {lineno}: division by zero")
                    errors += 1
                else:
                    regs[ri] = int(trunc_mod(big(a), big(b)))
            elif cmd == "div":
                if b == 0:
                    print(f"line {lineno}: division by zero")
                    errors += 1
                else:
                    q: big = trunc_div(big(a), big(b))
                    errors += put(regs, ri, q, mode, lineno)
            elif cmd == "add":
                s: big = big(a) + big(b)
                errors += put(regs, ri, s, mode, lineno)
            elif cmd == "sub":
                d: big = big(a) - big(b)
                errors += put(regs, ri, d, mode, lineno)
            else:
                m: big = big(a) * big(b)
                errors += put(regs, ri, m, mode, lineno)
    print(f"errors: {errors}")

def main_wrapper():
    main()
```