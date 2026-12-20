```zepto
def is_digit(c: str) -> bool:
    o = ord(c)
    return o >= 48 and o <= 57


def is_label_name(s: str) -> bool:
    if len(s) == 0:
        return False
    first = True
    for c in s:
        o = ord(c)
        ok = (o >= 65 and o <= 90) or (o >= 97 and o <= 122) or o == 95
        if not first and o >= 48 and o <= 57:
            ok = True
        if not ok:
            return False
        first = False
    return True


def ends_colon(t: str) -> bool:
    return len(t) > 0 and t[len(t) - 1:len(t)] == ":"


def split_tokens(s: str, comment: bool) -> list[str]:
    toks: list[str] = []
    cur = ""
    for c in s:
        if comment and c == ";":
            break
        if c == " " or c == "\t" or c == "\r":
            if cur != "":
                toks.append(cur)
                cur = ""
        else:
            cur = cur + c
    if cur != "":
        toks.append(cur)
    return toks


def parse_int_lit(s: str) -> int | None:
    body = s
    neg = False
    if len(s) > 0 and s[0:1] == "-":
        neg = True
        body = s[1:]
    if len(body) == 0:
        return None
    for c in body:
        if not is_digit(c):
            return None
    i = 0
    while i < len(body) - 1 and body[i:i + 1] == "0":
        i += 1
    d = body[i:]
    if len(d) > 19:
        return None
    if len(d) == 19:
        limit = "9223372036854775807"
        if neg:
            limit = "9223372036854775808"
        if d > limit:
            return None
    v = 0
    for c in d:
        dig = ord(c) - 48
        if neg:
            v = v * 10 - dig
        else:
            v = v * 10 + dig
    return v


def parse_addr(s: str) -> int | None:
    if len(s) == 0:
        return None
    for c in s:
        if not is_digit(c):
            return None
    v = parse_int_lit(s)
    if v is None:
        return None
    if v > 255:
        return None
    return v


def chk(x: big) -> int | None:
    if x > 9223372036854775807 or x < -9223372036854775807 - 1:
        return None
    return int(x)


def arith(op: str, a: int, b: int) -> int | None:
    x: big = a
    y: big = b
    if op == "add":
        return chk(x + y)
    if op == "sub":
        return chk(x - y)
    return chk(x * y)


def tdiv(a: int, b: int) -> big:
    x: big = a
    y: big = b
    q = x // y
    r = x % y
    if r != 0 and (x < 0) != (y < 0):
        q = q + 1
    return q


def tmod(a: int, b: int) -> int:
    x: big = a
    y: big = b
    q = tdiv(a, b)
    return int(x - y * q)


def main():
    lines = read_lines()
    prog: list[str] = []
    data: list[str] = []
    seen_sep = False
    for ln in lines:
        if seen_sep:
            data.append(ln)
        elif ln == "---":
            seen_sep = True
        else:
            prog.append(ln)

    need: dict[str, int] = {"push": 0, "pop": 1, "dup": 1, "swap": 2, "over": 2, "rot": 3, "add": 2, "sub": 2, "mul": 2, "div": 2, "mod": 2, "neg": 1, "eq": 2, "lt": 2, "gt": 2, "not": 1, "depth": 0, "load": 0, "store": 1, "loadi": 1, "storei": 2, "jmp": 0, "jz": 1, "jnz": 1, "call": 0, "ret": 0, "print": 1, "emit": 1, "read": 0, "halt": 0}
    argn: dict[str, int] = {"push": 1, "load": 1, "store": 1, "jmp": 1, "jz": 1, "jnz": 1, "call": 1}

    nlines = len(prog)
    err: list[str] = []
    for i in range(nlines):
        err.append("")
    ops: list[str] = []
    iline: list[int] = []
    iarg: list[int] = []
    istr: list[str] = []
    labels: dict[str, int] = {}

    for li in range(nlines):
        toks = split_tokens(prog[li], True)
        msg = ""
        rest = toks
        if len(toks) > 0 and ends_colon(toks[0]):
            lab = toks[0][0:len(toks[0]) - 1]
            rest = toks[1:]
            if not is_label_name(lab):
                msg = "bad label"
            elif lab in labels:
                msg = "duplicate label " + lab
            else:
                labels[lab] = len(ops)
        ival = 0
        sval = ""
        if msg == "" and len(rest) > 0:
            iname = rest[0]
            nargs = len(rest) - 1
            if iname not in need:
                msg = "unknown instruction " + iname
            elif iname in argn and nargs != 1:
                msg = "wrong operand count"
            elif iname not in argn and nargs != 0:
                msg = "wrong operand count"
            elif iname == "push":
                pv = parse_int_lit(rest[1])
                if pv is None:
                    msg = "bad operand " + rest[1]
                ival = pv ?? 0
            elif iname == "load" or iname == "store":
                av = parse_addr(rest[1])
                if av is None:
                    msg = "bad operand " + rest[1]
                ival = av ?? 0
            elif iname in argn:
                if is_label_name(rest[1]):
                    sval = rest[1]
                else:
                    msg = "bad operand " + rest[1]
            if msg == "":
                ops.append(iname)
                iline.append(li + 1)
                iarg.append(ival)
                istr.append(sval)
        err[li] = msg

    ni = len(ops)
    itarget: list[int] = []
    for i in range(ni):
        t = 0
        if istr[i] != "":
            if istr[i] in labels:
                t = labels[istr[i]]
            else:
                err[iline[i] - 1] = "undefined label " + istr[i]
        itarget.append(t)

    bad = 0
    for li in range(nlines):
        if err[li] != "":
            bad += 1
            print("error line " + str(li + 1) + ": " + err[li])
    if bad > 0:
        print("failed: " + str(bad))
        return

    inputs: list[int] = []
    for ln in data:
        for tok in split_tokens(ln, False):
            inputs.append(int(tok))

    stack: list[int] = []
    calls: list[int] = []
    mem: list[int] = []
    for k in range(256):
        mem.append(0)
    n = len(ops)
    ip = 0
    steps = 0
    maxd = 0
    pc = 0
    running = True
    finished_ok = True
    halted = False
    err_line = 0
    err_msg = ""
    out_any = False
    last_nl = True

    while running:
        if pc >= n:
            running = False
        elif steps >= 100000:
            running = False
            finished_ok = False
            err_line = iline[pc]
            err_msg = "step limit"
        else:
            op = ops[pc]
            steps += 1
            ss = len(stack)
            nxt = pc + 1
            emsg = ""
            if ss < need[op]:
                emsg = "stack underflow"
            elif op == "push":
                if ss >= 1000:
                    emsg = "stack overflow"
                else:
                    stack.append(iarg[pc])
            elif op == "pop":
                stack.pop()
            elif op == "dup":
                if ss >= 1000:
                    emsg = "stack overflow"
                else:
                    stack.append(stack[ss - 1])
            elif op == "swap":
                t = stack[ss - 1]
                stack[ss - 1] = stack[ss - 2]
                stack[ss - 2] = t
            elif op == "over":
                if ss >= 1000:
                    emsg = "stack overflow"
                else:
                    stack.append(stack[ss - 2])
            elif op == "rot":
                ra = stack[ss - 3]
                rb = stack[ss - 2]
                rc = stack[ss - 1]
                stack[ss - 3] = rb
                stack[ss - 2] = rc
                stack[ss - 1] = ra
            elif op == "add" or op == "sub" or op == "mul":
                r = arith(op, stack[ss - 2], stack[ss - 1])
                if r is None:
                    emsg = "integer overflow"
                else:
                    stack.pop()
                    stack[ss - 2] = r ?? 0
            elif op == "div" or op == "mod":
                a = stack[ss - 2]
                b = stack[ss - 1]
                if b == 0:
                    emsg = "division by zero"
                elif op == "mod":
                    stack.pop()
                    stack[ss - 2] = tmod(a, b)
                else:
                    q = chk(tdiv(a, b))
                    if q is None:
                        emsg = "integer overflow"
                    else:
                        stack.pop()
                        stack[ss - 2] = q ?? 0
            elif op == "neg":
                r = arith("sub", 0, stack[ss - 1])
                if r is None:
                    emsg = "integer overflow"
                else:
                    stack[ss - 1] = r ?? 0
            elif op == "eq" or op == "lt" or op == "gt":
                a = stack[ss - 2]
                b = stack[ss - 1]
                res = 0
                if op == "eq":
                    if a == b:
                        res = 1
                elif op == "lt":
                    if a < b:
                        res = 1
                else:
                    if a > b:
                        res = 1
                stack.pop()
                stack[ss - 2] = res
            elif op == "not":
                if stack[ss - 1] == 0:
                    stack[ss - 1] = 1
                else:
                    stack[ss - 1] = 0
            elif op == "depth":
                if ss >= 1000:
                    emsg = "stack overflow"
                else:
                    stack.append(ss)
            elif op == "load":
                if ss >= 1000:
                    emsg = "stack overflow"
                else:
                    stack.append(mem[iarg[pc]])
            elif op == "store":
                v = stack.pop()
                mem[iarg[pc]] = v
            elif op == "loadi":
                k = stack[ss - 1]
                if k < 0 or k > 255:
                    emsg = "bad address"
                else:
                    stack[ss - 1] = mem[k]
            elif op == "storei":
                k = stack[ss - 1]
                if k < 0 or k > 255:
                    emsg = "bad address"
                else:
                    mem[k] = stack[ss - 2]
                    stack.pop()
                    stack.pop()
            elif op == "jmp":
                nxt = itarget[pc]
            elif op == "jz" or op == "jnz":
                v = stack.pop()
                jump = (v == 0)
                if op == "jnz":
                    jump = not jump
                if jump:
                    nxt = itarget[pc]
            elif op == "call":
                if len(calls) >= 100:
                    emsg = "call stack overflow"
                else:
                    calls.append(pc + 1)
                    nxt = itarget[pc]
            elif op == "ret":
                if len(calls) == 0:
                    emsg = "return without call"
                else:
                    nxt = calls.pop()
            elif op == "print":
                v = stack.pop()
                print(v)
                out_any = True
                last_nl = True
            elif op == "emit":
                c = stack[ss - 1]
                if c == 10 or (c >= 32 and c <= 126):
                    stack.pop()
                    print(chr(c), end="")
                    out_any = True
                    last_nl = (c == 10)
                else:
                    emsg = "bad character"
            elif op == "read":
                if ip >= len(inputs):
                    emsg = "end of input"
                elif ss >= 1000:
                    emsg = "stack overflow"
                else:
                    stack.append(inputs[ip])
                    ip += 1
            elif op == "halt":
                halted = True

            if emsg != "":
                running = False
                finished_ok = False
                err_line = iline[pc]
                err_msg = emsg
            elif halted:
                running = False
            else:
                pc = nxt
                if len(stack) > maxd:
                    maxd = len(stack)

    if out_any and not last_nl:
        print("")
    if finished_ok:
        print("halted")
    else:
        print("error line " + str(err_line) + ": " + err_msg)
    print("steps " + str(steps) + " max " + str(maxd))
    if len(stack) == 0:
        print("stack: empty")
    else:
        sl = "stack:"
        for v in stack:
            sl += " " + str(v)
        print(sl)
    cells = ""
    for k in range(256):
        if mem[k] != 0:
            cells += " " + str(k) + "=" + str(mem[k])
    if cells == "":
        print("memory: empty")
    else:
        print("memory:" + cells)
```