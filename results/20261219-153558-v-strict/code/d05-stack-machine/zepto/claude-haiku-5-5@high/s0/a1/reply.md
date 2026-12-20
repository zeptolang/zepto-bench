```zepto
import sys

LO_I: int = -9223372036854775807 - 1
HI_I: int = 9223372036854775807
LO: big = big(LO_I)
HI: big = big(HI_I)

NEED: dict[str, int] = {
    "push": 0,
    "pop": 1,
    "dup": 1,
    "swap": 2,
    "over": 2,
    "rot": 3,
    "add": 2,
    "sub": 2,
    "mul": 2,
    "div": 2,
    "mod": 2,
    "neg": 1,
    "eq": 2,
    "lt": 2,
    "gt": 2,
    "not": 1,
    "depth": 0,
    "load": 0,
    "store": 1,
    "loadi": 1,
    "storei": 2,
    "jmp": 0,
    "jz": 1,
    "jnz": 1,
    "call": 0,
    "ret": 0,
    "print": 1,
    "emit": 1,
    "read": 0,
    "halt": 0,
}

ONE: list[str] = ["push", "load", "store", "jmp", "jz", "jnz", "call"]
JUMPS: list[str] = ["jmp", "jz", "jnz", "call"]


def is_digit(c: str) -> bool:
    return "0" <= c <= "9"


def is_name_char(c: str) -> bool:
    return ("a" <= c <= "z") or ("A" <= c <= "Z") or ("0" <= c <= "9") or c == "_"


def valid_label(s: str) -> bool:
    if len(s) == 0:
        return False
    c0 = s[0]
    if not (("a" <= c0 <= "z") or ("A" <= c0 <= "Z") or c0 == "_"):
        return False
    for c in s:
        if not is_name_char(c):
            return False
    return True


def strip_comment(line: str) -> str:
    idx = line.find(";")
    if idx >= 0:
        return line[:idx]
    return line


def tokenize(line: str) -> list[str]:
    toks: list[str] = []
    cur = ""
    for ch in line:
        if ch == " " or ch == "\t":
            if cur != "":
                toks.append(cur)
                cur = ""
        else:
            cur = cur + ch
    if cur != "":
        toks.append(cur)
    return toks


def parse_push(s: str) -> tuple[bool, int]:
    neg = False
    body = s
    if s.startswith("-"):
        neg = True
        body = s[1:]
    if body == "":
        return (False, 0)
    m: big = big(0)
    for ch in body:
        if not is_digit(ch):
            return (False, 0)
        m = m * 10 + (ord(ch) - 48)
    v: big = m
    if neg:
        v = -m
    if v < LO or v > HI:
        return (False, 0)
    return (True, int(v))


def parse_cell(s: str) -> tuple[bool, int]:
    if s == "":
        return (False, 0)
    v = 0
    for ch in s:
        if not is_digit(ch):
            return (False, 0)
        if v <= 255:
            v = v * 10 + (ord(ch) - 48)
    if v > 255:
        return (False, 0)
    return (True, v)


def check_inst(body: list[str], labels: dict[str, int]) -> str:
    name: str = body[0]
    args: list[str] = body[1:]
    if name not in NEED:
        return "unknown instruction " + name
    want = 0
    if name in ONE:
        want = 1
    if len(args) != want:
        return "wrong operand count"
    if name == "push":
        ok, pv = parse_push(args[0])
        if not ok:
            return "bad operand " + args[0]
    elif name == "load" or name == "store":
        ok, cv = parse_cell(args[0])
        if not ok:
            return "bad operand " + args[0]
    elif name in JUMPS:
        if not valid_label(args[0]):
            return "bad operand " + args[0]
        if args[0] not in labels:
            return "undefined label " + args[0]
    return ""


def tdiv(a: int, b: int) -> int:
    q: int = a // b
    if a % b != 0 and ((a < 0) != (b < 0)):
        q = q + 1
    return q


def run(ops: list[str], argv: list[int], lines: list[int], data: list[int]) -> str:
    stack: list[int] = []
    calls: list[int] = []
    mem: list[int] = []
    for _ in range(256):
        mem.append(0)
    out: list[str] = []
    pc: int = 0
    steps: int = 0
    maxd: int = 0
    dp: int = 0
    n: int = len(ops)
    status: str = "halted"
    x: big = big(0)
    y: big = big(0)
    r: big = big(0)
    while pc < n:
        if steps >= 100000:
            status = "error line " + str(lines[pc]) + ": step limit"
            break
        op = ops[pc]
        ln = lines[pc]
        steps += 1
        err = ""
        d = len(stack)
        nxt = pc + 1
        if d < NEED[op]:
            err = "stack underflow"
        elif op == "push":
            if d >= 1000:
                err = "stack overflow"
            else:
                stack.append(argv[pc])
        elif op == "pop":
            stack.pop()
        elif op == "dup":
            if d >= 1000:
                err = "stack overflow"
            else:
                stack.append(stack[d - 1])
        elif op == "swap":
            t = stack[d - 1]
            stack[d - 1] = stack[d - 2]
            stack[d - 2] = t
        elif op == "over":
            if d >= 1000:
                err = "stack overflow"
            else:
                stack.append(stack[d - 2])
        elif op == "rot":
            a = stack[d - 3]
            stack[d - 3] = stack[d - 2]
            stack[d - 2] = stack[d - 1]
            stack[d - 1] = a
        elif op == "add" or op == "sub" or op == "mul":
            x = big(stack[d - 2])
            y = big(stack[d - 1])
            if op == "add":
                r = x + y
            elif op == "sub":
                r = x - y
            else:
                r = x * y
            if r < LO or r > HI:
                err = "integer overflow"
            else:
                stack.pop()
                stack[d - 2] = int(r)
        elif op == "div" or op == "mod":
            a = stack[d - 2]
            b = stack[d - 1]
            if b == 0:
                err = "division by zero"
            elif op == "div" and a == LO_I and b == -1:
                err = "integer overflow"
            else:
                res = 0
                if op == "div":
                    res = tdiv(a, b)
                elif b == -1:
                    res = 0
                else:
                    res = a - b * tdiv(a, b)
                stack.pop()
                stack[d - 2] = res
        elif op == "neg":
            if stack[d - 1] == LO_I:
                err = "integer overflow"
            else:
                stack[d - 1] = -stack[d - 1]
        elif op == "eq" or op == "lt" or op == "gt":
            a = stack[d - 2]
            b = stack[d - 1]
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
            stack[d - 2] = res
        elif op == "not":
            if stack[d - 1] == 0:
                stack[d - 1] = 1
            else:
                stack[d - 1] = 0
        elif op == "depth":
            if d >= 1000:
                err = "stack overflow"
            else:
                stack.append(d)
        elif op == "load":
            if d >= 1000:
                err = "stack overflow"
            else:
                stack.append(mem[argv[pc]])
        elif op == "store":
            mem[argv[pc]] = stack[d - 1]
            stack.pop()
        elif op == "loadi":
            k = stack[d - 1]
            if k < 0 or k > 255:
                err = "bad address"
            else:
                stack[d - 1] = mem[k]
        elif op == "storei":
            k = stack[d - 1]
            v = stack[d - 2]
            if k < 0 or k > 255:
                err = "bad address"
            else:
                mem[k] = v
                stack.pop()
                stack.pop()
        elif op == "jmp":
            nxt = argv[pc]
        elif op == "jz" or op == "jnz":
            a = stack[d - 1]
            stack.pop()
            if (a == 0) == (op == "jz"):
                nxt = argv[pc]
        elif op == "call":
            if len(calls) >= 100:
                err = "call stack overflow"
            else:
                calls.append(pc + 1)
                nxt = argv[pc]
        elif op == "ret":
            if len(calls) == 0:
                err = "return without call"
            else:
                nxt = calls.pop()
        elif op == "print":
            out.append(str(stack[d - 1]) + "\n")
            stack.pop()
        elif op == "emit":
            c = stack[d - 1]
            if c == 10 or (c >= 32 and c <= 126):
                out.append(chr(c))
                stack.pop()
            else:
                err = "bad character"
        elif op == "read":
            if dp >= len(data):
                err = "end of input"
            elif d >= 1000:
                err = "stack overflow"
            else:
                stack.append(data[dp])
                dp += 1
        elif op == "halt":
            break
        if err != "":
            status = "error line " + str(ln) + ": " + err
            break
        if len(stack) > maxd:
            maxd = len(stack)
        pc = nxt

    text = "".join(out)
    if len(text) > 0 and text[len(text) - 1] != "\n":
        text = text + "\n"
    text = text + status + "\n"
    text = text + "steps " + str(steps) + " max " + str(maxd) + "\n"
    if len(stack) == 0:
        text = text + "stack: empty\n"
    else:
        parts: list[str] = []
        for v in stack:
            parts.append(str(v))
        text = text + "stack: " + " ".join(parts) + "\n"
    cells: list[str] = []
    for k in range(256):
        if mem[k] != 0:
            cells.append(str(k) + "=" + str(mem[k]))
    if len(cells) == 0:
        text = text + "memory: empty\n"
    else:
        text = text + "memory: " + " ".join(cells) + "\n"
    return text


def main() -> None:
    text: str = sys.stdin.read()
    all_lines: list[str] = text.split("\n")
    sep = len(all_lines)
    for i in range(len(all_lines)):
        if all_lines[i] == "---":
            sep = i
            break
    prog: list[str] = all_lines[:sep]
    data: list[int] = []
    rest: list[str] = all_lines[sep + 1:]
    for line in rest:
        for tok in line.split():
            data.append(int(tok))

    nl: int = len(prog)
    pre_err: list[str] = []
    inst: list[list[str]] = []
    labels: dict[str, int] = {}
    icount: int = 0
    for i in range(nl):
        toks: list[str] = tokenize(strip_comment(prog[i]))
        pe: str = ""
        body: list[str] = toks
        if len(toks) > 0 and toks[0].endswith(":"):
            lab: str = toks[0][:-1]
            body = toks[1:]
            if not valid_label(lab):
                pe = "bad label"
            elif lab in labels:
                pe = "duplicate label " + lab
            else:
                labels[lab] = icount
        if len(body) > 0:
            icount += 1
        pre_err.append(pe)
        inst.append(body)

    errs: list[str] = []
    nerr: int = 0
    for i in range(nl):
        body = inst[i]
        if len(body) == 0:
            continue
        msg: str = pre_err[i]
        if msg == "":
            msg = check_inst(body, labels)
        if msg != "":
            errs.append("error line " + str(i + 1) + ": " + msg)
            nerr += 1

    if nerr == 0:
        ops: list[str] = []
        argv: list[int] = []
        lns: list[int] = []
        for i in range(nl):
            body = inst[i]
            if len(body) == 0:
                continue
            name = body[0]
            ops.append(name)
            lns.append(i + 1)
            if name == "push":
                pv = parse_push(body[1])
                argv.append(pv[1])
            elif name == "load" or name == "store":
                cv = parse_cell(body[1])
                argv.append(cv[1])
            elif name in JUMPS:
                argv.append(labels[body[1]])
            else:
                argv.append(0)
        res = run(ops, argv, lns, data)
        sys.stdout.write(res)
    else:
        outp = ""
        for e in errs:
            outp = outp + e + "\n"
        outp = outp + "failed: " + str(nerr) + "\n"
        sys.stdout.write(outp)


main()
```