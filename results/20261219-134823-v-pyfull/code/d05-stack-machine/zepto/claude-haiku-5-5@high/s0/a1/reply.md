```zepto
# Stack machine: assembler and simulator

class Instr:
    op: str
    arg: str
    val: int
    line: int

class Machine:
    prog: list[Instr]
    data: list[int]
    mem: list[int]
    stack: list[int] = []
    calls: list[int] = []
    out: list[str] = []
    dpos: int = 0
    pc: int = 0
    nxt: int = 0
    steps: int = 0
    maxd: int = 0
    halted: bool = False

    def execute(self, ins: Instr) -> str:
        op = ins.op
        st = self.stack
        n = len(st)
        if op == "push":
            if n >= 1000:
                return "stack overflow"
            st.append(ins.val)
            return ""
        if op == "pop":
            if n < 1:
                return "stack underflow"
            st.pop()
            return ""
        if op == "dup":
            if n < 1:
                return "stack underflow"
            if n >= 1000:
                return "stack overflow"
            st.append(st[n - 1])
            return ""
        if op == "swap":
            if n < 2:
                return "stack underflow"
            t = st[n - 1]
            st[n - 1] = st[n - 2]
            st[n - 2] = t
            return ""
        if op == "over":
            if n < 2:
                return "stack underflow"
            if n >= 1000:
                return "stack overflow"
            st.append(st[n - 2])
            return ""
        if op == "rot":
            if n < 3:
                return "stack underflow"
            a = st[n - 3]
            st[n - 3] = st[n - 2]
            st[n - 2] = st[n - 1]
            st[n - 1] = a
            return ""
        if op == "add" or op == "sub" or op == "mul" or op == "div" or op == "mod" or op == "eq" or op == "lt" or op == "gt":
            if n < 2:
                return "stack underflow"
            a = st[n - 2]
            b = st[n - 1]
            r = 0
            if op == "add":
                try:
                    r = a + b
                except e:
                    return "integer overflow"
            elif op == "sub":
                try:
                    r = a - b
                except e:
                    return "integer overflow"
            elif op == "mul":
                try:
                    r = a * b
                except e:
                    return "integer overflow"
            elif op == "div":
                if b == 0:
                    return "division by zero"
                if a == -9223372036854775807 - 1 and b == -1:
                    return "integer overflow"
                r = trunc_div(a, b)
            elif op == "mod":
                if b == 0:
                    return "division by zero"
                if b == -1:
                    r = 0
                else:
                    r = trunc_mod(a, b)
            elif op == "eq":
                r = 1 if a == b else 0
            elif op == "lt":
                r = 1 if a < b else 0
            else:
                r = 1 if a > b else 0
            st.pop()
            st[n - 2] = r
            return ""
        if op == "neg":
            if n < 1:
                return "stack underflow"
            a = st[n - 1]
            if a == -9223372036854775807 - 1:
                return "integer overflow"
            st[n - 1] = -a
            return ""
        if op == "not":
            if n < 1:
                return "stack underflow"
            st[n - 1] = 1 if st[n - 1] == 0 else 0
            return ""
        if op == "depth":
            if n >= 1000:
                return "stack overflow"
            st.append(n)
            return ""
        if op == "load":
            if n >= 1000:
                return "stack overflow"
            st.append(self.mem[ins.val])
            return ""
        if op == "store":
            if n < 1:
                return "stack underflow"
            self.mem[ins.val] = st[n - 1]
            st.pop()
            return ""
        if op == "loadi":
            if n < 1:
                return "stack underflow"
            k = st[n - 1]
            if k < 0 or k > 255:
                return "bad address"
            st[n - 1] = self.mem[k]
            return ""
        if op == "storei":
            if n < 2:
                return "stack underflow"
            v = st[n - 2]
            k = st[n - 1]
            if k < 0 or k > 255:
                return "bad address"
            self.mem[k] = v
            st.pop()
            st.pop()
            return ""
        if op == "jmp":
            self.nxt = ins.val
            return ""
        if op == "jz":
            if n < 1:
                return "stack underflow"
            a = st[n - 1]
            st.pop()
            if a == 0:
                self.nxt = ins.val
            return ""
        if op == "jnz":
            if n < 1:
                return "stack underflow"
            a = st[n - 1]
            st.pop()
            if a != 0:
                self.nxt = ins.val
            return ""
        if op == "call":
            if len(self.calls) >= 100:
                return "call stack overflow"
            self.calls.append(self.pc + 1)
            self.nxt = ins.val
            return ""
        if op == "ret":
            if len(self.calls) == 0:
                return "return without call"
            self.nxt = self.calls.pop()
            return ""
        if op == "print":
            if n < 1:
                return "stack underflow"
            self.out.append(str(st[n - 1]) + "\n")
            st.pop()
            return ""
        if op == "emit":
            if n < 1:
                return "stack underflow"
            a = st[n - 1]
            if not (a == 10 or (a >= 32 and a <= 126)):
                return "bad character"
            self.out.append(chr(a))
            st.pop()
            return ""
        if op == "read":
            if self.dpos >= len(self.data):
                return "end of input"
            if n >= 1000:
                return "stack overflow"
            st.append(self.data[self.dpos])
            self.dpos += 1
            return ""
        if op == "halt":
            self.halted = True
            return ""
        return ""

    def run(self) -> str:
        n = len(self.prog)
        status = ""
        while status == "":
            if self.pc >= n:
                status = "halted"
            elif self.steps >= 100000:
                status = "error line " + str(self.prog[self.pc].line) + ": step limit"
            else:
                ins = self.prog[self.pc]
                self.steps += 1
                self.nxt = self.pc + 1
                err = self.execute(ins)
                if err != "":
                    status = "error line " + str(ins.line) + ": " + err
                else:
                    self.pc = self.nxt
                    if len(self.stack) > self.maxd:
                        self.maxd = len(self.stack)
                    if self.halted:
                        status = "halted"
        return status


def is_letter(b: int) -> bool:
    return (b >= 65 and b <= 90) or (b >= 97 and b <= 122)

def is_digit(b: int) -> bool:
    return b >= 48 and b <= 57

def valid_label(s: str) -> bool:
    if len(s) == 0:
        return False
    bs = s.bytes()
    if not (is_letter(bs[0]) or bs[0] == 95):
        return False
    for b in bs:
        if not (is_letter(b) or is_digit(b) or b == 95):
            return False
    return True

def tokenize(s: str) -> list[str]:
    parts = s.replace("\t", " ").replace("\r", " ").split(" ")
    res: list[str] = []
    for p in parts:
        if p != "":
            res.append(p)
    return res

def strip_comment(s: str) -> str:
    i = s.find(";")
    if i >= 0:
        return s[:i]
    return s

def strip_zeros(s: str) -> str:
    i = 0
    while i < len(s) - 1 and s[i] == "0":
        i += 1
    return s[i:]

def str_le(a: str, b: str) -> bool:
    if len(a) != len(b):
        return len(a) < len(b)
    return a <= b

def valid_int(a: str) -> bool:
    neg = False
    d = a
    if len(a) > 0 and a[0] == "-":
        neg = True
        d = a[1:]
    if len(d) == 0:
        return False
    for c in d.bytes():
        if not is_digit(c):
            return False
    d = strip_zeros(d)
    limit = "9223372036854775808" if neg else "9223372036854775807"
    return str_le(d, limit)

def canon_int(a: str) -> str:
    if a[0] == "-":
        return "-" + strip_zeros(a[1:])
    return strip_zeros(a)

def valid_cell(a: str) -> bool:
    if len(a) == 0:
        return False
    for c in a.bytes():
        if not is_digit(c):
            return False
    d = strip_zeros(a)
    if len(d) > 3:
        return False
    return int(d) <= 255

def is_one_arg(op: str) -> bool:
    return op in ["push", "load", "store", "jmp", "jz", "jnz", "call"]

def is_known(op: str) -> bool:
    return op in ["push", "pop", "dup", "swap", "over", "rot", "add", "sub", "mul", "div", "mod", "neg", "eq", "lt", "gt", "not", "depth", "load", "store", "loadi", "storei", "jmp", "jz", "jnz", "call", "ret", "print", "emit", "read", "halt"]

def main():
    text = read_all()
    lines = text.split("\n")
    sep = len(lines)
    for i in range(len(lines)):
        if lines[i].replace("\r", "") == "---":
            sep = i
            break
    nprog = sep
    errs: list[str] = [""] * (nprog + 1)
    instrs: list[Instr] = []
    labels: dict[str, int] = {}
    for idx in range(nprog):
        ln = idx + 1
        toks = tokenize(strip_comment(lines[idx]))
        if len(toks) == 0:
            continue
        rest = toks
        if toks[0].endswith(":"):
            lname = toks[0][:-1]
            rest = toks[1:]
            if not valid_label(lname):
                errs[ln] = "bad label"
                continue
            if lname in labels:
                errs[ln] = "duplicate label " + lname
                continue
            labels[lname] = len(instrs)
        if len(rest) == 0:
            continue
        op = rest[0]
        args = rest[1:]
        if not is_known(op):
            errs[ln] = "unknown instruction " + op
            continue
        if is_one_arg(op):
            if len(args) != 1:
                errs[ln] = "wrong operand count"
                continue
        elif len(args) != 0:
            errs[ln] = "wrong operand count"
            continue
        ins = Instr(op=op, arg="", val=0, line=ln)
        if is_one_arg(op):
            a = args[0]
            if op == "push":
                if not valid_int(a):
                    errs[ln] = "bad operand " + a
                    continue
                ins.val = int(canon_int(a))
            elif op == "load" or op == "store":
                if not valid_cell(a):
                    errs[ln] = "bad operand " + a
                    continue
                ins.val = int(strip_zeros(a))
            else:
                if not valid_label(a):
                    errs[ln] = "bad operand " + a
                    continue
                ins.arg = a
        instrs.append(ins)

    for ins in instrs:
        if ins.arg != "":
            if ins.arg in labels:
                ins.val = labels[ins.arg]
            else:
                errs[ins.line] = "undefined label " + ins.arg

    nbad = 0
    for ln in range(1, nprog + 1):
        if errs[ln] != "":
            print("error line " + str(ln) + ": " + errs[ln])
            nbad += 1
    if nbad > 0:
        print("failed: " + str(nbad))
        return

    data: list[int] = []
    for i in range(sep + 1, len(lines)):
        for w in tokenize(lines[i]):
            data.append(int(w))

    m = Machine(prog=instrs, data=data, mem=[0] * 256)
    status = m.run()
    out_text = "".join(m.out)
    if out_text != "" and not out_text.endswith("\n"):
        out_text = out_text + "\n"
    print(out_text, end="")
    print(status)
    print("steps " + str(m.steps) + " max " + str(m.maxd))
    vals: list[str] = []
    for v in m.stack:
        vals.append(str(v))
    if len(vals) == 0:
        print("stack: empty")
    else:
        print("stack: " + " ".join(vals))
    mems: list[str] = []
    for k in range(256):
        if m.mem[k] != 0:
            mems.append(str(k) + "=" + str(m.mem[k]))
    if len(mems) == 0:
        print("memory: empty")
    else:
        print("memory: " + " ".join(mems))
```