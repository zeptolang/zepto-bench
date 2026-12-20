```zepto
import sys

MAXV: int = 9223372036854775807
MINV: int = -9223372036854775807 - 1

ARITY: dict[str, int] = {
    "push": 1, "pop": 0, "dup": 0, "swap": 0, "over": 0, "rot": 0,
    "add": 0, "sub": 0, "mul": 0, "div": 0, "mod": 0, "neg": 0,
    "eq": 0, "lt": 0, "gt": 0, "not": 0, "depth": 0,
    "load": 1, "store": 1, "loadi": 0, "storei": 0,
    "jmp": 1, "jz": 1, "jnz": 1, "call": 1, "ret": 0,
    "print": 0, "emit": 0, "read": 0, "halt": 0,
}

NEED: dict[str, int] = {
    "push": 0, "pop": 1, "dup": 1, "swap": 2, "over": 2, "rot": 3,
    "add": 2, "sub": 2, "mul": 2, "div": 2, "mod": 2, "neg": 1,
    "eq": 2, "lt": 2, "gt": 2, "not": 1, "depth": 0,
    "load": 0, "store": 1, "loadi": 1, "storei": 2,
    "jmp": 0, "jz": 1, "jnz": 1, "call": 0, "ret": 0,
    "print": 1, "emit": 1, "read": 0, "halt": 0,
}


def tokenize(line: str) -> list[str]:
    idx: int = line.find(";")
    body: str = line
    if idx >= 0:
        body = line[:idx]
    body = body.replace("\t", " ")
    out: list[str] = []
    for t in body.split(" "):
        if t != "":
            out.append(t)
    return out


def is_label_name(s: str) -> bool:
    if len(s) == 0:
        return False
    i: int = 0
    for c in s:
        o: int = ord(c)
        letter: bool = (o >= 65 and o <= 90) or (o >= 97 and o <= 122) or o == 95
        digit: bool = o >= 48 and o <= 57
        if i == 0:
            if not letter:
                return False
        else:
            if not (letter or digit):
                return False
        i += 1
    return True


def parse_push(s: str) -> tuple[bool, int]:
    neg: bool = False
    body: str = s
    if len(s) > 0 and s[0] == "-":
        neg = True
        body = s[1:]
    if len(body) == 0:
        return (False, 0)
    for c in body:
        o: int = ord(c)
        if o < 48 or o > 57:
            return (False, 0)
    i: int = 0
    while i < len(body) - 1 and body[i] == "0":
        i += 1
    digits: str = body[i:]
    limit: str = "9223372036854775807"
    if neg:
        limit = "9223372036854775808"
    if len(digits) > 19 or (len(digits) == 19 and digits > limit):
        return (False, 0)
    v: int = 0
    for c in digits:
        dg: int = ord(c) - 48
        if neg:
            v = v * 10 - dg
        else:
            v = v * 10 + dg
    return (True, v)


def parse_cell(s: str) -> tuple[bool, int]:
    if len(s) == 0:
        return (False, 0)
    v: int = 0
    for c in s:
        o: int = ord(c)
        if o < 48 or o > 57:
            return (False, 0)
        v = v * 10 + (o - 48)
        if v > 1000:
            v = 1000
    if v > 255:
        return (False, 0)
    return (True, v)


def trunc_div(a: int, b: int) -> int:
    q: int = a // b
    if a % b != 0 and ((a < 0) != (b < 0)):
        q = q + 1
    return q


def add_ok(a: int, b: int) -> tuple[bool, int]:
    if b > 0 and a > MAXV - b:
        return (False, 0)
    if b < 0 and a < MINV - b:
        return (False, 0)
    return (True, a + b)


def sub_ok(a: int, b: int) -> tuple[bool, int]:
    if b < 0 and a > MAXV + b:
        return (False, 0)
    if b > 0 and a < MINV + b:
        return (False, 0)
    return (True, a - b)


def mul_ok(a: int, b: int) -> tuple[bool, int]:
    r: big = big(a) * big(b)
    if r > big(MAXV) or r < big(MINV):
        return (False, 0)
    return (True, int(r))


def div_ok(a: int, b: int) -> tuple[bool, int]:
    if a == MINV and b == -1:
        return (False, 0)
    return (True, trunc_div(a, b))


def mod_ok(a: int, b: int) -> tuple[bool, int]:
    if b == -1:
        return (True, 0)
    q: int = trunc_div(a, b)
    return (True, a - b * q)


def main() -> None:
    data: str = sys.stdin.read()
    alllines: list[str] = data.split("\n")
    prog_lines: list[str] = []
    data_lines: list[str] = []
    seen_sep: bool = False
    ln: str = ""
    for raw in alllines:
        ln = raw
        if len(ln) > 0 and ln[-1] == "\r":
            ln = ln[:-1]
        if seen_sep:
            data_lines.append(ln)
        elif ln == "---":
            seen_sep = True
        else:
            prog_lines.append(ln)

    inp: list[int] = []
    tok: str = ""
    ok: bool = False
    v: int = 0
    for dl in data_lines:
        for tok in dl.replace("\t", " ").split(" "):
            if tok != "":
                ok, v = parse_push(tok)
                if ok:
                    inp.append(v)

    # pass A: labels, targets, duplicates
    toks: list[str] = []
    lname: str = ""
    isdup: bool = False
    defined: dict[str, int] = {}
    dupflag: list[bool] = []
    ninstr: int = 0
    for ln in prog_lines:
        toks = tokenize(ln)
        isdup = False
        if len(toks) > 0 and toks[0].endswith(":"):
            lname = toks[0][:-1]
            if is_label_name(lname):
                if lname in defined:
                    isdup = True
                else:
                    defined[lname] = ninstr
            toks = toks[1:]
        dupflag.append(isdup)
        if len(toks) > 0:
            ninstr += 1

    # pass B: errors and instructions
    errors: list[str] = []
    ilines: list[int] = []
    inames: list[str] = []
    iargs: list[int] = []
    li: int = 0
    lineno: int = 0
    haslab: bool = False
    hasinstr: bool = False
    name: str = ""
    ops: list[str] = []
    arg: int = 0
    msg: str = ""
    for li in range(len(prog_lines)):
        toks = tokenize(prog_lines[li])
        lineno = li + 1
        haslab = False
        lname = ""
        if len(toks) > 0 and toks[0].endswith(":"):
            haslab = True
            lname = toks[0][:-1]
            toks = toks[1:]
        hasinstr = len(toks) > 0
        name = ""
        ops = []
        arg = 0
        msg = ""
        if hasinstr:
            name = toks[0]
            ops = toks[1:]
        if haslab and not is_label_name(lname):
            msg = "bad label"
        elif haslab and dupflag[li]:
            msg = "duplicate label " + lname
        elif hasinstr:
            if not (name in ARITY):
                msg = "unknown instruction " + name
            elif len(ops) != ARITY[name]:
                msg = "wrong operand count"
            elif name == "push":
                ok, v = parse_push(ops[0])
                if ok:
                    arg = v
                else:
                    msg = "bad operand " + ops[0]
            elif name == "load" or name == "store":
                ok, v = parse_cell(ops[0])
                if ok:
                    arg = v
                else:
                    msg = "bad operand " + ops[0]
            elif name == "jmp" or name == "jz" or name == "jnz" or name == "call":
                if not is_label_name(ops[0]):
                    msg = "bad operand " + ops[0]
                elif not (ops[0] in defined):
                    msg = "undefined label " + ops[0]
                else:
                    arg = defined[ops[0]]
        if hasinstr:
            ilines.append(lineno)
            inames.append(name)
            iargs.append(arg)
        if msg != "":
            errors.append("error line " + str(lineno) + ": " + msg)

    if len(errors) > 0:
        res0: str = ""
        for e in errors:
            res0 += e + "\n"
        res0 += "failed: " + str(len(errors)) + "\n"
        sys.stdout.write(res0)
        return

    # run
    stack: list[int] = []
    calls: list[int] = []
    mem: list[int] = []
    k: int = 0
    for k in range(256):
        mem.append(0)
    outp: list[str] = []
    ip: int = 0
    pc: int = 0
    steps: int = 0
    maxd: int = 0
    err: str = ""
    errline: int = 0
    nins: int = len(inames)
    d: int = 0
    npc: int = 0
    a: int = 0
    b: int = 0
    r: int = 0
    rv: int = 0
    t: int = 0
    x: int = 0
    kk: int = 0
    while pc < nins:
        if steps >= 100000:
            err = "step limit"
            errline = ilines[pc]
            break
        steps += 1
        name = inames[pc]
        arg = iargs[pc]
        errline = ilines[pc]
        d = len(stack)
        npc = pc + 1
        msg = ""
        if name == "halt":
            break
        if d < NEED[name]:
            msg = "stack underflow"
        elif name == "push":
            if d + 1 > 1000:
                msg = "stack overflow"
            else:
                stack.append(arg)
        elif name == "pop":
            stack.pop()
        elif name == "dup":
            if d + 1 > 1000:
                msg = "stack overflow"
            else:
                stack.append(stack[d - 1])
        elif name == "swap":
            t = stack[d - 1]
            stack[d - 1] = stack[d - 2]
            stack[d - 2] = t
        elif name == "over":
            if d + 1 > 1000:
                msg = "stack overflow"
            else:
                stack.append(stack[d - 2])
        elif name == "rot":
            x = stack[d - 3]
            stack[d - 3] = stack[d - 2]
            stack[d - 2] = stack[d - 1]
            stack[d - 1] = x
        elif name == "add" or name == "sub" or name == "mul" or name == "div" or name == "mod":
            a = stack[d - 2]
            b = stack[d - 1]
            ok = False
            r = 0
            if name == "add":
                ok, r = add_ok(a, b)
            elif name == "sub":
                ok, r = sub_ok(a, b)
            elif name == "mul":
                ok, r = mul_ok(a, b)
            elif name == "div":
                if b == 0:
                    msg = "division by zero"
                else:
                    ok, r = div_ok(a, b)
            else:
                if b == 0:
                    msg = "division by zero"
                else:
                    ok, r = mod_ok(a, b)
            if msg == "" and not ok:
                msg = "integer overflow"
            if msg == "":
                stack.pop()
                stack.pop()
                stack.append(r)
        elif name == "neg":
            if stack[d - 1] == MINV:
                msg = "integer overflow"
            else:
                stack[d - 1] = -stack[d - 1]
        elif name == "eq" or name == "lt" or name == "gt":
            a = stack[d - 2]
            b = stack[d - 1]
            rv = 0
            if name == "eq":
                if a == b:
                    rv = 1
            elif name == "lt":
                if a < b:
                    rv = 1
            else:
                if a > b:
                    rv = 1
            stack.pop()
            stack.pop()
            stack.append(rv)
        elif name == "not":
            if stack[d - 1] == 0:
                stack[d - 1] = 1
            else:
                stack[d - 1] = 0
        elif name == "depth":
            if d + 1 > 1000:
                msg = "stack overflow"
            else:
                stack.append(d)
        elif name == "load":
            if d + 1 > 1000:
                msg = "stack overflow"
            else:
                stack.append(mem[arg])
        elif name == "store":
            v = stack.pop()
            mem[arg] = v
        elif name == "loadi":
            kk = stack[d - 1]
            if kk < 0 or kk > 255:
                msg = "bad address"
            else:
                stack[d - 1] = mem[kk]
        elif name == "storei":
            v = stack[d - 2]
            kk = stack[d - 1]
            if kk < 0 or kk > 255:
                msg = "bad address"
            else:
                mem[kk] = v
                stack.pop()
                stack.pop()
        elif name == "jmp":
            npc = arg
        elif name == "jz":
            a = stack.pop()
            if a == 0:
                npc = arg
        elif name == "jnz":
            a = stack.pop()
            if a != 0:
                npc = arg
        elif name == "call":
            if len(calls) >= 100:
                msg = "call stack overflow"
            else:
                calls.append(pc + 1)
                npc = arg
        elif name == "ret":
            if len(calls) == 0:
                msg = "return without call"
            else:
                npc = calls.pop()
        elif name == "print":
            v = stack.pop()
            outp.append(str(v) + "\n")
        elif name == "emit":
            a = stack[d - 1]
            if a == 10 or (a >= 32 and a <= 126):
                stack.pop()
                outp.append(chr(a))
            else:
                msg = "bad character"
        elif name == "read":
            if ip >= len(inp):
                msg = "end of input"
            elif d + 1 > 1000:
                msg = "stack overflow"
            else:
                stack.append(inp[ip])
                ip += 1
        if msg != "":
            err = msg
            break
        pc = npc
        if len(stack) > maxd:
            maxd = len(stack)

    text: str = "".join(outp)
    res: str = text
    if len(text) > 0 and not text.endswith("\n"):
        res = text + "\n"
    if err == "":
        res += "halted\n"
    else:
        res += "error line " + str(errline) + ": " + err + "\n"
    res += "steps " + str(steps) + " max " + str(maxd) + "\n"
    if len(stack) == 0:
        res += "stack: empty\n"
    else:
        res += "stack: " + " ".join([str(sv) for sv in stack]) + "\n"
    items: list[str] = []
    for k in range(256):
        if mem[k] != 0:
            items.append(str(k) + "=" + str(mem[k]))
    if len(items) == 0:
        res += "memory: empty\n"
    else:
        res += "memory: " + " ".join(items) + "\n"
    sys.stdout.write(res)


main()
```