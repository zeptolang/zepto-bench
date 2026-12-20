```zepto
# Checked registers: 26 int registers with trap, wrap and sat overflow modes.
# Exact results are computed in big and then stored according to the mode.

MAXI = 9223372036854775807
MINI = -9223372036854775807 - 1
MAXB: big = MAXI
MINB: big = MINI
HEX = "0123456789abcdef"


def pow2(k: int) -> big:
    p: big = 1
    for j in range(k):
        p = p * 2
    return p


def ri(r: str) -> int:
    return ord(r[0]) - 97


def hexstr(v: int) -> str:
    u: big = v
    if v < 0:
        u = u + pow2(64)
    s = ""
    for j in range(16):
        d = wrap64(u % 16)
        s = HEX[d] + s
        u = u // 16
    return s


class Machine:
    regs: list[int] = []
    mode: str = "trap"
    errors: int = 0

    def get(self, x: str) -> int:
        c = ord(x[0])
        if c >= 97:
            return self.regs[c - 97]
        return parse_int(x)!

    def divzero(self, n: int):
        print(f"line {n}: division by zero")
        self.errors += 1

    def store(self, i: int, e: big, n: int):
        if e >= MINB and e <= MAXB:
            self.regs[i] = wrap64(e)
            return
        if self.mode == "trap":
            print(f"line {n}: overflow")
            self.errors += 1
        elif self.mode == "wrap":
            self.regs[i] = wrap64(e)
        else:
            if e > MAXB:
                self.regs[i] = MAXI
            else:
                self.regs[i] = MINI

    def run(self, line: str, n: int):
        p = line.split(" ")
        op = p[0]
        if op == "mode":
            self.mode = p[1]
            return
        if op == "print":
            print(self.regs[ri(p[1])])
            return
        if op == "hex":
            print(hexstr(self.regs[ri(p[1])]))
            return
        if op == "set":
            self.regs[ri(p[1])] = self.get(p[2])
            return
        if op == "shl" or op == "shr":
            si = ri(p[1])
            k = parse_int(p[2])!
            sb: big = self.regs[si]
            if op == "shl":
                self.regs[si] = wrap64(sb * pow2(k))
            else:
                self.regs[si] = wrap64(sb // pow2(k))
            return
        if op == "and" or op == "xor":
            ai = ri(p[1])
            ax = self.get(p[2])
            if op == "and":
                self.regs[ai] = self.regs[ai] & ax
            else:
                self.regs[ai] = self.regs[ai] ^ ax
            return
        i = ri(p[1])
        ba: big = self.regs[i]
        if op == "neg":
            self.store(i, 0 - ba, n)
            return
        x = self.get(p[2])
        bb: big = x
        if op == "add":
            self.store(i, ba + bb, n)
        elif op == "sub":
            self.store(i, ba - bb, n)
        elif op == "mul":
            self.store(i, ba * bb, n)
        elif op == "div":
            if x == 0:
                self.divzero(n)
            elif x == -1 and self.regs[i] == MINI:
                self.store(i, pow2(63), n)
            else:
                q: big = trunc_div(self.regs[i], x)
                self.store(i, q, n)
        elif op == "rem":
            if x == 0:
                self.divzero(n)
            elif x == -1:
                self.regs[i] = 0
            else:
                self.regs[i] = trunc_mod(self.regs[i], x)


def main():
    m = Machine()
    for j in range(26):
        m.regs.append(0)
    n = 0
    for line in read_lines():
        n += 1
        m.run(line, n)
    print(f"errors: {m.errors}")
```