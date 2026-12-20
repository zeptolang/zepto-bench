```zepto
def main():
    mode = "trap"
    errs = 0
    regs: list[int] = []
    for _ in range(26):
        regs.append(0)
    BMAX: big = 9223372036854775807
    BMIN: big = -BMAX - 1
    MAXI = 9223372036854775807
    MINI = -9223372036854775807 - 1

    def reg(t: str) -> int:
        return ord(t[0]) - 97

    def operand(t: str) -> int:
        c = ord(t[0])
        if c >= 97:
            return regs[c - 97]
        return int(t)

    def store(idx: int, e: big, ln: int):
        if e > BMAX or e < BMIN:
            if mode == "trap":
                print(f"line {ln}: overflow")
                errs += 1
                return
            if mode == "wrap":
                regs[idx] = wrap64(e)
                return
            if e > BMAX:
                regs[idx] = MAXI
            else:
                regs[idx] = MINI
            return
        regs[idx] = wrap64(e)

    def arith(op: str, idx: int, x: int, ln: int):
        a: big = regs[idx]
        b: big = x
        if op == "add":
            store(idx, a + b, ln)
        elif op == "sub":
            store(idx, a - b, ln)
        elif op == "mul":
            store(idx, a * b, ln)
        else:
            store(idx, -a, ln)

    def shift(left: bool, idx: int, k: int):
        m: big = 1
        for _ in range(k):
            m = m * 2
        v: big = regs[idx]
        if left:
            regs[idx] = wrap64(v * m)
        else:
            regs[idx] = wrap64(v // m)

    def hexs(v: int) -> str:
        digits = "0123456789abcdef"
        s = ""
        for j in range(16):
            sh = 60 - 4 * j
            nib = (v >> sh) & 15
            s += digits[nib:nib + 1]
        return s

    lines = read_lines()
    for i in range(len(lines)):
        ln = i + 1
        p = lines[i].split(" ")
        cmd = p[0]
        if cmd == "mode":
            mode = p[1]
        elif cmd == "set":
            regs[reg(p[1])] = operand(p[2])
        elif cmd == "add" or cmd == "sub" or cmd == "mul":
            arith(cmd, reg(p[1]), operand(p[2]), ln)
        elif cmd == "neg":
            arith("neg", reg(p[1]), 0, ln)
        elif cmd == "div" or cmd == "rem":
            idx = reg(p[1])
            x = operand(p[2])
            a = regs[idx]
            if x == 0:
                print(f"line {ln}: division by zero")
                errs += 1
            elif cmd == "div":
                if a == MINI and x == -1:
                    store(idx, BMAX + 1, ln)
                else:
                    regs[idx] = trunc_div(a, x)
            else:
                if x == -1:
                    regs[idx] = 0
                else:
                    regs[idx] = trunc_mod(a, x)
        elif cmd == "shl":
            shift(True, reg(p[1]), int(p[2]))
        elif cmd == "shr":
            shift(False, reg(p[1]), int(p[2]))
        elif cmd == "and":
            idx = reg(p[1])
            regs[idx] = regs[idx] & operand(p[2])
        elif cmd == "xor":
            idx = reg(p[1])
            regs[idx] = regs[idx] ^ operand(p[2])
        elif cmd == "print":
            print(regs[reg(p[1])])
        elif cmd == "hex":
            print(hexs(regs[reg(p[1])]))
    print(f"errors: {errs}")

main()
```