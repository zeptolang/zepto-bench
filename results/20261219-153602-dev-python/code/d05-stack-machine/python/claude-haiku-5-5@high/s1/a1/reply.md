```python
import sys
import re

LO = -(2 ** 63)
HI = 2 ** 63 - 1

INSTR_ARITY = {
    'push': 1, 'pop': 0, 'dup': 0, 'swap': 0, 'over': 0, 'rot': 0,
    'add': 0, 'sub': 0, 'mul': 0, 'div': 0, 'mod': 0, 'neg': 0,
    'eq': 0, 'lt': 0, 'gt': 0, 'not': 0, 'depth': 0,
    'load': 1, 'store': 1, 'loadi': 0, 'storei': 0,
    'jmp': 1, 'jz': 1, 'jnz': 1, 'call': 1, 'ret': 0,
    'print': 0, 'emit': 0, 'read': 0, 'halt': 0,
}

LABEL_RE = re.compile(r'[A-Za-z_][A-Za-z0-9_]*')
SIGNED_RE = re.compile(r'-?[0-9]+')
DIGITS_RE = re.compile(r'[0-9]+')


class RunErr(Exception):
    pass


class Halt(Exception):
    pass


def push_range_ok(o):
    if not SIGNED_RE.fullmatch(o):
        return False
    neg = o.startswith('-')
    d = o[1:] if neg else o
    d = d.lstrip('0')
    if len(d) > 19:
        return False
    v = int(d) if d else 0
    if neg:
        v = -v
    return LO <= v <= HI


def addr_ok(o):
    if not DIGITS_RE.fullmatch(o):
        return False
    d = o.lstrip('0')
    if len(d) > 3:
        return False
    return (int(d) if d else 0) <= 255


def operand_error(name, ops):
    o = ops[0] if ops else ''
    if name == 'push':
        if not push_range_ok(o):
            return 'bad operand ' + o
    elif name in ('load', 'store'):
        if not addr_ok(o):
            return 'bad operand ' + o
    elif name in ('jmp', 'jz', 'jnz', 'call'):
        if not LABEL_RE.fullmatch(o):
            return 'bad operand ' + o
    return None


def main():
    data = sys.stdin.read()
    lines = data.split('\n')
    idx = None
    for i, l in enumerate(lines):
        if l.rstrip('\r') == '---':
            idx = i
            break
    if idx is None:
        prog_lines = lines
        input_lines = []
    else:
        prog_lines = lines[:idx]
        input_lines = lines[idx + 1:]
    inputs = [int(t) for t in ' '.join(input_lines).split()]

    errors = {}
    instrs = []  # (lineno, name, ops)
    labels = {}  # name -> instruction index
    pending = []  # (lineno, label) for undefined check

    for ln, raw in enumerate(prog_lines, 1):
        s = raw.rstrip('\r')
        p = s.find(';')
        if p >= 0:
            s = s[:p]
        toks = [t for t in re.split(r'[ \t]', s) if t]
        if not toks:
            continue
        label = None
        if toks[0].endswith(':'):
            label = toks[0][:-1]
            toks = toks[1:]
        err = None
        target = len(instrs)
        if label is not None:
            if not LABEL_RE.fullmatch(label):
                err = 'bad label'
            elif label in labels:
                err = 'duplicate label ' + label
            else:
                labels[label] = target
        if not toks:
            if err:
                errors[ln] = err
            continue
        name = toks[0]
        ops = toks[1:]
        instrs.append((ln, name, ops))
        if err is None:
            if name not in INSTR_ARITY:
                err = 'unknown instruction ' + name
            elif len(ops) != INSTR_ARITY[name]:
                err = 'wrong operand count'
            else:
                err = operand_error(name, ops)
                if err is None and name in ('jmp', 'jz', 'jnz', 'call'):
                    pending.append((ln, ops[0]))
        if err:
            errors[ln] = err

    for ln, lab in pending:
        if ln not in errors and lab not in labels:
            errors[ln] = 'undefined label ' + lab

    if errors:
        out_lines = []
        for ln in sorted(errors):
            out_lines.append('error line %d: %s' % (ln, errors[ln]))
        out_lines.append('failed: %d' % len(errors))
        sys.stdout.write('\n'.join(out_lines) + '\n')
        return

    # Run the program
    stack = []
    calls = []
    mem = [0] * 256
    out = []
    steps = 0
    maxd = 0
    ip = 0
    pc = 0
    n = len(instrs)
    err_status = None
    halted = False

    def need(k):
        if len(stack) < k:
            raise RunErr('stack underflow')

    def check_ov(k):
        if len(stack) + k > 1000:
            raise RunErr('stack overflow')

    while pc < n:
        ln, name, ops = instrs[pc]
        if steps >= 100000:
            err_status = 'error line %d: step limit' % ln
            break
        steps += 1
        nxt = pc + 1
        try:
            if name == 'push':
                check_ov(1)
                o = ops[0]
                stack.append(int(o))
            elif name == 'pop':
                need(1)
                stack.pop()
            elif name == 'dup':
                need(1)
                check_ov(1)
                stack.append(stack[-1])
            elif name == 'swap':
                need(2)
                stack[-1], stack[-2] = stack[-2], stack[-1]
            elif name == 'over':
                need(2)
                check_ov(1)
                stack.append(stack[-2])
            elif name == 'rot':
                need(3)
                a, b, c = stack[-3], stack[-2], stack[-1]
                stack[-3:] = [b, c, a]
            elif name in ('add', 'sub', 'mul', 'div', 'mod'):
                need(2)
                a = stack[-2]
                b = stack[-1]
                if name in ('div', 'mod') and b == 0:
                    raise RunErr('division by zero')
                if name == 'add':
                    r = a + b
                elif name == 'sub':
                    r = a - b
                elif name == 'mul':
                    r = a * b
                else:
                    q = abs(a) // abs(b)
                    if (a < 0) != (b < 0):
                        q = -q
                    if name == 'div':
                        r = q
                    else:
                        r = a - b * q
                if name != 'mod' and not (LO <= r <= HI):
                    raise RunErr('integer overflow')
                stack[-2:] = [r]
            elif name == 'neg':
                need(1)
                r = -stack[-1]
                if not (LO <= r <= HI):
                    raise RunErr('integer overflow')
                stack[-1] = r
            elif name in ('eq', 'lt', 'gt'):
                need(2)
                a = stack[-2]
                b = stack[-1]
                if name == 'eq':
                    r = int(a == b)
                elif name == 'lt':
                    r = int(a < b)
                else:
                    r = int(a > b)
                stack[-2:] = [r]
            elif name == 'not':
                need(1)
                stack[-1] = int(stack[-1] == 0)
            elif name == 'depth':
                check_ov(1)
                stack.append(len(stack))
            elif name == 'load':
                check_ov(1)
                stack.append(mem[int(ops[0])])
            elif name == 'store':
                need(1)
                mem[int(ops[0])] = stack.pop()
            elif name == 'loadi':
                need(1)
                k = stack[-1]
                if not (0 <= k <= 255):
                    raise RunErr('bad address')
                stack[-1] = mem[k]
            elif name == 'storei':
                need(2)
                k = stack[-1]
                if not (0 <= k <= 255):
                    raise RunErr('bad address')
                v = stack[-2]
                del stack[-2:]
                mem[k] = v
            elif name == 'jmp':
                nxt = labels[ops[0]]
            elif name == 'jz':
                need(1)
                a = stack.pop()
                if a == 0:
                    nxt = labels[ops[0]]
            elif name == 'jnz':
                need(1)
                a = stack.pop()
                if a != 0:
                    nxt = labels[ops[0]]
            elif name == 'call':
                if len(calls) >= 100:
                    raise RunErr('call stack overflow')
                calls.append(pc + 1)
                nxt = labels[ops[0]]
            elif name == 'ret':
                if not calls:
                    raise RunErr('return without call')
                nxt = calls.pop()
            elif name == 'print':
                need(1)
                out.append(str(stack.pop()) + '\n')
            elif name == 'emit':
                need(1)
                a = stack[-1]
                if not (a == 10 or 32 <= a <= 126):
                    raise RunErr('bad character')
                stack.pop()
                out.append(chr(a))
            elif name == 'read':
                if ip >= len(inputs):
                    raise RunErr('end of input')
                check_ov(1)
                stack.append(inputs[ip])
                ip += 1
            elif name == 'halt':
                raise Halt()
        except RunErr as e:
            err_status = 'error line %d: %s' % (ln, str(e))
            break
        except Halt:
            halted = True
            break
        pc = nxt
        if len(stack) > maxd:
            maxd = len(stack)

    if err_status is None:
        status = 'halted'
    else:
        status = err_status

    text = ''.join(out)
    if text and not text.endswith('\n'):
        text += '\n'

    res = [text] if text else []
    res.append(status)
    res.append('steps %d max %d' % (steps, maxd))
    if stack:
        res.append('stack: ' + ' '.join(str(v) for v in stack))
    else:
        res.append('stack: empty')
    mem_items = ['%d=%d' % (k, v) for k, v in enumerate(mem) if v != 0]
    if mem_items:
        res.append('memory: ' + ' '.join(mem_items))
    else:
        res.append('memory: empty')
    sys.stdout.write(text + '\n'.join(res[1:]) + '\n')


if __name__ == '__main__':
    main()
    sys.exit(0)
```