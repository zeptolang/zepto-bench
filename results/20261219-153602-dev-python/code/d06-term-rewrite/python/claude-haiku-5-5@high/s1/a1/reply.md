```python
import sys
import re

ALNUM = set('abcdefghijklmnopqrstuvwxyz0123456789')
INT_RE = re.compile(r'0|-?[1-9][0-9]*')
LO = -(1 << 63)
HI = (1 << 63) - 1


class Err(Exception):
    pass


def valid_var(a):
    if a.startswith('?*'):
        rest = a[2:]
    else:
        rest = a[1:]
    return len(rest) > 0 and all(c in ALNUM for c in rest)


def is_seq(t):
    return isinstance(t, str) and t.startswith('?*')


def tokenize(line):
    return line.replace('(', ' ( ').replace(')', ' ) ').split()


def parse_term(toks, pos):
    n = len(toks)
    if pos >= n:
        raise Err('unexpected end')
    tok = toks[pos]
    if tok == ')':
        raise Err('unexpected )')
    if tok == '(':
        pos += 1
        elems = []
        while True:
            if pos >= n:
                raise Err('unexpected end')
            if toks[pos] == ')':
                return tuple(elems), pos + 1
            e, pos = parse_term(toks, pos)
            elems.append(e)
    return tok, pos + 1


def show(t):
    if isinstance(t, str):
        return t
    return '(' + ' '.join([show(e) for e in t]) + ')'


def size(t):
    if isinstance(t, str):
        return 1
    s = 1
    for e in t:
        s += size(e)
    return s


def match(p, t, b):
    if isinstance(p, str):
        if p.startswith('?'):
            if p.startswith('?*'):
                return False
            if p in b:
                return b[p] == t
            b[p] = t
            return True
        return isinstance(t, str) and t == p
    if not isinstance(t, tuple):
        return False
    if len(p) > 0 and is_seq(p[-1]):
        k = len(p) - 1
        if len(t) < k:
            return False
        for i in range(k):
            if not match(p[i], t[i], b):
                return False
        seq = tuple(t[k:])
        name = p[-1]
        if name in b:
            return b[name] == seq
        b[name] = seq
        return True
    if len(p) != len(t):
        return False
    for i in range(len(p)):
        if not match(p[i], t[i], b):
            return False
    return True


def build(r, b):
    if isinstance(r, str):
        if r.startswith('?'):
            return b[r]
        return r
    out = []
    for e in r:
        if is_seq(e):
            out.extend(b[e])
        else:
            out.append(build(e, b))
    return tuple(out)


def is_int(s):
    if not isinstance(s, str) or not INT_RE.fullmatch(s):
        return False
    v = int(s)
    return LO <= v <= HI


def builtin(t):
    if len(t) != 3 or not isinstance(t[0], str):
        return None
    op = t[0]
    if op not in ('+', '-', '*', '<'):
        return None
    if not (is_int(t[1]) and is_int(t[2])):
        return None
    a = int(t[1])
    b = int(t[2])
    if op == '<':
        return 'true' if a < b else 'false'
    if op == '+':
        r = a + b
    elif op == '-':
        r = a - b
    else:
        r = a * b
    if LO <= r <= HI:
        return str(r)
    return None


def try_apply(t, rl):
    if isinstance(t, tuple):
        r = builtin(t)
        if r is not None:
            return (r, 'builtin')
    for num, (L, R) in rl:
        b = {}
        if match(L, t, b):
            return (build(R, b), num)
    return None


def step(t, rl):
    r = try_apply(t, rl)
    if r is not None:
        return r
    if isinstance(t, tuple):
        for i, e in enumerate(t):
            r = step(e, rl)
            if r is not None:
                return (t[:i] + (r[0],) + t[i + 1:], r[1])
    return None


def run(term, rl, tracing, out):
    cur = term
    n = 0
    while True:
        r = step(cur, rl)
        if r is None:
            out.append(f"{n}: {show(cur)}")
            return
        if n == 300:
            out.append("no normal form after 300 steps")
            return
        cur, label = r
        n += 1
        if size(cur) > 1000:
            out.append(f"too large after {n} steps")
            return
        if tracing:
            w = 'builtin' if label == 'builtin' else f"#{label}"
            out.append(f"{w} {show(cur)}")


def first_var(t):
    if isinstance(t, str):
        return t if t.startswith('?') else None
    for e in t:
        x = first_var(e)
        if x is not None:
            return x
    return None


def all_vars(t, acc):
    if isinstance(t, str):
        if t.startswith('?'):
            acc.append(t)
    else:
        for e in t:
            all_vars(e, acc)
    return acc


def misplaced_pat(p):
    if isinstance(p, str):
        return p if is_seq(p) else None
    n = len(p)
    for i, e in enumerate(p):
        if isinstance(e, str):
            if is_seq(e) and i != n - 1:
                return e
        else:
            x = misplaced_pat(e)
            if x is not None:
                return x
    return None


def misplaced_R(r):
    if isinstance(r, str):
        return r if is_seq(r) else None
    for e in r:
        if not isinstance(e, str):
            x = misplaced_R(e)
            if x is not None:
                return x
    return None


def check_vars(args):
    for a in args:
        if a.startswith('?') and not valid_var(a):
            raise Err(f'bad variable {a}')


def main():
    sys.setrecursionlimit(20000)
    data = sys.stdin.read().splitlines()
    rules = {}
    counter = 1
    out = []
    for line in data:
        toks = tokenize(line)
        if not toks:
            continue
        cmd = toks[0]
        args = toks[1:]
        try:
            if cmd == 'rule':
                check_vars(args)
                L, pos = parse_term(args, 0)
                if pos >= len(args) or args[pos] != '=>':
                    raise Err('expected =>')
                R, pos = parse_term(args, pos + 1)
                if pos < len(args):
                    raise Err('trailing input')
                if isinstance(L, str) and L.startswith('?'):
                    raise Err('bad left side')
                x = misplaced_pat(L)
                if x is not None:
                    raise Err(f'misplaced sequence variable {x}')
                y = misplaced_R(R)
                if y is not None:
                    raise Err(f'misplaced sequence variable {y}')
                lv = set(all_vars(L, []))
                for v in all_vars(R, []):
                    if v not in lv:
                        raise Err(f'unbound variable {v}')
                rules[counter] = (L, R)
                out.append(f"rule {counter}")
                counter += 1
            elif cmd == 'drop':
                num = int(args[0])
                if num in rules:
                    del rules[num]
                    out.append(f"dropped {num}")
                else:
                    out.append(f"error: no rule {num}")
            elif cmd == 'rules':
                if not rules:
                    out.append("no rules")
                else:
                    for num in sorted(rules):
                        L, R = rules[num]
                        out.append(f"{num}: {show(L)} => {show(R)}")
            elif cmd == 'match':
                check_vars(args)
                P, pos = parse_term(args, 0)
                T, pos = parse_term(args, pos)
                if pos < len(args):
                    raise Err('trailing input')
                x = misplaced_pat(P)
                if x is not None:
                    raise Err(f'misplaced sequence variable {x}')
                v = first_var(T)
                if v is not None:
                    raise Err(f'variable in term {v}')
                b = {}
                if not match(P, T, b):
                    out.append("no match")
                else:
                    names = sorted(set(all_vars(P, [])))
                    parts = ["match"]
                    for name in names:
                        val = b[name]
                        if is_seq(name):
                            parts.append(f" {name}=[" + ' '.join(show(e) for e in val) + "]")
                        else:
                            parts.append(f" {name}={show(val)}")
                    out.append(''.join(parts))
            elif cmd == 'eval' or cmd == 'trace':
                check_vars(args)
                T, pos = parse_term(args, 0)
                if pos < len(args):
                    raise Err('trailing input')
                v = first_var(T)
                if v is not None:
                    raise Err(f'variable in term {v}')
                rl = sorted(rules.items())
                run(T, rl, cmd == 'trace', out)
            else:
                pass
        except Err as e:
            out.append('error: ' + str(e))
    if out:
        sys.stdout.write('\n'.join(out) + '\n')


if __name__ == '__main__':
    main()
    sys.exit(0)
```