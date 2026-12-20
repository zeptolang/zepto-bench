```zepto
class Ins:
    name: str
    line: int
    num: int
    target: int

ARITY: dict[str, int] = {"push": 1, "pop": 0, "dup": 0, "swap": 0, "over": 0, "rot": 0, "add": 0, "sub": 0, "mul": 0, "div": 0, "mod": 0, "neg": 0, "eq": 0, "lt": 0, "gt": 0, "not": 0, "depth": 0, "load": 1, "store": 1, "loadi": 0, "storei": 0, "jmp": 1, "jz": 1, "jnz": 1, "call": 1, "ret": 0, "print": 0, "emit": 0, "read": 0, "halt": 0}

NEED: dict[str, int] = {"push": 0, "pop": 1, "dup": 1, "swap": 2, "over": 2, "rot": 3, "add": 2, "sub": 2, "mul": 2, "div": 2, "mod": 2, "neg": 1, "eq": 2, "lt": 2, "gt": 2, "not": 1, "depth": 0, "load": 0, "store": 1, "loadi": 1, "storei": 2, "jmp": 0, "jz": 1, "jnz": 1, "call": 0, "ret": 0, "print": 1, "emit": 1, "read": 0, "halt": 0}

def tokenize(line: str) -> list[str]:
    s = line
    k = s.find(";")
    if k >= 0:
        s = s[:k]
    s = s.replace("\t", " ")
    res: list[str] = []
    for t in s.split(" "):
        if t != "":
            res.append(t)
    return res

def is_dig(c: int) -> bool:
    return c >= 48 and c <= 57

def name_start(c: int) -> bool:
    return (c >= 97 and c <= 122) or (c >= 65 and c <= 90) or c == 95

def valid_label(s: str) -> bool:
    if len(s) == 0:
        return False
    if not name_start(ord(s[0])):
        return False
    for i in range(1, len(s)):
        c = ord(s[i])
        if not (name_start(c) or is_dig(c)):
            return False
    return True

def strip0(d: str) -> str:
    k = 0
    while k < len(d) - 1 and d[k] == "0":
        k += 1
    return d[k:]

def int_ok(s: str) -> bool:
    neg = s.startswith("-")
    d = s
    if neg:
        d = s[1:]
    if len(d) == 0:
        return False
    for ch in d:
        if not is_dig(ord(ch)):
            return False
    dd = strip0(d)
    if len(dd) < 19:
        return True
    if len(dd) > 19:
        return False
    if neg:
        return dd <= "9223372036854775808"
    return dd <= "9223372036854775807"

def addr_ok(s: str) -> bool:
    if len(s) == 0:
        return False
    for ch in s:
        if not is_dig(ord(ch)):
            return False
    d = strip0(s)
    return len(d) <= 3 and int(d) <= 255

def check_operand(nm: str, arg: str, labels: dict[str, int]) -> str:
    if nm == "push":
        if not int_ok(arg):
            return "bad operand " + arg
    elif nm == "load" or nm == "store":
        if not addr_ok(arg):
            return "bad operand " + arg
    else:
        if not valid_label(arg):
            return "bad operand " + arg
        if arg not in labels:
            return "undefined label " + arg
    return ""

def collect(src: list[str], labels: dict[str, int]):
    n = 0
    for text in src:
        toks = tokenize(text)
        if len(toks) == 0:
            continue
        rest = toks
        if toks[0].endswith(":"):
            lab = toks[0][:-1]
            rest = toks[1:]
            if valid_label(lab) and lab not in labels:
                labels[lab] = n
        if len(rest) > 0:
            n += 1

def analyze(src: list[str], labels: dict[str, int], prog: list[Ins], errs: list[str]):
    seen: set[str] = set()
    i = 0
    for text in src:
        i += 1
        toks = tokenize(text)
        if len(toks) == 0:
            continue
        err = ""
        rest = toks
        if toks[0].endswith(":"):
            lab = toks[0][:-1]
            rest = toks[1:]
            if not valid_label(lab):
                err = "bad label"
            elif lab in seen:
                err = "duplicate label " + lab
            else:
                seen.add(lab)
        if len(rest) == 0:
            if err != "":
                errs.append(f"error line {i}: {err}")
            continue
        nm = rest[0]
        args = rest[1:]
        if err == "":
            if nm not in ARITY:
                err = "unknown instruction " + nm
            elif ARITY[nm] != len(args):
                err = "wrong operand count"
            elif len(args) == 1:
                err = check_operand(nm, args[0], labels)
        num = 0
        target = -1
        if err == "":
            if nm == "push" or nm == "load" or nm == "store":
                num = int(args[0])
            elif nm == "jmp" or nm == "jz" or nm == "jnz" or nm == "call":
                target = labels[args[0]]
        else:
            errs.append(f"error line {i}: {err}")
        prog.append(Ins(name=nm, line=i, num=num, target=target))

def fits(r: big) -> bool:
    return r >= -9223372036854775808 and r <= 9223372036854775807

def run(prog: list[Ins], data: list[int]):
    n = len(prog)
    st: list[int] = []
    mem: list[int] = []
    for _ in range(256):
        mem.append(0)
    cs: list[int] = []
    out = ""
    dpos = 0
    pc = 0
    steps = 0
    maxd = 0
    errmsg = ""
    errline = 0
    emsg = ""
    take = 0
    put: list[int] = []
    nxt = 0
    while pc < n:
        ins = prog[pc]
        nm = ins.name
        if steps >= 100000:
            errmsg = "step limit"
            errline = ins.line
            break
        steps += 1
        d = len(st)
        emsg = ""
        take = 0
        put = []
        nxt = pc + 1
        if d < NEED[nm]:
            emsg = "stack underflow"
        elif nm == "push":
            put = [ins.num]
        elif nm == "pop":
            take = 1
        elif nm == "dup":
            take = 1
            put = [st[d-1], st[d-1]]
        elif nm == "swap":
            take = 2
            put = [st[d-1], st[d-2]]
        elif nm == "over":
            take = 2
            put = [st[d-2], st[d-1], st[d-2]]
        elif nm == "rot":
            take = 3
            put = [st[d-2], st[d-1], st[d-3]]
        elif nm == "add" or nm == "sub" or nm == "mul":
            take = 2
            ba = big(st[d-2])
            bb = big(st[d-1])
            if nm == "add":
                rb = ba + bb
            elif nm == "sub":
                rb = ba - bb
            else:
                rb = ba * bb
            if fits(rb):
                put = [int(rb)]
            else:
                emsg = "integer overflow"
        elif nm == "div" or nm == "mod":
            take = 2
            pa = st[d-2]
            pb = st[d-1]
            if pb == 0:
                emsg = "division by zero"
            elif nm == "mod":
                put = [int(trunc_mod(big(pa), big(pb)))]
            else:
                qd = trunc_div(big(pa), big(pb))
                if fits(qd):
                    put = [int(qd)]
                else:
                    emsg = "integer overflow"
        elif nm == "neg":
            take = 1
            rn = -big(st[d-1])
            if fits(rn):
                put = [int(rn)]
            else:
                emsg = "integer overflow"
        elif nm == "eq":
            take = 2
            put = [1 if st[d-2] == st[d-1] else 0]
        elif nm == "lt":
            take = 2
            put = [1 if st[d-2] < st[d-1] else 0]
        elif nm == "gt":
            take = 2
            put = [1 if st[d-2] > st[d-1] else 0]
        elif nm == "not":
            take = 1
            put = [1 if st[d-1] == 0 else 0]
        elif nm == "depth":
            put = [d]
        elif nm == "load":
            put = [mem[ins.num]]
        elif nm == "store":
            take = 1
            mem[ins.num] = st[d-1]
        elif nm == "loadi":
            take = 1
            k = st[d-1]
            if k < 0 or k > 255:
                emsg = "bad address"
            else:
                put = [mem[k]]
        elif nm == "storei":
            take = 2
            kv = st[d-1]
            vv = st[d-2]
            if kv < 0 or kv > 255:
                emsg = "bad address"
            else:
                mem[kv] = vv
        elif nm == "jmp":
            nxt = ins.target
        elif nm == "jz":
            take = 1
            if st[d-1] == 0:
                nxt = ins.target
        elif nm == "jnz":
            take = 1
            if st[d-1] != 0:
                nxt = ins.target
        elif nm == "call":
            if len(cs) >= 100:
                emsg = "call stack overflow"
            else:
                cs.append(pc + 1)
                nxt = ins.target
        elif nm == "ret":
            if len(cs) == 0:
                emsg = "return without call"
            else:
                nxt = cs.pop()
        elif nm == "print":
            take = 1
            out += str(st[d-1]) + "\n"
        elif nm == "emit":
            take = 1
            cc = st[d-1]
            if cc == 10 or (cc >= 32 and cc <= 126):
                out += chr(cc)
            else:
                emsg = "bad character"
        elif nm == "read":
            if dpos >= len(data):
                emsg = "end of input"
            elif d + 1 > 1000:
                emsg = "stack overflow"
            else:
                put = [data[dpos]]
                dpos += 1
        elif nm == "halt":
            nxt = n
        if emsg == "" and d - take + len(put) > 1000:
            emsg = "stack overflow"
        if emsg != "":
            errmsg = emsg
            errline = ins.line
            break
        i = 0
        while i < take:
            st.pop()
            i += 1
        for v in put:
            st.append(v)
        pc = nxt
        if len(st) > maxd:
            maxd = len(st)
    if out != "" and not out.endswith("\n"):
        out += "\n"
    print(out, end="")
    if errmsg == "":
        print("halted")
    else:
        print(f"error line {errline}: {errmsg}")
    print(f"steps {steps} max {maxd}")
    parts: list[str] = []
    for v in st:
        parts.append(str(v))
    if len(parts) == 0:
        print("stack: empty")
    else:
        print("stack: " + " ".join(parts))
    mparts: list[str] = []
    for k in range(256):
        if mem[k] != 0:
            mparts.append(f"{k}={mem[k]}")
    if len(mparts) == 0:
        print("memory: empty")
    else:
        print("memory: " + " ".join(mparts))

def main():
    text = read_all().replace("\r", "")
    lines = text.split("\n")
    src: list[str] = []
    dlines: list[str] = []
    found = False
    for ln in lines:
        if found:
            dlines.append(ln)
        elif ln == "---":
            found = True
        else:
            src.append(ln)
    data: list[int] = []
    for ln in dlines:
        for t in ln.replace("\t", " ").split(" "):
            if t != "":
                data.append(int(t))
    labels: dict[str, int] = {}
    collect(src, labels)
    prog: list[Ins] = []
    errs: list[str] = []
    analyze(src, labels, prog, errs)
    if len(errs) > 0:
        for e in errs:
            print(e)
        print(f"failed: {len(errs)}")
        return
    run(prog, data)
```