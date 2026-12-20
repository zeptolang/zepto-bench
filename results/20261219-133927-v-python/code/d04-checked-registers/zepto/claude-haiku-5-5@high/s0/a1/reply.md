```zepto
# Checked registers: 26 signed 64-bit registers with trap, wrap and sat overflow modes.

def val(regs: list[int], t: str) -> big:
    c = ord(t[0])
    if c >= 97:
        v: big = regs[c - 97]
        return v
    v2: big = int(t)
    return v2

def ival(regs: list[int], t: str) -> int:
    c = ord(t[0])
    if c >= 97:
        return regs[c - 97]
    return int(t)

def hexstr(x: int) -> str:
    digits = "0123456789abcdef"
    out = ""
    v = x
    for i in range(16):
        d = v & 15
        out = digits[d] + out
        v = v >> 4
    return out

def main():
    MAXB: big = 9223372036854775807
    MINB: big = -MAXB - 1
    regs: list[int] = []
    for i in range(26):
        regs.append(0)
    mode = "trap"
    errs = 0
    ln = 0

    def put(r: int, v: big):
        if v > MAXB or v < MINB:
            if mode == "trap":
                print(f"line {ln}: overflow")
                errs += 1
            elif mode == "wrap":
                regs[r] = int(wrap64(v))
            else:
                if v > MAXB:
                    regs[r] = 9223372036854775807
                else:
                    regs[r] = -9223372036854775807 - 1
        else:
            regs[r] = int(v)

    for i, line in enumerate(read_lines()):
        ln = i + 1
        if len(line) == 0:
            continue
        p = line.split(" ")
        op = p[0]
        if op == "mode":
            mode = p[1]
        elif op == "set":
            r = ord(p[1][0]) - 97
            put(r, val(regs, p[2]))
        elif op == "add":
            r = ord(p[1][0]) - 97
            put(r, val(regs, p[1]) + val(regs, p[2]))
        elif op == "sub":
            r = ord(p[1][0]) - 97
            put(r, val(regs, p[1]) - val(regs, p[2]))
        elif op == "mul":
            r = ord(p[1][0]) - 97
            put(r, val(regs, p[1]) * val(regs, p[2]))
        elif op == "div":
            r = ord(p[1][0]) - 97
            ab = val(regs, p[1])
            xb = val(regs, p[2])
            if xb == 0:
                print(f"line {ln}: division by zero")
                errs += 1
            else:
                put(r, trunc_div(ab, xb))
        elif op == "rem":
            r = ord(p[1][0]) - 97
            ab = val(regs, p[1])
            xb = val(regs, p[2])
            if xb == 0:
                print(f"line {ln}: division by zero")
                errs += 1
            else:
                put(r, trunc_mod(ab, xb))
        elif op == "neg":
            r = ord(p[1][0]) - 97
            put(r, -val(regs, p[1]))
        elif op == "shl":
            r = ord(p[1][0]) - 97
            k = int(p[2])
            b = val(regs, p[1])
            w: big = wrap64(b << k)
            put(r, w)
        elif op == "shr":
            r = ord(p[1][0]) - 97
            k = int(p[2])
            put(r, regs[r] >> k)
        elif op == "and":
            r = ord(p[1][0]) - 97
            put(r, ival(regs, p[1]) & ival(regs, p[2]))
        elif op == "xor":
            r = ord(p[1][0]) - 97
            put(r, ival(regs, p[1]) ^ ival(regs, p[2]))
        elif op == "print":
            r = ord(p[1][0]) - 97
            print(regs[r])
        elif op == "hex":
            r = ord(p[1][0]) - 97
            print(hexstr(regs[r]))
    print(f"errors: {errs}")

main()
```