```zepto
# Stack machine: assembler and simulator.

MAXV = 9223372036854775807
MINV = -9223372036854775807 - 1


class Ins:
    op: str
    val: int
    line: int


class VM:
    stack: list[int] = []
    calls: list[int] = []
    mem: list[int] = []
    data: list[int] = []
    dpos: int = 0
    anyout: bool = False
    endnl: bool = True
    halted: bool = False

    def put(self, take: int, give: list[int]):
        st = self.stack
        if len(st) - take + len(give) > 1000:
            fail("stack overflow")
        for k in range(take):
            st.pop()
        for v in give:
            st.append(v)

    def step(self, ins: Ins, pc: int) -> int:
        op = ins.op
        st = self.stack
        n = len(st)
        nxt = pc + 1
        if op == "push":
            self.put(0, [ins.val])
        elif op == "pop":
            need(n, 1)
            self.put(1, [])
        elif op == "dup":
            need(n, 1)
            a = st[n - 1]
            self.put(1, [a, a])
        elif op == "swap":
            need(n, 2)
            a = st[n - 2]
            b = st[n - 1]
            self.put(2, [b, a])
        elif op == "over":
            need(n, 2)
            a = st[n - 2]
            b = st[n - 1]
            self.put(2, [a, b, a])
        elif op == "rot":
            need(n, 3)
            a = st[n - 3]
            b = st[n - 2]
            c = st[n - 1]
            self.put(3, [b, c, a])
        elif op == "add" or op == "sub" or op == "mul" or op == "div" or op == "mod":
            need(n, 2)
            r = arith(op, st[n - 2], st[n - 1])
            self.put(2, [r])
        elif op == "neg":
            need(n, 1)
            a = st[n - 1]
            if a == MINV:
                fail("integer overflow")
            self.put(1, [0 - a])
        elif op == "eq" or op == "lt" or op == "gt":
            need(n, 2)
            a = st[n - 2]
            b = st[n - 1]
            r = 0
            if op == "eq":
                if a == b:
                    r = 1
            elif op == "lt":
                if a < b:
                    r = 1
            else:
                if a > b:
                    r = 1
            self.put(2, [r])
        elif op == "not":
            need(n, 1)
            a = st[n - 1]
            r = 0
            if a == 0:
                r = 1
            self.put(1, [r])
        elif op == "depth":
            self.put(0, [n])
        elif op == "load":
            self.put(0, [self.mem[ins.val]])
        elif op == "store":
            need(n, 1)
            v = st[n - 1]
            self.put(1, [])
            self.mem[ins.val] = v
        elif op == "loadi":
            need(n, 1)
            k = st[n - 1]
            if k < 0 or k > 255:
                fail("bad address")
            self.put(1, [self.mem[k]])
        elif op == "storei":
            need(n, 2)
            v = st[n - 2]
            k = st[n - 1]
            if k < 0 or k > 255:
                fail("bad address")
            self.put(2, [])
            self.mem[k] = v
        elif op == "jmp":
            nxt = ins.val
        elif op == "jz" or op == "jnz":
            need(n, 1)
            a = st[n - 1]
            self.put(1, [])
            taken = a == 0
            if op == "jnz":
                taken = a != 0
            if taken:
                nxt = ins.val
        elif op == "call":
            if len(self.calls) >= 100:
                fail("call stack overflow")
            self.calls.append(pc + 1)
            nxt = ins.val
        elif op == "ret":
            if len(self.calls) == 0:
                fail("return without call")
            nxt = self.calls.pop()
        elif op == "print":
            need(n, 1)
            v = st[n - 1]
            self.put(1, [])
            print(v)
            self.anyout = True
            self.endnl = True
        elif op == "emit":
            need(n, 1)
            a = st[n - 1]
            if not (a == 10 or (a >= 32 and a <= 126)):
                fail("bad character")
            self.put(1, [])
            print(chr(a), end="")
            self.anyout = True
            self.endnl = a == 10
        elif op == "read":
            if self.dpos >= len(self.data):
                fail("end of input")
            self.put(0, [self.data[self.dpos]])
            self.dpos += 1
        elif op == "halt":
            self.halted = True
        return nxt


def need(n: int, k: int):
    if n < k:
        fail("stack underflow")


def arith(op: str, a: int, b: int) -> int:
    if op == "add":
        if b > 0 and a > MAXV - b:
            fail("integer overflow")
        if b < 0 and a < MINV - b:
            fail("integer overflow")
        return a + b
    if op == "sub":
        if b < 0 and a > MAXV + b:
            fail("integer overflow")
        if b > 0 and a < MINV + b:
            fail("integer overflow")
        return a - b
    if op == "mul":
        if a == 0 or b == 0:
            return 0
        bad = False
        if a > 0 and b > 0:
            bad = a > MAXV // b
        elif a > 0 and b < 0:
            bad = b < trunc_div(MINV, a)
        elif a < 0 and b > 0:
            bad = a < trunc_div(MINV, b)
        else:
            bad = a < trunc_div(MAXV, b)
        if bad:
            fail("integer overflow")
        return a * b
    if b == 0:
        fail("division by zero")
    if op == "mod":
        if b == -1:
            return 0
        return trunc_mod(a, b)
    if a == MINV and b == -1:
        fail("integer overflow")
    return trunc_div(a, b)


def tokens(s: str) -> list[str]:
    parts = s.replace("\t", " ").split(" ")
    out: list[str] = []
    for p in parts:
        if p != "":
            out.append(p)
    return out


def valid_label(s: str) -> bool:
    bs = s.bytes()
    if len(bs) == 0:
        return False
    for i in range(len(bs)):
        b = bs[i]
        alpha = (b >= 65 and b <= 90) or (b >= 97 and b <= 122) or b == 95
        digit = b >= 48 and b <= 57
        if i == 0:
            if not alpha:
                return False
        elif not (alpha or digit):
            return False
    return True


def valid_int(s: str) -> bool:
    bs = s.bytes()
    start = 0
    neg = False
    if len(bs) > 0 and bs[0] == 45:
        neg = True
        start = 1
    if len(bs) - start == 0:
        return False
    for i in range(start, len(bs)):
        if bs[i] < 48 or bs[i] > 57:
            return False
    j = start
    while j < len(bs) and bs[j] == 48:
        j += 1
    cnt = len(bs) - j
    if cnt < 19:
        return True
    if cnt > 19:
        return False
    lim = "9223372036854775808".bytes() if neg else "9223372036854775807".bytes()
    for k in range(19):
        if bs[j + k] < lim[k]:
            return True
        if bs[j + k] > lim[k]:
            return False
    return True


def to_int(s: str) -> int:
    bs = s.bytes()
    neg = len(bs) > 0 and bs[0] == 45
    v = 0
    for i in range(len(bs)):
        b = bs[i]
        if b == 45:
            continue
        d = b - 48
        if neg:
            v = v * 10 - d
        else:
            v = v * 10 + d
    return v


def cell_value(s: str) -> int:
    v = 0
    for b in s.bytes():
        v = v * 10 + (b - 48)
    return v


def valid_cell(s: str) -> bool:
    bs = s.bytes()
    if len(bs) == 0:
        return False
    for b in bs:
        if b < 48 or b > 57:
            return False
    j = 0
    while j < len(bs) and bs[j] == 48:
        j += 1
    if len(bs) - j > 3:
        return False
    return cell_value(s) <= 255


def arity(name: str) -> int:
    if name in ["push", "load", "store", "jmp", "jz", "jnz", "call"]:
        return 1
    if name in ["pop", "dup", "swap", "over", "rot", "add", "sub", "mul", "div", "mod",
                "neg", "eq", "lt", "gt", "not", "depth", "loadi", "storei", "ret",
                "print", "emit", "read", "halt"]:
        return 0
    return -1


def check(name: str, ops: list[str], labels: dict[str, int]) -> str:
    want = arity(name)
    if want < 0:
        return "unknown instruction " + name
    if len(ops) != want:
        return "wrong operand count"
    if name == "push":
        if not valid_int(ops[0]):
            return "bad operand " + ops[0]
    elif name == "load" or name == "store":
        if not valid_cell(ops[0]):
            return "bad operand " + ops[0]
    elif name == "jmp" or name == "jz" or name == "jnz" or name == "call":
        if not valid_label(ops[0]):
            return "bad operand " + ops[0]
        if ops[0] not in labels:
            return "undefined label " + ops[0]
    return ""


def value_of(name: str, ops: list[str], labels: dict[str, int]) -> int:
    if name == "push":
        return to_int(ops[0])
    if name == "load" or name == "store":
        return cell_value(ops[0])
    if name == "jmp" or name == "jz" or name == "jnz" or name == "call":
        return labels[ops[0]]
    return 0


def main():
    lines = read_lines()
    total = len(lines)
    sep = total
    for i in range(total):
        if sep == total and lines[i] == "---":
            sep = i

    vm = VM()
    for k in range(256):
        vm.mem.append(0)
    for j in range(sep + 1, total):
        for tok in tokens(lines[j]):
            vm.data.append(to_int(tok))

    ln_no: list[int] = []
    ln_pre: list[str] = []
    ln_name: list[str] = []
    ln_ops: list[list[str]] = []
    labels: dict[str, int] = {}
    icount = 0
    for i in range(sep):
        toks = tokens(lines[i].split(";")[0])
        pre = ""
        if len(toks) > 0 and toks[0].endswith(":"):
            lab = toks[0][0:len(toks[0]) - 1]
            toks = toks[1:]
            if not valid_label(lab):
                pre = "bad label"
            elif lab in labels:
                pre = "duplicate label " + lab
            else:
                labels[lab] = icount
        name = ""
        ops: list[str] = []
        if len(toks) > 0:
            name = toks[0]
            ops = toks[1:]
            icount += 1
        ln_no.append(i + 1)
        ln_pre.append(pre)
        ln_name.append(name)
        ln_ops.append(ops)

    prog: list[Ins] = []
    report: list[str] = []
    nerr = 0
    for i in range(sep):
        err = ln_pre[i]
        name = ln_name[i]
        ops = ln_ops[i]
        if err == "" and name != "":
            err = check(name, ops, labels)
            if err == "":
                prog.append(Ins(op=name, val=value_of(name, ops, labels), line=ln_no[i]))
        if err != "":
            nerr += 1
            report.append("error line " + str(ln_no[i]) + ": " + err)

    if nerr > 0:
        for r in report:
            print(r)
        print("failed: " + str(nerr))
        return

    pc = 0
    steps = 0
    maxd = 0
    err = ""
    errline = 0
    count = len(prog)
    while pc < count and not vm.halted:
        ins = prog[pc]
        if steps >= 100000:
            err = "step limit"
            errline = ins.line
            break
        failed = False
        try:
            pc = vm.step(ins, pc)
        except e:
            err = e
            failed = True
        steps += 1
        if failed:
            errline = ins.line
            break
        if len(vm.stack) > maxd:
            maxd = len(vm.stack)

    if vm.anyout and not vm.endnl:
        print("")
    if err == "":
        print("halted")
    else:
        print("error line " + str(errline) + ": " + err)
    print("steps " + str(steps) + " max " + str(maxd))

    if len(vm.stack) == 0:
        print("stack: empty")
    else:
        sparts: list[str] = []
        for v in vm.stack:
            sparts.append(str(v))
        print("stack: " + " ".join(sparts))

    mparts: list[str] = []
    for k in range(256):
        if vm.mem[k] != 0:
            mparts.append(str(k) + "=" + str(vm.mem[k]))
    if len(mparts) == 0:
        print("memory: empty")
    else:
        print("memory: " + " ".join(mparts))
```