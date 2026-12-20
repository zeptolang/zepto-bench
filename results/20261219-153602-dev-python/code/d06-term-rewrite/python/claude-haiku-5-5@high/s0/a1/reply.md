```python
import sys
import re
import threading

INT_RE = re.compile(r'0|-?[1-9][0-9]*')
VAR_RE = re.compile(r'\?[a-z0-9]+')
SEQ_RE = re.compile(r'\?\*[a-z0-9]+')
LO = -(1 << 63)
HI = (1 << 63) - 1


class PErr(Exception):
    pass


def is_int(s):
    if not isinstance(s, str):
        return False
    if INT_RE.fullmatch(s) is None:
        return False
    v = int(s)
    return LO <= v <= HI


def is_var(s):
    return isinstance(s, str) and s.startswith('?')


def is_seq(s):
    return isinstance(s, str) and s.startswith('?*')


def is_valid_var(s):
    return VAR_RE.fullmatch(s) is not None or SEQ_RE.fullmatch(s) is not None


def tokenize(line):
    toks = []
    cur = []
    for ch in line:
        if ch in ' \t\r\n':
            if cur:
                toks.append(''.join(cur))
                cur = []
        elif ch in '()':
            if cur:
                toks.append(''.join(cur))
                cur = []
            toks.append(ch)
        else:
            cur.append(ch)
    if cur:
        toks.append(''.join(cur))
    return toks


def parse(toks, i):
    if i >= len(toks):
        raise PErr("unexpected end")
    t = toks[i]
    if t == ')':
        raise PErr("unexpected )")
    if t == '(':
        i += 1
        elems = []
        while True:
            if i >= len(toks):
                raise PErr("unexpected end")
            if toks[i] == ')':
                return tuple(elems), i + 1
            e, i = parse(toks, i)
            elems.append(e)
    return t, i + 1


def show(t):
    if isinstance(t, str):
        return t
    return '(' + ' '.join(show(e) for e in t) + ')'


def size(t):
    if isinstance(t, str):
        return 1
    return 1 + sum(size(e) for e in t)


def vars_in(t, out):
    if isinstance(t, str):
        if is_var(t):
            out.append(t)
    else:
        for e in t:
            vars_in(e, out)
    return out


def find_bad_seq(p):
    if isinstance(p, str):
        return p if is_seq(p) else None
    n = len(p)
    for i, e in enumerate(p):
        if i == n - 1 and isinstance(e, str) and is_seq(e):
            continue
        r = find_bad_seq(e)
        if r is not None:
            return r
    return None


def match(p, t, s, q):
    if isinstance(p, str):
        if is_var(p):
            if is_seq(p):
                return False
            if p in s:
                return s[p] == t
            s[p] = t
            return True
        return isinstance(t, str) and p == t
    n = len(p)
    if n > 0 and isinstance(p[-1], str) and is_seq(p[-1]):
        k = n - 1
        if not isinstance(t, tuple) or len(t) < k:
            return False
        for i in range(k):
            if not match(p[i], t[i], s, q):
                return False
        rest = t[k:]
        name = p[-1]
        if name in q:
            return q[name] == rest
        q[name] = rest
        return True
    if not isinstance(t, tuple) or len(t) != n:
        return False
    for i in range(n):
        if not match(p[i], t[i], s, q):
            return False
    return True


def inst(r, s, q):
    if isinstance(r, str):
        if is_var(r):
            return s[r]
        return r
    out = []
    for e in r:
        if isinstance(e, str) and is_seq(e):
            out.extend(q[e])
        else:
            out.append(inst(e, s, q))
    return tuple(out)


def builtin(t):
    if len(t) != 3 or not isinstance(t[0], str):
        return None
    op = t[0]
    if op not in ('+', '-', '*', '<'):
        return None
    a, b = t[1], t[2]
    if not (is_int(a) and is_int(b)):
        return None
    x = int(a)
    y = int(b)
    if op == '<':
        return 'true' if x < y else 'false'
    if op == '+':
        v = x + y
    elif op == '-':
        v = x - y
    else:
        v = x * y
    if LO <= v <= HI:
        return str(v)
    return None


def apply_at(t, rules):
    if isinstance(t, tuple):
        b = builtin(t)
        if b is not None:
            return (b, 'builtin')
    for num in sorted(rules):
        L, R = rules[num]
        s = {}
        q = {}
        if match(L, t, s, q):
            return (inst(R, s, q), '#%d' % num)
    return None


def step(t, rules):
    r = apply_at(t, rules)
    if r is not None:
        return r
    if isinstance(t, tuple):
        for i, e in enumerate(t):
            r = step(e, rules)
            if r is not None:
                return (t[:i] + (r[0],) + t[i + 1:], r[1])
    return None


def run_eval(T, rules, trace, out):
    cur = T
    n = 0
    while True:
        r = step(cur, rules)
        if r is None:
            out.append("%d: %s" % (n, show(cur)))
            return
        if n == 300:
            out.append("no normal form after 300 steps")
            return
        new, label = r
        n += 1
        if size(new) > 1000:
            out.append("too large after %d steps" % n)
            return
        if trace:
            out.append("%s %s" % (label, show(new)))
        cur = new


def process(toks, rules, state, out):
    name = toks[0]
    args = toks[1:]
    for a in args:
        if a.startswith('?') and not is_valid_var(a):
            out.append("error: bad variable " + a)
            return

    if name == 'rule':
        try:
            L, i = parse(args, 0)
            if i >= len(args) or args[i] != '=>':
                raise PErr("expected =>")
            R, i = parse(args, i + 1)
            if i != len(args):
                raise PErr("trailing input")
        except PErr as e:
            out.append("error: " + str(e))
            return
        if is_var(L):
            out.append("error: bad left side")
            return
        bad = find_bad_seq(L)
        if bad is None and isinstance(R, str) and is_seq(R):
            bad = R
        if bad is not None:
            out.append("error: misplaced sequence variable " + bad)
            return
        lset = set(vars_in(L, []))
        for v in vars_in(R, []):
            if v not in lset:
                out.append("error: unbound variable " + v)
                return
        state[0] += 1
        rules[state[0]] = (L, R)
        out.append("rule %d" % state[0])

    elif name == 'drop':
        try:
            n = int(args[0])
        except (ValueError, IndexError):
            out.append("error: no rule %s" % (args[0] if args else ''))
            return
        if n in rules:
            del rules[n]
            out.append("dropped %d" % n)
        else:
            out.append("error: no rule %d" % n)

    elif name == 'rules':
        if not rules:
            out.append("no rules")
        else:
            for k in sorted(rules):
                L, R = rules[k]
                out.append("%d: %s => %s" % (k, show(L), show(R)))

    elif name == 'match':
        try:
            P, i = parse(args, 0)
            T, i2 = parse(args, i)
            if i2 != len(args):
                raise PErr("trailing input")
        except PErr as e:
            out.append("error: " + str(e))
            return
        bad = find_bad_seq(P)
        if bad is not None:
            out.append("error: misplaced sequence variable " + bad)
            return
        tv = vars_in(T, [])
        if tv:
            out.append("error: variable in term " + tv[0])
            return
        s = {}
        q = {}
        if match(P, T, s, q):
            parts = ["match"]
            for key in sorted(set(s.keys()) | set(q.keys())):
                if key in q:
                    parts.append("%s=[%s]" % (key, ' '.join(show(x) for x in q[key])))
                else:
                    parts.append("%s=%s" % (key, show(s[key])))
            out.append(' '.join(parts))
        else:
            out.append("no match")

    elif name in ('eval', 'trace'):
        try:
            T, i = parse(args, 0)
            if i != len(args):
                raise PErr("trailing input")
        except PErr as e:
            out.append("error: " + str(e))
            return
        tv = vars_in(T, [])
        if tv:
            out.append("error: variable in term " + tv[0])
            return
        run_eval(T, rules, name == 'trace', out)


def run():
    data = sys.stdin.read()
    out = []
    rules = {}
    state = [0]
    for line in data.split('\n'):
        toks = tokenize(line)
        if not toks:
            continue
        process(toks, rules, state, out)
    if out:
        sys.stdout.write('\n'.join(out) + '\n')


def main():
    sys.setrecursionlimit(300000)
    try:
        threading.stack_size(256 * 1024 * 1024)
    except (ValueError, RuntimeError):
        pass
    th = threading.Thread(target=run)
    th.start()
    th.join()


if __name__ == '__main__':
    main()
```