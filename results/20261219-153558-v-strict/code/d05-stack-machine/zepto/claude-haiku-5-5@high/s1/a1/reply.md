```zepto
import sys

MAXV: int = 9223372036854775807
MINV: int = -9223372036854775807 - 1

class Op:
    name: str
    arg: int
    label: str
    target: int
    line: int

NEEDS: dict[str, int] = {"push": 0, "pop": 1, "dup": 1, "swap": 2, "over": 2, "rot": 3, "add": 2, "sub": 2, "mul": 2, "div": 2, "mod": 2, "neg": 1, "eq": 2, "lt": 2, "gt": 2, "not": 1, "depth": 0, "load": 0, "store": 1, "loadi": 1, "storei": 2, "jmp": 0, "jz": 1, "jnz": 1, "call": 0, "ret": 0, "print": 1, "emit": 1, "read": 0, "halt": 0}
ONE_ARG: set[str] = {"push", "load", "store", "jmp", "jz", "jnz", "call"}
JUMPS: set[str] = {"jmp", "jz", "jnz", "call"}
BIN: set[str] = {"add", "sub", "mul", "div", "mod", "eq", "lt", "gt"}

def is_digits(s: str) -> bool:
    if len(s) == 0:
        return False
    for c in s:
        o = ord(c)
        if o < 48 or o > 57:
            return False
    return True

def is_label_name(s: str) -> bool:
    if len(s) == 0:
        return False
    for i in range(len(s)):
        o = ord(s[i])
        letter = (o >= 65 and o <= 90) or (o >= 97 and o <= 122)
        digit = o >= 48 and o <= 57
        if i == 0:
            if not (letter or o == 95):
                return False
        elif not (letter or digit or o == 95):
            return False
    return True

def strip_zeros(s: str) -> str:
    k = 0
    while k < len(s) - 1 and s[k] == "0":
        k += 1
    return s[k:]

def valid_cell(s: str) -> bool:
    if not is_digits(s):
        return False
    d = strip_zeros(s)
    if len(d) > 3:
        return False
    return int(d) <= 255

def valid_push(s: str) -> bool:
    neg = len(s) > 0 and s[0] == "-"
    t = s
    if neg:
        t = s[1:]
    if not is_digits(t):
        return False
    d = strip_zeros(t)
    if len(d) < 19:
        return True
    if len(d) > 19:
        return False
    if neg:
        return d <= "9223372036854775808"
    return d <= "9223372036854775807"

def parse_push(s: str) -> int:
    neg = len(s) > 0 and s[0] == "-"
    t = s
    if neg:
        t = s[1:]
    d = strip_zeros(t)
    if neg:
        return int("-" + d)
    return int(d)

def tokenize(line: str) -> list[str]:
    body = line
    k = body.find(";")
    if k >= 0:
        body = body[:k]
    body = body.replace("\t", " ")
    toks: list[str] = []
    for p in body.split(" "):
        if p != "":
            toks.append(p)
    return toks

def fits(r: big) -> bool:
    return r >= big(MINV) and r <= big(MAXV)

def binop(name: str, a: int, b: int) -> tuple[str, int]:
    if name == "eq":
        return ("", 1 if a == b else 0)
    if name == "lt":
        return ("", 1 if a < b else 0)
    if name == "gt":
        return ("", 1 if a > b else 0)
    if name == "div" or name == "mod":
        if b == 0:
            return ("division by zero", 0)
        if name == "mod":
            if b == -1:
                return ("", 0)
            rem = a % b
            if rem != 0 and ((a < 0) != (b < 0)):
                rem = rem - b
            return ("", rem)
        if b == -1:
            if a == MINV:
                return ("integer overflow", 0)
            return ("", -a)
        q = a // b
        if a % b != 0 and ((a < 0) != (b < 0)):
            q = q + 1
        return ("", q)
    if name == "add":
        r = big(a) + big(b)
    elif name == "sub":
        r = big(a) - big(b)
    else:
        r = big(a) * big(b)
    if fits(r):
        return ("", int(r))
    return ("integer overflow", 0)

def main() -> None:
    text = sys.stdin.read()
    all_lines = text.splitlines()
    prog_lines: list[str] = []
    data_lines: list[str] = []
    found = False
    for ln in all_lines:
        if found:
            data_lines.append(ln)
        elif ln == "---":
            found = True
        else:
            prog_lines.append(ln)
    data: list[int] = []
    for ln in data_lines:
        for tok in tokenize(ln):
            data.append(int(tok))

    nrec = len(prog_lines)
    rec_has: list[bool] = []
    rec_label: list[str] = []
    rec_instr: list[list[str]] = []
    for ln in prog_lines:
        toks = tokenize(ln)
        if len(toks) > 0 and toks[0].endswith(":"):
            rec_has.append(True)
            rec_label.append(toks[0][:-1])
            rec_instr.append(toks[1:])
        else:
            rec_has.append(False)
            rec_label.append("")
            rec_instr.append(toks)

    defined: set[str] = set()
    for i in range(nrec):
        if rec_has[i] and is_label_name(rec_label[i]):
            defined.add(rec_label[i])

    seen: set[str] = set()
    err_lines: list[int] = []
    err_msgs: list[str] = []
    for i in range(nrec):
        msg = ""
        ins = rec_instr[i]
        has = rec_has[i]
        lab = rec_label[i]
        if has:
            if not is_label_name(lab):
                msg = "bad label"
            elif lab in seen:
                msg = "duplicate label " + lab
            else:
                seen.add(lab)
        if msg == "" and len(ins) > 0:
            name = ins[0]
            nops = len(ins) - 1
            if name not in NEEDS:
                msg = "unknown instruction " + name
            elif nops != (1 if name in ONE_ARG else 0):
                msg = "wrong operand count"
            elif name == "push" and not valid_push(ins[1]):
                msg = "bad operand " + ins[1]
            elif (name == "load" or name == "store") and not valid_cell(ins[1]):
                msg = "bad operand " + ins[1]
            elif name in JUMPS and not is_label_name(ins[1]):
                msg = "bad operand " + ins[1]
            elif name in JUMPS and ins[1] not in defined:
                msg = "undefined label " + ins[1]
        if msg != "":
            err_lines.append(i + 1)
            err_msgs.append(msg)

    if len(err_lines) > 0:
        buf = ""
        for j in range(len(err_lines)):
            buf += "error line " + str(err_lines[j]) + ": " + err_msgs[j] + "\n"
        buf += "failed: " + str(len(err_lines)) + "\n"
        sys.stdout.write(buf)
        return

    ops: list[Op] = []
    labels: dict[str, int] = {}
    for i in range(nrec):
        if rec_has[i]:
            labels[rec_label[i]] = len(ops)
        ins = rec_instr[i]
        if len(ins) > 0:
            name = ins[0]
            arg = 0
            lab = ""
            if name == "push":
                arg = parse_push(ins[1])
            elif name == "load" or name == "store":
                arg = int(strip_zeros(ins[1]))
            elif name in JUMPS:
                lab = ins[1]
            ops.append(Op(name, arg, lab, 0, i + 1))
    for op in ops:
        if op.name in JUMPS:
            op.target = labels[op.label]

    n = len(ops)
    stack: list[int] = []
    calls: list[int] = []
    mem: list[int] = [0] * 256
    out = ""
    pc = 0
    steps = 0
    maxd = 0
    errtext = ""
    dataidx = 0
    ndata = len(data)
    while pc < n:
        op = ops[pc]
        if steps >= 100000:
            errtext = "error line " + str(op.line) + ": step limit"
            break
        name = op.name
        if name == "halt":
            steps += 1
            break
        msg = ""
        nxt = pc + 1
        if len(stack) < NEEDS[name]:
            msg = "stack underflow"
        elif name == "push":
            if len(stack) >= 1000:
                msg = "stack overflow"
            else:
                stack.append(op.arg)
        elif name == "pop":
            stack.pop()
        elif name == "dup":
            if len(stack) >= 1000:
                msg = "stack overflow"
            else:
                stack.append(stack[-1])
        elif name == "swap":
            x = stack.pop()
            y = stack.pop()
            stack.append(x)
            stack.append(y)
        elif name == "over":
            if len(stack) >= 1000:
                msg = "stack overflow"
            else:
                stack.append(stack[-2])
        elif name == "rot":
            c = stack.pop()
            b = stack.pop()
            a = stack.pop()
            stack.append(b)
            stack.append(c)
            stack.append(a)
        elif name in BIN:
            m2, r = binop(name, stack[-2], stack[-1])
            if m2 != "":
                msg = m2
            else:
                stack.pop()
                stack.pop()
                stack.append(r)
        elif name == "neg":
            if stack[-1] == MINV:
                msg = "integer overflow"
            else:
                stack[-1] = -stack[-1]
        elif name == "not":
            stack[-1] = 1 if stack[-1] == 0 else 0
        elif name == "depth":
            if len(stack) >= 1000:
                msg = "stack overflow"
            else:
                stack.append(len(stack))
        elif name == "load":
            if len(stack) >= 1000:
                msg = "stack overflow"
            else:
                stack.append(mem[op.arg])
        elif name == "store":
            mem[op.arg] = stack.pop()
        elif name == "loadi":
            k = stack[-1]
            if k < 0 or k > 255:
                msg = "bad address"
            else:
                stack[-1] = mem[k]
        elif name == "storei":
            k = stack[-1]
            if k < 0 or k > 255:
                msg = "bad address"
            else:
                stack.pop()
                mem[k] = stack.pop()
        elif name == "jmp":
            nxt = op.target
        elif name == "jz":
            if stack.pop() == 0:
                nxt = op.target
        elif name == "jnz":
            if stack.pop() != 0:
                nxt = op.target
        elif name == "call":
            if len(calls) >= 100:
                msg = "call stack overflow"
            else:
                calls.append(pc + 1)
                nxt = op.target
        elif name == "ret":
            if len(calls) == 0:
                msg = "return without call"
            else:
                nxt = calls.pop()
        elif name == "print":
            out += str(stack.pop()) + "\n"
        elif name == "emit":
            c = stack[-1]
            if c == 10 or (c >= 32 and c <= 126):
                stack.pop()
                out += chr(c)
            else:
                msg = "bad character"
        elif name == "read":
            if dataidx >= ndata:
                msg = "end of input"
            elif len(stack) >= 1000:
                msg = "stack overflow"
            else:
                stack.append(data[dataidx])
                dataidx += 1
        steps += 1
        if msg != "":
            errtext = "error line " + str(op.line) + ": " + msg
            break
        pc = nxt
        if len(stack) > maxd:
            maxd = len(stack)

    if len(out) > 0 and not out.endswith("\n"):
        out += "\n"
    buf = out
    if errtext == "":
        buf += "halted\n"
    else:
        buf += errtext + "\n"
    buf += "steps " + str(steps) + " max " + str(maxd) + "\n"
    if len(stack) == 0:
        buf += "stack: empty\n"
    else:
        buf += "stack:"
        for v in stack:
            buf += " " + str(v)
        buf += "\n"
    mline = ""
    for k in range(256):
        if mem[k] != 0:
            mline += " " + str(k) + "=" + str(mem[k])
    if mline == "":
        buf += "memory: empty\n"
    else:
        buf += "memory:" + mline + "\n"
    sys.stdout.write(buf)

main()
```