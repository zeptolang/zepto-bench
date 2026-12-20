```python
import sys
import re

ARITY = {
    'push': (1, 0, 1), 'pop': (0, 1, 0), 'dup': (0, 1, 2), 'swap': (0, 2, 2),
    'over': (0, 2, 3), 'rot': (0, 3, 3),
    'add': (0, 2, 1), 'sub': (0, 2, 1), 'mul': (0, 2, 1), 'div': (0, 2, 1),
    'mod': (0, 2, 1), 'neg': (0, 1, 1),
    'eq': (0, 2, 1), 'lt': (0, 2, 1), 'gt': (0, 2, 1), 'not': (0, 1, 1),
    'depth': (0, 0, 1), 'load': (1, 0, 1), 'store': (1, 1, 0),
    'loadi': (0, 1, 1), 'storei': (0, 2, 0),
    'jmp': (1, 0, 0), 'jz': (1, 1, 0), 'jnz': (1, 1, 0), 'call': (1, 0, 0),
    'ret': (0, 0, 0), 'print': (0, 1, 0), 'emit': (0, 1, 0),
    'read': (0, 0, 1), 'halt': (0, 0, 0),
}
JUMPS = {'jmp', 'jz', 'jnz', 'call'}
BIN = {'add', 'sub', 'mul', 'div', 'mod', 'eq', 'lt', 'gt'}
LO = -(1 << 63)
HI = (1 << 63) - 1
LABEL_RE = re.compile(r'[A-Za-z_][A-Za-z_0-9]*')
NUM_RE = re.compile(r'-?[0-9]+')
UNS_RE = re.compile(r'[0-9]+')


def is_label(s):
    return LABEL_RE.fullmatch(s) is not None


def tdiv(a, b):
    q = abs(a) // abs(b)
    if (a < 0) != (b < 0):
        q = -q
    return q


class Machine:
    def __init__(self, data):
        self.stack = []
        self.calls = []
        self.mem = [0] * 256
        self.out = []
        self.data = data
        self.inp = 0


def execute(m, op, arg, pc):
    st = m.stack
    n = len(st)
    pops, pushes = ARITY[op][1], ARITY[op][2]
    if n < pops:
        return 'stack underflow', None
    res = None
    if op in BIN:
        a = st[-2]
        b = st[-1]
        if op in ('div', 'mod') and b == 0:
            return 'division by zero', None
        if op == 'add':
            res = a + b
        elif op == 'sub':
            res = a - b
        elif op == 'mul':
            res = a * b
        elif op == 'div':
            res = tdiv(a, b)
        elif op == 'mod':
            res = a - b * tdiv(a, b)
        elif op == 'eq':
            res = int(a == b)
        elif op == 'lt':
            res = int(a < b)
        else:
            res = int(a > b)
        if op in ('add', 'sub', 'mul', 'div') and not (LO <= res <= HI):
            return 'integer overflow', None
    elif op == 'neg':
        res = -st[-1]
        if res > HI:
            return 'integer overflow', None
    elif op == 'not':
        res = int(st[-1] == 0)
    elif op in ('loadi', 'storei'):
        kk = st[-1]
        if not (0 <= kk <= 255):
            return 'bad address', None
    elif op == 'emit':
        a = st[-1]
        if not (a == 10 or 32 <= a <= 126):
            return 'bad character', None
    elif op == 'call':
        if len(m.calls) >= 100:
            return 'call stack overflow', None
    elif op == 'ret':
        if not m.calls:
            return 'return without call', None
    elif op == 'read':
        if m.inp >= len(m.data):
            return 'end of input', None
    if n - pops + pushes > 1000:
        return 'stack overflow', None

    # effects
    if op == 'push':
        st.append(arg)
    elif op == 'pop':
        st.pop()
    elif op == 'dup':
        st.append(st[-1])
    elif op == 'swap':
        st[-1], st[-2] = st[-2], st[-1]
    elif op == 'over':
        st.append(st[-2])
    elif op == 'rot':
        a, b, c = st[-3], st[-2], st[-1]
        st[-3:] = [b, c, a]
    elif op in BIN:
        del st[-2:]
        st.append(res)
    elif op in ('neg', 'not'):
        st[-1] = res
    elif op == 'depth':
        st.append(n)
    elif op == 'load':
        st.append(m.mem[arg])
    elif op == 'store':
        m.mem[arg] = st.pop()
    elif op == 'loadi':
        kk = st.pop()
        st.append(m.mem[kk])
    elif op == 'storei':
        kk = st.pop()
        v = st.pop()
        m.mem[kk] = v
    elif op == 'jmp':
        return None, arg
    elif op == 'jz':
        a = st.pop()
        return None, (arg if a == 0 else None)
    elif op == 'jnz':
        a = st.pop()
        return None, (arg if a != 0 else None)
    elif op == 'call':
        m.calls.append(pc + 1)
        return None, arg
    elif op == 'ret':
        return None, m.calls.pop()
    elif op == 'print':
        a = st.pop()
        m.out.append(str(a) + '\n')
    elif op == 'emit':
        a = st.pop()
        m.out.append(chr(a))
    elif op == 'read':
        st.append(m.data[m.inp])
        m.inp += 1
    return None, None


def run(instrs, data):
    n = len(instrs)
    m = Machine(data)
    pc = 0
    steps = 0
    maxd = 0
    status = 'halted'
    while True:
        if pc >= n:
            status = 'halted'
            break
        line, op, arg = instrs[pc]
        if steps >= 100000:
            status = f'error line {line}: step limit'
            break
        steps += 1
        if op == 'halt':
            status = 'halted'
            break
        err, jump = execute(m, op, arg, pc)
        if err is not None:
            status = f'error line {line}: {err}'
            break
        pc = pc + 1 if jump is None else jump
        if len(m.stack) > maxd:
            maxd = len(m.stack)
    text = ''.join(m.out)
    if text and not text.endswith('\n'):
        text += '\n'
    lines_out = [text.rstrip('\n') + '\n' if text else '']
    result = ''
    if text:
        result += text
    result += status + '\n'
    result += f'steps {steps} max {maxd}\n'
    if m.stack:
        result += 'stack: ' + ' '.join(str(v) for v in m.stack) + '\n'
    else:
        result += 'stack: empty\n'
    cells = [f'{k}={m.mem[k]}' for k in range(256) if m.mem[k] != 0]
    if cells:
        result += 'memory: ' + ' '.join(cells) + '\n'
    else:
        result += 'memory: empty\n'
    return result


def main():
    raw = sys.stdin.read()
    lines = raw.split('\n')
    lines = [l[:-1] if l.endswith('\r') else l for l in lines]
    sep = None
    for i, l in enumerate(lines):
        if l == '---':
            sep = i
            break
    if sep is None:
        prog_lines = lines
        data_toks = []
    else:
        prog_lines = lines[:sep]
        data_toks = ' '.join(lines[sep + 1:]).split()
    data = [int(t) for t in data_toks]

    defined = set()
    pending = []
    labels_addr = {}
    instrs = []
    line_err = {}
    line_undef = {}

    for lineno, raw_line in enumerate(prog_lines, 1):
        code = raw_line.split(';', 1)[0]
        toks = [t for t in re.split(r'[ \t]+', code) if t]
        err = None
        if toks and toks[0].endswith(':'):
            lname = toks[0][:-1]
            toks = toks[1:]
            if not is_label(lname):
                err = 'bad label'
            elif lname in defined:
                err = f'duplicate label {lname}'
            else:
                defined.add(lname)
                pending.append(lname)
        if not toks:
            if err is not None:
                line_err[lineno] = err
            continue
        name = toks[0]
        ops = toks[1:]
        idx = len(instrs)
        for l in pending:
            labels_addr[l] = idx
        pending = []
        arg = None
        undef = None
        if err is None:
            if name not in ARITY:
                err = f'unknown instruction {name}'
            else:
                nops = ARITY[name][0]
                if len(ops) != nops:
                    err = 'wrong operand count'
                elif nops == 1:
                    o = ops[0]
                    if name == 'push':
                        if NUM_RE.fullmatch(o) and LO <= int(o) <= HI:
                            arg = int(o)
                        else:
                            err = f'bad operand {o}'
                    elif name in ('load', 'store'):
                        if UNS_RE.fullmatch(o) and int(o) <= 255:
                            arg = int(o)
                        else:
                            err = f'bad operand {o}'
                    else:
                        if is_label(o):
                            arg = o
                            undef = o
                        else:
                            err = f'bad operand {o}'
        if err is not None:
            line_err[lineno] = err
        else:
            if undef is not None:
                line_undef[lineno] = undef
        instrs.append((lineno, name, arg))

    for l in pending:
        labels_addr[l] = len(instrs)

    bad = []
    for lineno in range(1, len(prog_lines) + 1):
        e = line_err.get(lineno)
        if e is None and lineno in line_undef:
            u = line_undef[lineno]
            if u not in defined:
                e = f'undefined label {u}'
        if e is not None:
            bad.append((lineno, e))

    if bad:
        out = []
        for lineno, e in bad:
            out.append(f'error line {lineno}: {e}')
        out.append(f'failed: {len(bad)}')
        sys.stdout.write('\n'.join(out) + '\n')
        return

    final_instrs = []
    for lineno, name, arg in instrs:
        if name in JUMPS:
            arg = labels_addr[arg]
        final_instrs.append((lineno, name, arg))

    sys.stdout.write(run(final_instrs, data))


if __name__ == '__main__':
    main()
    sys.exit(0)
```