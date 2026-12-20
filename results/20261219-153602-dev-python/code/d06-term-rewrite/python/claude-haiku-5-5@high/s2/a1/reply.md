```python
import sys

class Var:
    __slots__ = ('name', 'seq')
    def __init__(self, name, seq):
        self.name = name
        self.seq = seq

class CmdError(Exception):
    pass

rules = {}
next_id = [1]

VARCH = 'abcdefghijklmnopqrstuvwxyz0123456789'

def tokenize(line):
    toks = []
    i = 0
    n = len(line)
    while i < n:
        c = line[i]
        if c in ' \t\r\n':
            i += 1
        elif c in '()':
            toks.append(c)
            i += 1
        else:
            j = i
            while j < n and line[j] not in ' \t\r\n()':
                j += 1
            toks.append(line[i:j])
            i = j
    return toks

def valid_var(tok):
    if tok.startswith('?*'):
        body = tok[2:]
    else:
        body = tok[1:]
    return len(body) > 0 and all(c in VARCH for c in body)

def check_bad_vars(args):
    for tok in args:
        if tok.startswith('?') and not valid_var(tok):
            raise CmdError('bad variable ' + tok)

def make_atom(tok):
    if tok.startswith('?'):
        return Var(tok, tok.startswith('?*'))
    return tok

def parse_term(toks, pos):
    if pos >= len(toks):
        raise CmdError('unexpected end')
    tok = toks[pos]
    if tok == ')':
        raise CmdError('unexpected )')
    if tok == '(':
        pos += 1
        elems = []
        while True:
            if pos >= len(toks):
                raise CmdError('unexpected end')
            if toks[pos] == ')':
                pos += 1
                break
            e, pos = parse_term(toks, pos)
            elems.append(e)
        return tuple(elems), pos
    return make_atom(tok), pos + 1

def show(t):
    if isinstance(t, str):
        return t
    if isinstance(t, Var):
        return t.name
    return '(' + ' '.join(show(e) for e in t) + ')'

def size(t):
    if isinstance(t, str) or isinstance(t, Var):
        return 1
    s = 1
    for e in t:
        s += size(e)
    return s

def all_vars(t):
    if isinstance(t, Var):
        yield t
    elif isinstance(t, tuple):
        for e in t:
            yield from all_vars(e)

def find_misplaced(p):
    if isinstance(p, Var):
        return p if p.seq else None
    last = len(p) - 1
    for i, e in enumerate(p):
        if isinstance(e, Var):
            if e.seq and i != last:
                return e
        elif isinstance(e, tuple):
            r = find_misplaced(e)
            if r is not None:
                return r
    return None

def match(p, t, b):
    if isinstance(p, Var):
        if p.name in b:
            return b[p.name] == t
        b[p.name] = t
        return True
    if isinstance(p, str):
        return isinstance(t, str) and p == t
    if not isinstance(t, tuple):
        return False
    if len(p) > 0 and isinstance(p[-1], Var) and p[-1].seq:
        k = len(p) - 1
        if len(t) < k:
            return False
        for i in range(k):
            if not match(p[i], t[i], b):
                return False
        seq = t[k:]
        nm = p[-1].name
        if nm in b:
            return b[nm] == seq
        b[nm] = seq
        return True
    if len(p) != len(t):
        return False
    for a, c in zip(p, t):
        if not match(a, c, b):
            return False
    return True

def subst(r, b):
    if isinstance(r, str):
        return r
    if isinstance(r, Var):
        return b[r.name]
    out = []
    for e in r:
        if isinstance(e, Var) and e.seq:
            out.extend(b[e.name])
        else:
            out.append(subst(e, b))
    return tuple(out)

def is_int(s):
    if not isinstance(s, str):
        return False
    if s == '0':
        return True
    body = s[1:] if s.startswith('-') else s
    if not body or body[0] not in '123456789':
        return False
    if not all(c in '0123456789' for c in body):
        return False
    v = int(s)
    return -2**63 <= v <= 2**63 - 1

LO = -2**63
HI = 2**63 - 1

def try_here(t):
    if (isinstance(t, tuple) and len(t) == 3 and isinstance(t[0], str)
            and t[0] in ('+', '-', '*', '<') and is_int(t[1]) and is_int(t[2])):
        a = int(t[1])
        bb = int(t[2])
        if t[0] == '<':
            return ('builtin', 'true' if a < bb else 'false')
        if t[0] == '+':
            r = a + bb
        elif t[0] == '-':
            r = a - bb
        else:
            r = a * bb
        if LO <= r <= HI:
            return ('builtin', str(r))
    for num, (L, R) in rules.items():
        b = {}
        if match(L, t, b):
            return ('#%d' % num, subst(R, b))
    return None

def visit(t):
    r = try_here(t)
    if r is not None:
        return r
    if isinstance(t, tuple):
        for i, e in enumerate(t):
            r = visit(e)
            if r is not None:
                return (r[0], t[:i] + (r[1],) + t[i + 1:])
    return None

def step(t):
    return visit(t)

def cmd_rule(args):
    check_bad_vars(args)
    L, pos = parse_term(args, 0)
    if pos >= len(args) or args[pos] != '=>':
        raise CmdError('expected =>')
    R, pos = parse_term(args, pos + 1)
    if pos != len(args):
        raise CmdError('trailing input')
    if isinstance(L, Var):
        raise CmdError('bad left side')
    m = find_misplaced(L)
    if m is not None:
        raise CmdError('misplaced sequence variable ' + m.name)
    if isinstance(R, Var) and R.seq:
        raise CmdError('misplaced sequence variable ' + R.name)
    lnames = set(v.name for v in all_vars(L))
    for v in all_vars(R):
        if v.name not in lnames:
            raise CmdError('unbound variable ' + v.name)
    num = next_id[0]
    next_id[0] += 1
    rules[num] = (L, R)
    return ['rule %d' % num]

def cmd_drop(args):
    n = int(args[0])
    if n in rules:
        del rules[n]
        return ['dropped %d' % n]
    return ['error: no rule %d' % n]

def cmd_rules(args):
    if not rules:
        return ['no rules']
    return ['%d: %s => %s' % (n, show(L), show(R)) for n, (L, R) in rules.items()]

def cmd_match(args):
    check_bad_vars(args)
    P, pos = parse_term(args, 0)
    T, pos = parse_term(args, pos)
    if pos != len(args):
        raise CmdError('trailing input')
    m = find_misplaced(P)
    if m is not None:
        raise CmdError('misplaced sequence variable ' + m.name)
    for v in all_vars(T):
        raise CmdError('variable in term ' + v.name)
    b = {}
    if not match(P, T, b):
        return ['no match']
    parts = ['match']
    for name in sorted(b.keys()):
        val = b[name]
        if name.startswith('?*'):
            parts.append(' %s=[%s]' % (name, ' '.join(show(e) for e in val)))
        else:
            parts.append(' %s=%s' % (name, show(val)))
    return [''.join(parts)]

def cmd_eval(args, trace):
    check_bad_vars(args)
    T, pos = parse_term(args, 0)
    if pos != len(args):
        raise CmdError('trailing input')
    for v in all_vars(T):
        raise CmdError('variable in term ' + v.name)
    lines = []
    t = T
    n = 0
    while True:
        r = step(t)
        if r is None:
            lines.append('%d: %s' % (n, show(t)))
            break
        if n >= 300:
            lines.append('no normal form after 300 steps')
            break
        label, nt = r
        n += 1
        if size(nt) > 1000:
            lines.append('too large after %d steps' % n)
            break
        if trace:
            lines.append('%s %s' % (label, show(nt)))
        t = nt
    return lines

def main():
    sys.setrecursionlimit(20000)
    text = sys.stdin.read()
    out = []
    for line in text.split('\n'):
        toks = tokenize(line)
        if not toks:
            continue
        cmd = toks[0]
        args = toks[1:]
        try:
            if cmd == 'rule':
                out.extend(cmd_rule(args))
            elif cmd == 'drop':
                out.extend(cmd_drop(args))
            elif cmd == 'rules':
                out.extend(cmd_rules(args))
            elif cmd == 'match':
                out.extend(cmd_match(args))
            elif cmd == 'eval':
                out.extend(cmd_eval(args, False))
            elif cmd == 'trace':
                out.extend(cmd_eval(args, True))
        except CmdError as e:
            out.append('error: ' + str(e))
    if out:
        sys.stdout.write('\n'.join(out) + '\n')

main()
sys.exit(0)
```