# Second solution, written from the statement only.
import sys

LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz_"
DIGITS = "0123456789"
LO, HI = -(1 << 63), (1 << 63) - 1


def valid_label(s):
    return s != "" and s[0] in LETTERS and all(c in LETTERS + DIGITS for c in s)


def digits(s):
    return s != "" and all(c in DIGITS for c in s)


class Stop(Exception):
    pass


def check(x):
    if x < LO or x > HI:
        raise Stop("integer overflow")
    return x


def quotient(a, b):
    if b == 0:
        raise Stop("division by zero")
    q, r = divmod(a, b)
    if r != 0 and q < 0:
        q += 1
    return q


class VM:
    def __init__(self, data):
        self.stack, self.calls, self.mem, self.data = [], [], {}, data[::-1]
        self.out = ""
        self.pc = 0

    def cell(self, k):
        if k < 0 or k > 255:
            raise Stop("bad address")
        return k

    # every method receives the taken values and the operand and returns the put values
    def i_push(self, n): return [n]
    def i_pop(self, n, a): return []
    def i_dup(self, n, a): return [a, a]
    def i_swap(self, n, a, b): return [b, a]
    def i_over(self, n, a, b): return [a, b, a]
    def i_rot(self, n, a, b, c): return [b, c, a]
    def i_add(self, n, a, b): return [check(a + b)]
    def i_sub(self, n, a, b): return [check(a - b)]
    def i_mul(self, n, a, b): return [check(a * b)]
    def i_div(self, n, a, b): return [check(quotient(a, b))]
    def i_mod(self, n, a, b): return [a - b * quotient(a, b)]
    def i_neg(self, n, a): return [check(-a)]
    def i_eq(self, n, a, b): return [1 if a == b else 0]
    def i_lt(self, n, a, b): return [1 if a < b else 0]
    def i_gt(self, n, a, b): return [1 if a > b else 0]
    def i_not(self, n, a): return [1 if a == 0 else 0]
    def i_depth(self, n): return [len(self.stack)]
    def i_load(self, n): return [self.mem.get(n, 0)]
    def i_loadi(self, n, k): return [self.mem.get(self.cell(k), 0)]

    def i_store(self, n, v):
        self.mem[n] = v
        return []

    def i_storei(self, n, v, k):
        self.mem[self.cell(k)] = v
        return []

    def i_jmp(self, n):
        self.pc = n
        return []

    def i_jz(self, n, a):
        if a == 0:
            self.pc = n
        return []

    def i_jnz(self, n, a):
        if a != 0:
            self.pc = n
        return []

    def i_call(self, n):
        if len(self.calls) >= 100:
            raise Stop("call stack overflow")
        self.calls.append(self.pc)
        self.pc = n
        return []

    def i_ret(self, n):
        if not self.calls:
            raise Stop("return without call")
        self.pc = self.calls.pop()
        return []

    def i_print(self, n, a):
        self.out += str(a) + "\n"
        return []

    def i_emit(self, n, a):
        if a != 10 and (a < 32 or a > 126):
            raise Stop("bad character")
        self.out += chr(a)
        return []

    def i_read(self, n):
        if not self.data:
            raise Stop("end of input")
        if len(self.stack) >= 1000:
            return [0]  # reported as a stack overflow by the caller
        return [self.data.pop()]

    def i_halt(self, n):
        self.pc = 10**9
        return []


OPERAND = "push load store jmp jz jnz call".split()


def constant(args, named):
    """handles a const line, returns its error"""
    if len(args) != 2:
        return "wrong operand count"
    name, value = args
    if not valid_label(name):
        return "bad operand " + name
    if not digits(value[1:] if value.startswith("-") else value) or not LO <= int(value) <= HI:
        return "bad operand " + value
    if name in named:
        return "duplicate constant " + name
    named[name] = int(value)


def main():
    text = sys.stdin.read().split("\n")
    program = text[: text.index("---")]
    data = [int(x) for x in " ".join(text[text.index("---") + 1 :]).split()]
    ops = {name[2:]: getattr(VM, name).__code__.co_argcount - 2 for name in dir(VM) if name.startswith("i_")}
    defined = {}
    named = {}  # constants
    instr = []  # line, tokens
    errors = []
    parsed = []
    count = 0
    for no, line in enumerate(program, 1):
        cut = line.find(";")
        if cut >= 0:
            line = line[:cut]
        toks = line.replace("\t", " ").split()
        msg = None
        if toks and toks[0][-1] == ":":
            lab = toks[0][:-1]
            toks = toks[1:]
            if not valid_label(lab):
                msg = "bad label"
            elif lab in defined:
                msg = "duplicate label " + lab
            else:
                defined[lab] = count
        if toks and toks[0] == "const":
            msg = msg or constant(toks[1:], named)
            toks = []
        if toks:
            count += 1
        parsed.append((no, toks, msg))
    for no, toks, msg in parsed:
        val = None
        if msg is None and toks:
            op = toks[0]
            if op not in ops:
                msg = "unknown instruction " + op
            elif len(toks) - 1 != (op in OPERAND):
                msg = "wrong operand count"
            elif op in OPERAND:
                x = toks[1]
                bad = "bad operand " + x
                if op in ("push", "load", "store") and valid_label(x):
                    val = named.get(x)
                    if val is None:
                        msg = "undefined constant " + x
                    elif op != "push" and val not in range(256):
                        msg = bad
                elif op == "push":
                    if not digits(x[1:] if x[0] == "-" else x) or not LO <= int(x) <= HI:
                        msg = bad
                    else:
                        val = int(x)
                elif op in ("load", "store"):
                    if not digits(x) or int(x) > 255:
                        msg = bad
                    else:
                        val = int(x)
                elif not valid_label(x):
                    msg = bad
                elif x not in defined:
                    msg = "undefined label " + x
                else:
                    val = defined[x]
        if msg:
            errors.append(f"error line {no}: {msg}")
        if toks:
            instr.append((no, toks[0], val))
    if errors:
        print("\n".join(errors))
        print("failed:", len(errors))
        return
    vm = VM(data)
    steps = most = 0
    end = "halted"
    while vm.pc < len(instr):
        no, op, val = instr[vm.pc]
        if steps >= 100000:
            end = f"error line {no}: step limit"
            break
        steps += 1
        n = ops[op]
        try:
            if len(vm.stack) < n:
                raise Stop("stack underflow")
            vm.pc += 1
            taken = vm.stack[len(vm.stack) - n :] if n else []
            put = getattr(vm, "i_" + op)(val, *taken)
            if len(vm.stack) - n + len(put) > 1000:
                raise Stop("stack overflow")
        except Stop as e:
            end = f"error line {no}: {e}"
            break
        if n:
            del vm.stack[-n:]
        vm.stack += put
        most = max(most, len(vm.stack))
    if vm.out:
        sys.stdout.write(vm.out + ("" if vm.out[-1] == "\n" else "\n"))
    print(end)
    print("steps", steps, "max", most)
    print("stack:", " ".join(map(str, vm.stack)) if vm.stack else "empty")
    cells = [f"{k}={vm.mem[k]}" for k in sorted(vm.mem) if vm.mem[k] != 0]
    print("memory:", " ".join(cells) if cells else "empty")


main()
