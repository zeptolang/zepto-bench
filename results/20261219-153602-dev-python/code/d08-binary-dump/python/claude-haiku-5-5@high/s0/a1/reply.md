```python
import sys


class Err(Exception):
    def __init__(self, pos, msg):
        Exception.__init__(self)
        self.pos = pos
        self.msg = msg


class Parser:
    def __init__(self, data):
        self.d = data
        self.n = len(data)
        self.pos = 0
        self.strs = []
        self.cnt = 0
        self.maxd = 0
        self.total = 0

    def rb(self):
        if self.pos >= self.n:
            raise Err(self.n, 'truncated')
        b = self.d[self.pos]
        self.pos += 1
        return b

    def rvarint(self):
        start = self.pos
        digs = []
        while True:
            b = self.rb()
            digs.append(b & 0x7f)
            if not (b & 0x80):
                break
        if len(digs) > 1 and b == 0:
            raise Err(start, 'overlong varint')
        val = 0
        for dg in reversed(digs):
            val = (val << 7) | dg
        return val

    def rarg(self, info):
        if info <= 27:
            return info
        if info == 28:
            return self.rb()
        if info == 29:
            a = self.rb()
            b = self.rb()
            return (a << 8) | b
        if info == 30:
            v = 0
            for _ in range(8):
                v = (v << 8) | self.rb()
            return v
        return self.rvarint()

    def value(self, pdepth, key=False):
        tpos = self.pos
        b = self.rb()
        t = b >> 5
        info = b & 31
        if key and t not in (0, 1, 3):
            raise Err(tpos, 'bad key')
        self.cnt += 1
        if t == 7:
            if info == 0:
                return ('c', 'false')
            if info == 1:
                return ('c', 'true')
            if info == 2:
                return ('c', 'null')
            if info == 3:
                r = self.rvarint()
                if r >= len(self.strs):
                    raise Err(tpos, 'bad reference')
                return self.strs[r]
            raise Err(tpos, 'bad simple value')
        depth = 0
        if t in (4, 5):
            depth = pdepth + 1
            if depth > 64:
                raise Err(tpos, 'too deep')
            if depth > self.maxd:
                self.maxd = depth
        a = self.rarg(info)
        if t == 0:
            self.total += a
            return ('i', a)
        if t == 1:
            v = -1 - a
            self.total += v
            return ('i', v)
        if t == 2:
            if a > self.n - self.pos:
                raise Err(self.n, 'truncated')
            s = self.d[self.pos:self.pos + a]
            self.pos += a
            v = ('b', s)
            self.strs.append(v)
            return v
        if t == 3:
            if a > self.n - self.pos:
                raise Err(self.n, 'truncated')
            s = self.d[self.pos:self.pos + a]
            for i, c in enumerate(s):
                if c < 0x20 or c > 0x7e:
                    raise Err(self.pos + i, 'bad text')
            self.pos += a
            v = ('t', s.decode('ascii'))
            self.strs.append(v)
            return v
        if t == 4:
            lst = []
            i = 0
            while i < a:
                lst.append(self.value(depth))
                i += 1
            return ('l', lst)
        if t == 5:
            entries = []
            seen = set()
            i = 0
            while i < a:
                kpos = self.pos
                k = self.value(depth, True)
                if k in seen:
                    raise Err(kpos, 'duplicate key')
                seen.add(k)
                v = self.value(depth)
                entries.append((k, v))
                i += 1
            return ('m', entries)
        # t == 6 decimal
        if a > 1000:
            raise Err(tpos, 'bad scale')
        dpos = self.pos
        db = self.rb()
        dt = db >> 5
        if dt not in (0, 1):
            raise Err(dpos, 'bad digits')
        da = self.rarg(db & 31)
        D = da if dt == 0 else -1 - da
        return ('dec', a, D)

    def parse_top(self):
        v = self.value(0)
        if self.pos < self.n:
            raise Err(self.pos, 'trailing bytes')
        return v


def dec_str(A, D):
    if A == 0:
        return str(D)
    neg = D < 0
    m = -D if neg else D
    s = str(m).rjust(A + 1, '0')
    return ('-' if neg else '') + s[:-A] + '.' + s[-A:]


def scalar(v):
    k = v[0]
    if k == 'i':
        return str(v[1])
    if k == 'b':
        return '<' + v[1].hex() + '>'
    if k == 't':
        return '"' + v[1].replace('\\', '\\\\').replace('"', '\\"') + '"'
    if k == 'c':
        return v[1]
    if k == 'dec':
        return dec_str(v[1], v[2])
    return ''


def render(v, ind):
    k = v[0]
    if k == 'l':
        if not v[1]:
            return '[]'
        sub = ind + '  '
        lines = ['[']
        for e in v[1]:
            lines.append(sub + render(e, sub))
        lines.append(ind + ']')
        return '\n'.join(lines)
    if k == 'm':
        if not v[1]:
            return '{}'
        sub = ind + '  '
        ents = sorted(v[1], key=lambda kv: (0, kv[0][1], '') if kv[0][0] == 'i' else (1, 0, kv[0][1]))
        lines = ['{']
        for key, val in ents:
            lines.append(sub + scalar(key) + ': ' + render(val, sub))
        lines.append(ind + '}')
        return '\n'.join(lines)
    return scalar(v)


def main():
    try:
        sys.set_int_max_str_digits(0)
    except AttributeError:
        pass
    raw = sys.stdin.buffer.read().decode('ascii', 'replace')
    lines = raw.split('\n')
    n = int(lines[0].strip())
    out = []
    for k in range(1, n + 1):
        line = lines[k] if k < len(lines) else ''
        line = line.strip()
        data = bytes.fromhex(line)
        out.append('message %d:' % k)
        p = Parser(data)
        try:
            v = p.parse_top()
            out.append(render(v, ''))
            out.append('ok values=%d depth=%d sum=%d' % (p.cnt, p.maxd, p.total))
        except Err as e:
            out.append('error at byte %d: %s' % (e.pos, e.msg))
    sys.stdout.write('\n'.join(out) + '\n')


main()
```