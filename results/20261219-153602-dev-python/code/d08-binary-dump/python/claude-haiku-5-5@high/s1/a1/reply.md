```python
import sys


class Err(Exception):
    def __init__(self, p, msg):
        Exception.__init__(self, msg)
        self.p = p
        self.msg = msg


class Decoder:
    def __init__(self, data):
        self.d = data
        self.n = len(data)
        self.pos = 0
        self.strings = []
        self.count = 0
        self.sum = 0
        self.maxd = 0

    def varint(self):
        d = self.d
        start = self.pos
        v = 0
        shift = 0
        while True:
            if self.pos >= self.n:
                raise Err(self.n, 'truncated')
            b = d[self.pos]
            self.pos += 1
            v |= (b & 127) << shift
            shift += 7
            if not (b & 128):
                break
        if self.pos - start > 1 and d[self.pos - 1] == 0:
            raise Err(start, 'overlong varint')
        return v

    def arg(self, info):
        if info <= 27:
            return info
        if info == 31:
            return self.varint()
        if info == 28:
            k = 1
        elif info == 29:
            k = 2
        else:
            k = 8
        if self.pos + k > self.n:
            raise Err(self.n, 'truncated')
        v = int.from_bytes(self.d[self.pos:self.pos + k], 'big')
        self.pos += k
        return v

    def value(self, depth):
        d = self.d
        if self.pos >= self.n:
            raise Err(self.n, 'truncated')
        tp = self.pos
        tag = d[tp]
        self.pos += 1
        t = tag >> 5
        info = tag & 31
        self.count += 1
        if t == 0:
            a = self.arg(info)
            self.sum += a
            return ('int', a)
        if t == 1:
            a = self.arg(info)
            v = -1 - a
            self.sum += v
            return ('int', v)
        if t == 2 or t == 3:
            a = self.arg(info)
            if self.pos + a > self.n:
                raise Err(self.n, 'truncated')
            s = d[self.pos:self.pos + a]
            if t == 3:
                for i, b in enumerate(s):
                    if b < 0x20 or b > 0x7e:
                        raise Err(self.pos + i, 'bad text')
                self.pos += a
                item = ('text', s.decode('ascii'))
            else:
                self.pos += a
                item = ('bytes', bytes(s))
            self.strings.append(item)
            return item
        if t == 4 or t == 5:
            nd = depth + 1
            if nd > 64:
                raise Err(tp, 'too deep')
            if nd > self.maxd:
                self.maxd = nd
            a = self.arg(info)
            if t == 4:
                elems = []
                for _ in range(a):
                    elems.append(self.value(nd))
                return ('list', elems)
            ents = []
            seen = set()
            for _ in range(a):
                kp = self.pos
                if self.pos >= self.n:
                    raise Err(self.n, 'truncated')
                kt = d[self.pos] >> 5
                if kt not in (0, 1, 3):
                    raise Err(self.pos, 'bad key')
                k = self.value(nd)
                kk = (k[0], k[1])
                if kk in seen:
                    raise Err(kp, 'duplicate key')
                seen.add(kk)
                v = self.value(nd)
                ents.append((k, v))
            return ('map', ents)
        if t == 6:
            a = self.arg(info)
            if a > 1000:
                raise Err(tp, 'bad scale')
            if self.pos >= self.n:
                raise Err(self.n, 'truncated')
            dp = self.pos
            dt = d[dp] >> 5
            if dt not in (0, 1):
                raise Err(dp, 'bad digits')
            dinfo = d[dp] & 31
            self.pos += 1
            da = self.arg(dinfo)
            D = da if dt == 0 else -1 - da
            return ('dec', D, a)
        # t == 7
        if info == 0:
            return ('bool', False)
        if info == 1:
            return ('bool', True)
        if info == 2:
            return ('null',)
        if info == 3:
            R = self.varint()
            if R >= len(self.strings):
                raise Err(tp, 'bad reference')
            return self.strings[R]
        raise Err(tp, 'bad simple value')


def fmt_dec(D, A):
    if A == 0:
        return str(D)
    sign = '-' if D < 0 else ''
    s = str(abs(D)).rjust(A + 1, '0')
    return sign + s[:-A] + '.' + s[-A:]


def render(v, ind):
    k = v[0]
    if k == 'int':
        return str(v[1])
    if k == 'bytes':
        return '<' + v[1].hex() + '>'
    if k == 'text':
        return '"' + v[1].replace('\\', '\\\\').replace('"', '\\"') + '"'
    if k == 'bool':
        return 'true' if v[1] else 'false'
    if k == 'null':
        return 'null'
    if k == 'dec':
        return fmt_dec(v[1], v[2])
    if k == 'list':
        if not v[1]:
            return '[]'
        pad = ' ' * (ind + 2)
        parts = ['[']
        for e in v[1]:
            parts.append(pad + render(e, ind + 2))
        parts.append(' ' * ind + ']')
        return '\n'.join(parts)
    # map
    if not v[1]:
        return '{}'
    ents = sorted(v[1], key=lambda e: (0, e[0][1]) if e[0][0] == 'int' else (1, e[0][1]))
    pad = ' ' * (ind + 2)
    parts = ['{']
    for kk, vv in ents:
        parts.append(pad + render(kk, ind + 2) + ': ' + render(vv, ind + 2))
    parts.append(' ' * ind + '}')
    return '\n'.join(parts)


def main():
    try:
        sys.set_int_max_str_digits(0)
    except AttributeError:
        pass
    raw = sys.stdin.read()
    lines = raw.split('\n')
    n = int(lines[0].strip())
    out = []
    for k in range(1, n + 1):
        line = lines[k].strip() if k < len(lines) else ''
        data = bytes.fromhex(line)
        out.append('message %d:' % k)
        dec = Decoder(data)
        try:
            v = dec.value(0)
            if dec.pos < dec.n:
                raise Err(dec.pos, 'trailing bytes')
            out.append(render(v, 0))
            out.append('ok values=%d depth=%d sum=%d' % (dec.count, dec.maxd, dec.sum))
        except Err as e:
            out.append('error at byte %d: %s' % (e.p, e.msg))
    sys.stdout.write('\n'.join(out) + '\n')


main()
```