```python
import sys
import string

LET = set(string.ascii_letters)
DIG = set(string.digits)
LIM_LO = -(1 << 63)
LIM_HI = (1 << 63) - 1

ARITY = {
    'push': 1, 'pop': 0, 'dup': 0, 'swap': 0, 'over': 0, 'rot': 0,
    'add': 0, 'sub': 0, 'mul': 0, 'div': 0, 'mod': 0, 'neg': 0,
    'eq': 0, 'lt': 0, 'gt': 0, 'not': 0, 'depth': 0,
    'load': 1, 'store': 1, 'loadi': 0, 'storei': 0,
    'jmp': 1, 'jz': 1, 'jnz': 1, 'call': 1, 'ret': 0,
    'print': 0, 'emit': 0, 'read': 0, 'halt': 0,
}


class Fail(Exception):
    pass


def valid_label(s):
    if not s:
        return False
    if not (s[0] in LET or s[0] == '_'):
        return False
    for c in s:
        if not (c in LET or c in DIG or c == '_'):
            return False
    return True


def is_digits(s):
    return bool(s) and all(c in DIG for c in s)


def tokenize(line):
    line = line.replace('\r', '')
    i = line.find(';')
    if i >= 0:
        line = line[:i]
    line = line.replace('\t', ' ')
    return [t for t in line.split(' ') if t]


def parse_push(s):
    neg = s.startswith('-')
    body = s[1:] if neg else s
    if not is_digits(body):
        return None
    b = body.lstrip('0')
    if len(b) > 19:
        return None
    v = int(b) if b else 0
    if neg:
        v = -v
    if LIM_LO <= v <= LIM_HI:
        return v
    return None


def parse_addr(s):
    if not is_digits(s):
        return None
    b = s.lstrip('0')
    if len(b) > 3:
        return None
    v = int(b) if b else 0
    return v if v <= 255 else None


def tdiv(a, b):
    q = abs(a) // abs(b)
    if (a < 0) != (b < 0):
        q = -q
    return q


def main():
    text_in = sys.stdin.read()
    lines = text_in.split('\n')
    cut = None
    for i, l in enumerate(lines):
        if l.replace('\r', '') == '---':
            cut = i
            break
    if cut is None:
        prog = lines
        rest = []
    else:
        prog = lines[:cut]
        rest = lines[cut + 1:]
    data = [int(t) for t in ' '.join(rest).split()]

    parsed = []
    all_labels = set()
    for i, raw in enumerate(prog):
        toks = tokenize(raw)
        label = None
        if toks and toks[0].endswith(':'):
            label = toks[0][:-1]
            toks = toks[1:]
        parsed.append((i + 1, label, toks))
        if label is not None and valid_label(label):
            all_labels.add(label)

    seen = set()
    label_line = {}
    instrs = []
    err_map = {}
    cand = {}
    for lineno, label, toks in parsed:
        err = None
        arg = None
        if label is not None:
            if not valid_label(label):
                err = 'bad label'
            elif label in seen:
                err = 'duplicate label ' + label
            else:
                seen.add(label)
                label_line[label] = lineno
        if err is None and toks:
            name = toks[0]
            ops = toks[1:]
            if name not in ARITY:
                err = 'unknown instruction ' + name
            elif len(ops) != ARITY[name]:
                err = 'wrong operand count'
            else:
                if name == 'push':
                    v = parse_push(ops[0])
                    if v is None:
                        err = 'bad operand ' + ops[0]
                    else:
                        arg = v
                elif name in ('load', 'store'):
                    v = parse_addr(ops[0])
                    if v is None:
                        err = 'bad operand ' + ops[0]
                    else:
                        arg = v
                elif name in ('jmp', 'jz', 'jnz', 'call'):
                    if not valid_label(ops[0]):
                        err = 'bad operand ' + ops[0]
                    else:
                        arg = ops[0]
                        cand[lineno] = ops[0]
            if err is None:
                instrs.append((lineno, name, arg))
        if err is not None:
            err_map[lineno] = err

    for lineno, lab in cand.items():
        if lab not in all_labels:
            err_map[lineno] = 'undefined label ' + lab

    if err_map:
        out_lines = []
        for ln in sorted(err_map):
            out_lines.append('error line %d: %s' % (ln, err_map[ln]))
        out_lines.append('failed: %d' % len(err_map))
        sys.stdout.write('\n'.join(out_lines) + '\n')
        return

    n = len(instrs)
    labmap = {}
    for name, ln in label_line.items():
        idx = n
        for j, (l2, _, _) in enumerate(instrs):
            if l2 >= ln:
                idx = j
                break
        labmap[name] = idx

    stack = []
    calls = []
    mem = [0] * 256
    out = []
    dptr = 0
    steps = 0
    maxd = 0
    pc = 0
    err = None
    halted = False
    LIMIT = 100000

    def need(k):
        if len(stack) < k:
            raise Fail('stack underflow')

    def pushv(v):
        if len(stack) >= 1000:
            raise Fail('stack overflow')
        stack.append(v)

    def wrap(r):
        if r < LIM_LO or r > LIM_HI:
            raise Fail('integer overflow')
        return r

    def addr_ok(k):
        return 0 <= k <= 255

    while True:
        if pc >= n:
            halted = True
            break
        lineno, name, arg = instrs[pc]
        if steps >= LIMIT:
            err = (lineno, 'step limit')
            break
        steps += 1
        npc = pc + 1
        stop = False
        try:
            if name == 'push':
                pushv(arg)
            elif name == 'pop':
                need(1)
                stack.pop()
            elif name == 'dup':
                need(1)
                pushv(stack[-1])
            elif name == 'swap':
                need(2)
                stack[-1], stack[-2] = stack[-2], stack[-1]
            elif name == 'over':
                need(2)
                pushv(stack[-2])
            elif name == 'rot':
                need(3)
                a, b, c = stack[-3], stack[-2], stack[-1]
                stack[-3:] = [b, c, a]
            elif name in ('add', 'sub', 'mul'):
                need(2)
                a = stack[-2]
                b = stack[-1]
                if name == 'add':
                    r = a + b
                elif name == 'sub':
                    r = a - b
                else:
                    r = a * b
                r = wrap(r)
                del stack[-2:]
                stack.append(r)
            elif name in ('div', 'mod'):
                need(2)
                a = stack[-2]
                b = stack[-1]
                if b == 0:
                    raise Fail('division by zero')
                q = tdiv(a, b)
                if name == 'div':
                    r = wrap(q)
                else:
                    r = a - b * q
                del stack[-2:]
                stack.append(r)
            elif name == 'neg':
                need(1)
                stack[-1] = wrap(-stack[-1])
            elif name in ('eq', 'lt', 'gt'):
                need(2)
                a = stack[-2]
                b = stack[-1]
                if name == 'eq':
                    r = 1 if a == b else 0
                elif name == 'lt':
                    r = 1 if a < b else 0
                else:
                    r = 1 if a > b else 0
                del stack[-2:]
                stack.append(r)
            elif name == 'not':
                need(1)
                stack[-1] = 1 if stack[-1] == 0 else 0
            elif name == 'depth':
                pushv(len(stack))
            elif name == 'load':
                pushv(mem[arg])
            elif name == 'store':
                need(1)
                mem[arg] = stack.pop()
            elif name == 'loadi':
                need(1)
                k = stack[-1]
                if not addr_ok(k):
                    raise Fail('bad address')
                stack[-1] = mem[k]
            elif name == 'storei':
                need(2)
                k = stack[-1]
                if not addr_ok(k):
                    raise Fail('bad address')
                mem[k] = stack[-2]
                del stack[-2:]
            elif name == 'jmp':
                npc = labmap[arg]
            elif name == 'jz':
                need(1)
                a = stack.pop()
                if a == 0:
                    npc = labmap[arg]
            elif name == 'jnz':
                need(1)
                a = stack.pop()
                if a != 0:
                    npc = labmap[arg]
            elif name == 'call':
                if len(calls) >= 100:
                    raise Fail('call stack overflow')
                calls.append(pc + 1)
                npc = labmap[arg]
            elif name == 'ret':
                if not calls:
                    raise Fail('return without call')
                npc = calls.pop()
            elif name == 'print':
                need(1)
                out.append(str(stack.pop()) + '\n')
            elif name == 'emit':
                need(1)
                c = stack[-1]
                if not (c == 10 or 32 <= c <= 126):
                    raise Fail('bad character')
                out.append(chr(c))
                stack.pop()
            elif name == 'read':
                if dptr >= len(data):
                    raise Fail('end of input')
                pushv(data[dptr])
                dptr += 1
            elif name == 'halt':
                stop = True
        except Fail as e:
            err = (lineno, str(e))
            break
        if len(stack) > maxd:
            maxd = len(stack)
        if stop:
            halted = True
            break
        pc = npc

    text = ''.join(out)
    if text and not text.endswith('\n'):
        text += '\n'
    res = []
    if err is None:
        res.append('halted')
    else:
        res.append('error line %d: %s' % (err[0], err[1]))
    res.append('steps %d max %d' % (steps, maxd))
    if stack:
        res.append('stack: ' + ' '.join(str(v) for v in stack))
    else:
        res.append('stack: empty')
    mem_parts = ['%d=%d' % (k, mem[k]) for k in range(256) if mem[k] != 0]
    if mem_parts:
        res.append('memory: ' + ' '.join(mem_parts))
    else:
        res.append('memory: empty')
    sys.stdout.write(text + '\n'.join(res) + '\n')


if __name__ == '__main__':
    main()
```