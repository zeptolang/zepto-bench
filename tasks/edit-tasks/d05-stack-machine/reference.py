import re
import sys

MIN, MAX = -(2**63), 2**63 - 1
LABEL = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
INT = re.compile(r"-?[0-9]+\Z")
NAT = re.compile(r"[0-9]+\Z")
WITH_OPERAND = {"push", "load", "store", "jmp", "jz", "jnz", "call"}
# name -> (values taken, values put)
EFFECT = {
    "push": (0, 1), "pop": (1, 0), "dup": (1, 2), "swap": (2, 2), "over": (2, 3), "rot": (3, 3),
    "add": (2, 1), "sub": (2, 1), "mul": (2, 1), "div": (2, 1), "mod": (2, 1), "neg": (1, 1),
    "eq": (2, 1), "lt": (2, 1), "gt": (2, 1), "not": (1, 1), "depth": (0, 1),
    "load": (0, 1), "store": (1, 0), "loadi": (1, 1), "storei": (2, 0),
    "jmp": (0, 0), "jz": (1, 0), "jnz": (1, 0), "call": (0, 0), "ret": (0, 0),
    "print": (1, 0), "emit": (1, 0), "read": (0, 1), "halt": (0, 0),
}


class Fail(Exception):
    pass


def assemble(lines):
    labels = {}
    consts = {}
    code = []  # (name, operand, line)
    errors = {}
    for n, raw in enumerate(lines, 1):
        toks = raw.split(";", 1)[0].split()
        if toks and toks[0].endswith(":"):
            name = toks.pop(0)[:-1]
            if not LABEL.match(name):
                errors[n] = "bad label"
                continue
            if name in labels:
                errors[n] = f"duplicate label {name}"
                continue
            labels[name] = len(code)
        if not toks:
            continue
        op, args = toks[0], toks[1:]
        if op == "const":
            if len(args) != 2:
                errors[n] = "wrong operand count"
            elif not LABEL.match(args[0]):
                errors[n] = f"bad operand {args[0]}"
            elif not (INT.match(args[1]) and MIN <= int(args[1]) <= MAX):
                errors[n] = f"bad operand {args[1]}"
            elif args[0] in consts:
                errors[n] = f"duplicate constant {args[0]}"
            else:
                consts[args[0]] = int(args[1])
            continue
        if op not in EFFECT:
            errors[n] = f"unknown instruction {op}"
            continue
        if len(args) != (1 if op in WITH_OPERAND else 0):
            errors[n] = "wrong operand count"
            continue
        arg = args[0] if args else None
        if op in ("push", "load", "store") and LABEL.match(arg):
            good, val = True, arg  # a constant, see below
        elif op == "push":
            good = INT.match(arg) and MIN <= int(arg) <= MAX
            val = int(arg) if good else None
        elif op in ("load", "store"):
            good = NAT.match(arg) and int(arg) <= 255
            val = int(arg) if good else None
        elif arg is not None:
            good = LABEL.match(arg)
            val = arg
        else:
            good, val = True, None
        if not good:
            errors[n] = f"bad operand {arg}"
            continue
        code.append((op, val, n))
    for i, (op, val, n) in enumerate(code):
        if op in ("jmp", "jz", "jnz", "call"):
            if val not in labels:
                errors[n] = f"undefined label {val}"
        elif isinstance(val, str):
            if val not in consts:
                errors[n] = f"undefined constant {val}"
            elif op != "push" and not 0 <= consts[val] <= 255:
                errors[n] = f"bad operand {val}"
            else:
                code[i] = (op, consts[val], n)
    return code, labels, errors


def tdiv(a, b):
    q = abs(a) // abs(b)
    return -q if (a < 0) != (b < 0) else q


def execute(code, labels, data):
    out = []
    st = []
    calls = []
    mem = [0] * 256
    inp = iter(data)
    pc = steps = top = 0
    status = "halted"
    while pc < len(code):
        op, arg, line = code[pc]
        if steps == 100000:
            status = f"error line {line}: step limit"
            break
        steps += 1
        need, put = EFFECT[op]
        try:
            if len(st) < need:
                raise Fail("stack underflow")
            args = st[len(st) - need :]
            res = ()
            nxt = pc + 1
            if op == "push":
                res = (arg,)
            elif op == "dup":
                res = args * 2
            elif op == "swap":
                res = args[::-1]
            elif op == "over":
                res = args + args[:1]
            elif op == "rot":
                res = args[1:] + args[:1]
            elif op in ("add", "sub", "mul", "div", "neg"):
                a, b = args[0], args[-1]
                if op == "div" and b == 0:
                    raise Fail("division by zero")
                v = a + b if op == "add" else a - b if op == "sub" else a * b if op == "mul" else -a if op == "neg" else tdiv(a, b)
                if not MIN <= v <= MAX:
                    raise Fail("integer overflow")
                res = (v,)
            elif op == "mod":
                a, b = args
                if b == 0:
                    raise Fail("division by zero")
                res = (a - b * tdiv(a, b),)
            elif op in ("eq", "lt", "gt"):
                a, b = args
                res = (int(a == b if op == "eq" else a < b if op == "lt" else a > b),)
            elif op == "not":
                res = (int(args[0] == 0),)
            elif op == "depth":
                res = (len(st),)
            elif op == "load":
                res = (mem[arg],)
            elif op == "store":
                mem[arg] = args[0]
            elif op in ("loadi", "storei"):
                if not 0 <= args[-1] <= 255:
                    raise Fail("bad address")
                if op == "loadi":
                    res = (mem[args[0]],)
                else:
                    mem[args[1]] = args[0]
            elif op == "jmp":
                nxt = labels[arg]
            elif op in ("jz", "jnz"):
                if (args[0] == 0) == (op == "jz"):
                    nxt = labels[arg]
            elif op == "call":
                if len(calls) == 100:
                    raise Fail("call stack overflow")
                calls.append(pc + 1)
                nxt = labels[arg]
            elif op == "ret":
                if not calls:
                    raise Fail("return without call")
                nxt = calls.pop()
            elif op == "print":
                out.append(f"{args[0]}\n")
            elif op == "emit":
                if args[0] != 10 and not 32 <= args[0] <= 126:
                    raise Fail("bad character")
                out.append(chr(args[0]))
            elif op == "read":
                v = next(inp, None)
                if v is None:
                    raise Fail("end of input")
                res = (v,)
            elif op == "halt":
                nxt = len(code)
            if len(st) - need + put > 1000:
                raise Fail("stack overflow")
        except Fail as e:
            status = f"error line {line}: {e}"
            break
        st[len(st) - need :] = res
        top = max(top, len(st))
        pc = nxt
    text = "".join(out)
    if text and not text.endswith("\n"):
        text += "\n"
    cells = [f"{k}={v}" for k, v in enumerate(mem) if v]
    return (
        f"{text}{status}\nsteps {steps} max {top}\n"
        f"stack: {' '.join(map(str, st)) or 'empty'}\nmemory: {' '.join(cells) or 'empty'}\n"
    )


def solve(data: str) -> str:
    lines = data.split("\n")
    end = lines.index("---")
    code, labels, errors = assemble(lines[:end])
    if errors:
        return "".join(f"error line {n}: {errors[n]}\n" for n in sorted(errors)) + f"failed: {len(errors)}\n"
    return execute(code, labels, [int(x) for x in " ".join(lines[end + 1 :]).split()])


if __name__ == "__main__":
    sys.stdout.write(solve(sys.stdin.read()))
