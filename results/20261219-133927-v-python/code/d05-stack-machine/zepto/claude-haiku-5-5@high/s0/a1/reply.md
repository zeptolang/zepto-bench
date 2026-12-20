```zepto
def tokenize(s: str) -> list[str]:
    toks: list[str] = []
    cur = ""
    for c in s:
        if c == ";":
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


def valid_label(s: str) -> bool:
    if len(s) == 0:
        return False
    for i in range(len(s)):
        o = ord(s[i])
        letter = (o >= 65 and o <= 90) or (o >= 97 and o <= 122) or o == 95
        digit = o >= 48 and o <= 57
        if i == 0:
            if not letter:
                return False
        elif not (letter or digit):
            return False
    return True


def num_of(s: str) -> int | None:
    n = len(s)
    i = 0
    neg = False
    if n > 0 and s[0] == "-":
        neg = True
        i = 1
    if i >= n:
        return None
    v = 0
    while i < n:
        d = ord(s[i]) - 48
        if d < 0 or d > 9:
            return None
        if v < -922337203685477580:
            return None
        if v == -922337203685477580 and d > 8:
            return None
        v = v * 10 - d
        i += 1
    if neg:
        return v
    if v == -9223372036854775807 - 1:
        return None
    return -v


def cell_of(s: str) -> int | None:
    if len(s) == 0:
        return None
    v = 0
    for i in range(len(s)):
        d = ord(s[i]) - 48
        if d < 0 or d > 9:
            return None
        v = v * 10 + d
        if v > 255:
            return None
    return v


def code_of(name: str) -> int:
    names: dict[str, int] = {"push": 0, "pop": 1, "dup": 2, "swap": 3, "over": 4, "rot": 5, "add": 6, "sub": 7, "mul": 8, "div": 9, "mod": 10, "neg": 11, "eq": 12, "lt": 13, "gt": 14, "not": 15, "depth": 16, "load": 17, "store": 18, "loadi": 19, "storei": 20, "jmp": 21, "jz": 22, "jnz": 23, "call": 24, "ret": 25, "print": 26, "emit": 27, "read": 28, "halt": 29}
    if name in names:
        return names[name]
    return -1


def takes_arg(code: int) -> bool:
    return code == 0 or code == 17 or code == 18 or code == 21 or code == 22 or code == 23 or code == 24


def need_of(code: int) -> int:
    if code == 5:
        return 3
    if code == 3 or code == 4 or (code >= 6 and code <= 10) or (code >= 12 and code <= 14) or code == 20:
        return 2
    if code == 1 or code == 2 or code == 11 or code == 15 or code == 18 or code == 19 or code == 22 or code == 23 or code == 26 or code == 27:
        return 1
    return 0


def add_chk(a: int, b: int) -> int | None:
    hi = 9223372036854775807
    lo = -9223372036854775807 - 1
    if b >= 0:
        if a > hi - b:
            return None
        return a + b
    k = -1 - b
    if a <= lo + k:
        return None
    return a + b


def sub_chk(a: int, b: int) -> int | None:
    hi = 9223372036854775807
    lo = -9223372036854775807 - 1
    if b < 0:
        if a > hi + b:
            return None
        return a - b
    if a < lo + b:
        return None
    return a - b


def mul_chk(a: int, b: int) -> int | None:
    hi = 9223372036854775807
    lo = -9223372036854775807 - 1
    if a == 0 or b == 0:
        return 0
    if b == -1:
        if a == lo:
            return None
        return -a
    if a == -1:
        if b == lo:
            return None
        return -b
    if b == lo:
        if a == 1:
            return lo
        return None
    bot = 0
    top = 0
    if b > 0:
        bot = (lo + b - 1) // b
        top = hi // b
    else:
        bot = -(hi // (-b))
        top = lo // b
    if a < bot or a > top:
        return None
    return a * b


def tdiv_raw(a: int, b: int) -> int:
    q = a // b
    if a % b != 0 and ((a < 0) != (b < 0)):
        q = q + 1
    return q


def div_chk(a: int, b: int) -> int | None:
    lo = -9223372036854775807 - 1
    if b == -1:
        if a == lo:
            return None
        return -a
    return tdiv_raw(a, b)


def mod_chk(a: int, b: int) -> int:
    if b == -1:
        return 0
    return a - b * tdiv_raw(a, b)


def arith(code: int, a: int, b: int) -> int | None:
    if code == 6:
        return add_chk(a, b)
    if code == 7:
        return sub_chk(a, b)
    if code == 8:
        return mul_chk(a, b)
    if code == 9:
        return div_chk(a, b)
    return mod_chk(a, b)


def main():
    lines = read_lines()
    prog: list[str] = []
    data: list[str] = []
    seen = False
    for line in lines:
        if seen:
            data.append(line)
        elif line == "---" or line == "---\r":
            seen = True
        else:
            prog.append(line)

    nl = len(prog)
    rec_msg: list[str] = []
    rec_name: list[str] = []
    rec_arg: list[str] = []
    rec_ref: list[str] = []
    rec_val: list[int] = []
    defined: dict[str, int] = {}
    count = 0
    for i in range(nl):
        toks = tokenize(prog[i])
        msg = ""
        name = ""
        arg = ""
        ref = ""
        val = 0
        k = 0
        if len(toks) > 0:
            t0 = toks[0]
            if t0[len(t0) - 1] == ":":
                lab = t0[0:len(t0) - 1]
                k = 1
                if not valid_label(lab):
                    msg = "bad label"
                elif lab in defined:
                    msg = "duplicate label " + lab
                else:
                    defined[lab] = count
        if msg == "" and len(toks) > k:
            name = toks[k]
            nargs = len(toks) - k - 1
            code = code_of(name)
            expected = 0
            if takes_arg(code):
                expected = 1
            if code < 0:
                msg = "unknown instruction " + name
            elif nargs != expected:
                msg = "wrong operand count"
            elif nargs == 1:
                arg = toks[k + 1]
                if code == 0:
                    pv = num_of(arg)
                    if pv is not None:
                        val = pv
                    else:
                        msg = "bad operand " + arg
                elif code == 17 or code == 18:
                    cv = cell_of(arg)
                    if cv is not None:
                        val = cv
                    else:
                        msg = "bad operand " + arg
                else:
                    if valid_label(arg):
                        ref = arg
                    else:
                        msg = "bad operand " + arg
        rec_msg.append(msg)
        rec_name.append(name)
        rec_arg.append(arg)
        rec_ref.append(ref)
        rec_val.append(val)
        if name != "":
            count += 1

    for i in range(nl):
        if rec_msg[i] == "" and rec_ref[i] != "":
            if not (rec_ref[i] in defined):
                rec_msg[i] = "undefined label " + rec_ref[i]

    nerr = 0
    for i in range(nl):
        if rec_msg[i] != "":
            nerr += 1
            print("error line " + str(i + 1) + ": " + rec_msg[i])
    if nerr > 0:
        print("failed: " + str(nerr))
        return

    ex_code: list[int] = []
    ex_val: list[int] = []
    ex_line: list[int] = []
    for i in range(nl):
        if rec_name[i] != "":
            code = code_of(rec_name[i])
            ex_code.append(code)
            ex_line.append(i + 1)
            if code == 21 or code == 22 or code == 23 or code == 24:
                ex_val.append(defined[rec_arg[i]])
            else:
                ex_val.append(rec_val[i])

    inp: list[int] = []
    for line in data:
        for tok in tokenize(line):
            iv = num_of(tok)
            if iv is not None:
                inp.append(iv)
    ninp = len(inp)
    pos_in = 0

    mem: list[int] = []
    for i in range(256):
        mem.append(0)
    stack: list[int] = []
    cs: list[int] = []
    n = len(ex_code)
    pc = 0
    steps = 0
    maxd = 0
    err = ""
    err_ln = 0
    last = -1
    while pc < n:
        if steps >= 100000:
            err = "step limit"
            err_ln = ex_line[pc]
            break
        steps += 1
        code = ex_code[pc]
        sl = len(stack)
        err = ""
        nxt = pc + 1
        if sl < need_of(code):
            err = "stack underflow"
        elif code == 0:
            if sl >= 1000:
                err = "stack overflow"
            else:
                stack.append(ex_val[pc])
        elif code == 1:
            stack.pop()
        elif code == 2:
            if sl >= 1000:
                err = "stack overflow"
            else:
                stack.append(stack[sl - 1])
        elif code == 3:
            t = stack[sl - 2]
            stack[sl - 2] = stack[sl - 1]
            stack[sl - 1] = t
        elif code == 4:
            if sl >= 1000:
                err = "stack overflow"
            else:
                stack.append(stack[sl - 2])
        elif code == 5:
            x = stack[sl - 3]
            stack[sl - 3] = stack[sl - 2]
            stack[sl - 2] = stack[sl - 1]
            stack[sl - 1] = x
        elif code >= 6 and code <= 10:
            a = stack[sl - 2]
            b = stack[sl - 1]
            if (code == 9 or code == 10) and b == 0:
                err = "division by zero"
            else:
                r = arith(code, a, b)
                if r is not None:
                    stack.pop()
                    stack[sl - 2] = r
                else:
                    err = "integer overflow"
        elif code == 11:
            a = stack[sl - 1]
            if a == -9223372036854775807 - 1:
                err = "integer overflow"
            else:
                stack[sl - 1] = -a
        elif code >= 12 and code <= 14:
            a = stack[sl - 2]
            b = stack[sl - 1]
            res = 0
            if code == 12 and a == b:
                res = 1
            if code == 13 and a < b:
                res = 1
            if code == 14 and a > b:
                res = 1
            stack.pop()
            stack[sl - 2] = res
        elif code == 15:
            res = 0
            if stack[sl - 1] == 0:
                res = 1
            stack[sl - 1] = res
        elif code == 16:
            if sl >= 1000:
                err = "stack overflow"
            else:
                stack.append(sl)
        elif code == 17:
            if sl >= 1000:
                err = "stack overflow"
            else:
                stack.append(mem[ex_val[pc]])
        elif code == 18:
            mem[ex_val[pc]] = stack.pop()
        elif code == 19:
            k = stack[sl - 1]
            if k < 0 or k > 255:
                err = "bad address"
            else:
                stack[sl - 1] = mem[k]
        elif code == 20:
            k = stack[sl - 1]
            if k < 0 or k > 255:
                err = "bad address"
            else:
                mv = stack[sl - 2]
                stack.pop()
                stack.pop()
                mem[k] = mv
        elif code == 21:
            nxt = ex_val[pc]
        elif code == 22:
            t = stack.pop()
            if t == 0:
                nxt = ex_val[pc]
        elif code == 23:
            t = stack.pop()
            if t != 0:
                nxt = ex_val[pc]
        elif code == 24:
            if len(cs) >= 100:
                err = "call stack overflow"
            else:
                cs.append(pc + 1)
                nxt = ex_val[pc]
        elif code == 25:
            if len(cs) == 0:
                err = "return without call"
            else:
                nxt = cs.pop()
        elif code == 26:
            print(stack.pop())
            last = 10
        elif code == 27:
            a = stack[sl - 1]
            if a == 10 or (a >= 32 and a <= 126):
                stack.pop()
                print(chr(a), end="")
                last = a
            else:
                err = "bad character"
        elif code == 28:
            if pos_in >= ninp:
                err = "end of input"
            elif sl >= 1000:
                err = "stack overflow"
            else:
                stack.append(inp[pos_in])
                pos_in += 1
        else:
            nxt = n
        if err != "":
            err_ln = ex_line[pc]
            break
        pc = nxt
        if len(stack) > maxd:
            maxd = len(stack)

    if last != -1 and last != 10:
        print("")
    if err == "":
        print("halted")
    else:
        print("error line " + str(err_ln) + ": " + err)
    print("steps " + str(steps) + " max " + str(maxd))
    sline = "stack:"
    if len(stack) == 0:
        sline = "stack: empty"
    for sv in stack:
        sline = sline + " " + str(sv)
    print(sline)
    mline = ""
    for k in range(256):
        if mem[k] != 0:
            mline = mline + " " + str(k) + "=" + str(mem[k])
    if mline == "":
        mline = "memory: empty"
    else:
        mline = "memory:" + mline
    print(mline)
```