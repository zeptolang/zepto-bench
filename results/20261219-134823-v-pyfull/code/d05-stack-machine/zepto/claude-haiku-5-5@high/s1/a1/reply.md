```zepto
# Assembler and simulator for a small stack machine.

UNDER = "stack underflow"
OVERF = "stack overflow"

NOARG = ["pop", "dup", "swap", "over", "rot", "add", "sub", "mul", "div", "mod",
         "neg", "eq", "lt", "gt", "not", "depth", "loadi", "storei", "print",
         "emit", "read", "halt", "ret"]
BIN = ["add", "sub", "mul", "div", "mod"]
CELL = ["load", "store"]
JUMP = ["jmp", "jz", "jnz", "call"]


def split_tokens(line: str) -> list[str]:
    toks: list[str] = []
    for t in line.replace("\t", " ").split(" "):
        if t != "":
            toks.append(t)
    return toks


def is_digits(s: str) -> bool:
    if len(s) == 0:
        return False
    for c in s:
        if not c.isdigit():
            return False
    return True


def is_label_name(s: str) -> bool:
    if len(s) == 0:
        return False
    for i, c in enumerate(s):
        ok = c.isalpha() or c == "_" or (i > 0 and c.isdigit())
        if not ok:
            return False
    return True


def op_kind(name: str) -> int:
    if name == "push":
        return 1
    if name in CELL:
        return 2
    if name in JUMP:
        return 3
    if name in NOARG:
        return 0
    return -1


def parse_push(s: str) -> int | None:
    body = s
    neg = False
    if len(s) > 0 and s[0] == "-":
        neg = True
        body = s[1:]
    if not is_digits(body):
        return None
    v: big = big(0)
    for c in body:
        v = v * 10 + (ord(c) - 48)
    if neg:
        v = -v
    if v < -9223372036854775808 or v > 9223372036854775807:
        return None
    return int(v)


def parse_cell(s: str) -> int:
    if not is_digits(s):
        return -1
    v = 0
    for c in s:
        if v < 1000:
            v = v * 10 + (ord(c) - 48)
    if v > 255:
        return -1
    return v


def binop(op: str, a: int, b: int) -> tuple[int, str]:
    x = big(a)
    y = big(b)
    r = x + y
    if op == "sub":
        r = x - y
    elif op == "mul":
        r = x * y
    elif op == "div" or op == "mod":
        if b == 0:
            return (0, "division by zero")
        if op == "div":
            r = trunc_div(x, y)
        else:
            r = trunc_mod(x, y)
    if r < -9223372036854775808 or r > 9223372036854775807:
        return (0, "integer overflow")
    return (int(r), "")


def run(ops: list[str], iargs: list[int], ilines: list[int], inp: list[int]):
    st: list[int] = []
    calls: list[int] = []
    mem: list[int] = []
    for k in range(256):
        mem.append(0)
    outs: list[str] = []
    n = len(ops)
    pc = 0
    steps = 0
    maxd = 0
    pos = 0
    err = ""
    errline = 0
    while True:
        if len(st) > maxd:
            maxd = len(st)
        if pc >= n:
            break
        if steps >= 100000:
            err = "step limit"
            errline = ilines[pc]
            break
        steps += 1
        op = ops[pc]
        if op == "halt":
            break
        arg = iargs[pc]
        depth = len(st)
        nxt = pc + 1
        msg = ""
        if op == "push":
            if depth + 1 > 1000:
                msg = OVERF
            else:
                st.append(arg)
        elif op == "pop":
            if depth < 1:
                msg = UNDER
            else:
                st.pop()
        elif op == "dup":
            if depth < 1:
                msg = UNDER
            elif depth + 1 > 1000:
                msg = OVERF
            else:
                st.append(st[depth - 1])
        elif op == "swap":
            if depth < 2:
                msg = UNDER
            else:
                t = st[depth - 1]
                st[depth - 1] = st[depth - 2]
                st[depth - 2] = t
        elif op == "over":
            if depth < 2:
                msg = UNDER
            elif depth + 1 > 1000:
                msg = OVERF
            else:
                st.append(st[depth - 2])
        elif op == "rot":
            if depth < 3:
                msg = UNDER
            else:
                a = st[depth - 3]
                st[depth - 3] = st[depth - 2]
                st[depth - 2] = st[depth - 1]
                st[depth - 1] = a
        elif op in BIN:
            if depth < 2:
                msg = UNDER
            else:
                r, e = binop(op, st[depth - 2], st[depth - 1])
                if e != "":
                    msg = e
                else:
                    st.pop()
                    st[depth - 2] = r
        elif op == "neg":
            if depth < 1:
                msg = UNDER
            elif st[depth - 1] < -9223372036854775807:
                msg = "integer overflow"
            else:
                st[depth - 1] = -st[depth - 1]
        elif op == "eq" or op == "lt" or op == "gt":
            if depth < 2:
                msg = UNDER
            else:
                a = st[depth - 2]
                b = st[depth - 1]
                t = False
                if op == "eq":
                    t = a == b
                elif op == "lt":
                    t = a < b
                else:
                    t = a > b
                r = 0
                if t:
                    r = 1
                st.pop()
                st[depth - 2] = r
        elif op == "not":
            if depth < 1:
                msg = UNDER
            else:
                r = 0
                if st[depth - 1] == 0:
                    r = 1
                st[depth - 1] = r
        elif op == "depth":
            if depth + 1 > 1000:
                msg = OVERF
            else:
                st.append(depth)
        elif op == "load":
            if depth + 1 > 1000:
                msg = OVERF
            else:
                st.append(mem[arg])
        elif op == "store":
            if depth < 1:
                msg = UNDER
            else:
                mem[arg] = st.pop()
        elif op == "loadi":
            if depth < 1:
                msg = UNDER
            elif st[depth - 1] < 0 or st[depth - 1] > 255:
                msg = "bad address"
            else:
                st[depth - 1] = mem[st[depth - 1]]
        elif op == "storei":
            if depth < 2:
                msg = UNDER
            elif st[depth - 1] < 0 or st[depth - 1] > 255:
                msg = "bad address"
            else:
                mem[st[depth - 1]] = st[depth - 2]
                st.pop()
                st.pop()
        elif op == "jmp":
            nxt = arg
        elif op == "jz":
            if depth < 1:
                msg = UNDER
            else:
                a = st.pop()
                if a == 0:
                    nxt = arg
        elif op == "jnz":
            if depth < 1:
                msg = UNDER
            else:
                a = st.pop()
                if a != 0:
                    nxt = arg
        elif op == "call":
            if len(calls) >= 100:
                msg = "call stack overflow"
            else:
                calls.append(pc + 1)
                nxt = arg
        elif op == "ret":
            if len(calls) == 0:
                msg = "return without call"
            else:
                nxt = calls.pop()
        elif op == "print":
            if depth < 1:
                msg = UNDER
            else:
                outs.append(str(st.pop()) + "\n")
        elif op == "emit":
            if depth < 1:
                msg = UNDER
            elif st[depth - 1] == 10 or (st[depth - 1] >= 32 and st[depth - 1] <= 126):
                outs.append(chr(st.pop()))
            else:
                msg = "bad character"
        elif op == "read":
            if pos >= len(inp):
                msg = "end of input"
            elif depth + 1 > 1000:
                msg = OVERF
            else:
                st.append(inp[pos])
                pos += 1
        if msg != "":
            err = msg
            errline = ilines[pc]
            break
        pc = nxt

    if len(st) > maxd:
        maxd = len(st)
    res = "".join(outs)
    if res != "" and not res.endswith("\n"):
        res = res + "\n"
    print(res, end="")
    if err == "":
        print("halted")
    else:
        print(f"error line {errline}: {err}")
    print(f"steps {steps} max {maxd}")
    if len(st) == 0:
        print("stack: empty")
    else:
        print("stack: " + " ".join([str(v) for v in st]))
    parts: list[str] = []
    for k in range(256):
        if mem[k] != 0:
            parts.append(str(k) + "=" + str(mem[k]))
    if len(parts) == 0:
        print("memory: empty")
    else:
        print("memory: " + " ".join(parts))


def main():
    text = read_all().replace("\r\n", "\n")
    lines = text.split("\n")
    sep = len(lines)
    for i in range(len(lines)):
        if lines[i] == "---":
            sep = i
            break
    prog_lines = lines[:sep]
    data_lines = lines[sep + 1:]

    inp: list[int] = []
    for t in split_tokens(" ".join(data_lines).replace("\r", " ")):
        inp.append(int(t))

    labels: dict[str, int] = {}
    ops: list[str] = []
    iargs: list[int] = []
    inames: list[str] = []
    ilines: list[int] = []
    linemsg: list[str] = []
    linepend: list[str] = []

    for idx in range(len(prog_lines)):
        lineno = idx + 1
        line = prog_lines[idx]
        semi = line.find(";")
        if semi >= 0:
            line = line[:semi]
        toks = split_tokens(line)
        msg = ""
        if len(toks) > 0 and toks[0].endswith(":"):
            lab = toks[0][:-1]
            toks = toks[1:]
            if not is_label_name(lab):
                msg = "bad label"
            elif lab in labels:
                msg = "duplicate label " + lab
            else:
                labels[lab] = len(ops)
        pend = ""
        if msg == "" and len(toks) > 0:
            name = toks[0]
            nargs = len(toks) - 1
            kind = op_kind(name)
            arg = 0
            aname = ""
            if kind < 0:
                msg = "unknown instruction " + name
            elif (kind == 0 and nargs != 0) or (kind != 0 and nargs != 1):
                msg = "wrong operand count"
            elif kind == 1:
                pv = parse_push(toks[1])
                if pv is None:
                    msg = "bad operand " + toks[1]
                else:
                    arg = pv
            elif kind == 2:
                cv = parse_cell(toks[1])
                if cv < 0:
                    msg = "bad operand " + toks[1]
                else:
                    arg = cv
            elif kind == 3:
                if not is_label_name(toks[1]):
                    msg = "bad operand " + toks[1]
                else:
                    aname = toks[1]
                    pend = toks[1]
            if msg == "":
                ops.append(name)
                iargs.append(arg)
                inames.append(aname)
                ilines.append(lineno)
        linemsg.append(msg)
        linepend.append(pend)

    # undefined labels, checked once all labels are known
    for i in range(len(linemsg)):
        if linemsg[i] == "" and linepend[i] != "" and not (linepend[i] in labels):
            linemsg[i] = "undefined label " + linepend[i]

    bad = 0
    for i in range(len(linemsg)):
        if linemsg[i] != "":
            bad += 1
            print(f"error line {i + 1}: {linemsg[i]}")
    if bad > 0:
        print(f"failed: {bad}")
        return

    for k in range(len(ops)):
        if inames[k] != "":
            iargs[k] = labels[inames[k]]

    run(ops, iargs, ilines, inp)
```