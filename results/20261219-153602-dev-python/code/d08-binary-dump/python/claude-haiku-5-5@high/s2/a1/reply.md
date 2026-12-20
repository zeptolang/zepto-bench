```python
import sys


class DErr(Exception):
    def __init__(self, pos, msg):
        Exception.__init__(self)
        self.pos = pos
        self.msg = msg


class Dec:
    def __init__(self, data):
        self.d = data
        self.n = len(data)
        self.strings = []
        self.cnt = 0
        self.sum = 0
        self.maxd = 0

    def byte(self, pos):
        if pos >= self.n:
            raise DErr(self.n, 'truncated')
        return self.d[pos]

    def varint(self, pos):
        first = pos
        val = 0
        shift = 0
        while True:
            b = self.byte(pos)
            pos += 1
            val |= (b & 127) << shift
            shift += 7
            if b < 128:
                break
        if pos - first > 1 and self.d[pos - 1] == 0:
            raise DErr(first, 'overlong varint')
        return val, pos

    def arg(self, info, pos):
        if info < 28:
            return info, pos
        if info == 28:
            k = 1
        elif info == 29:
            k = 2
        elif info == 30:
            k = 8
        else:
            return self.varint(pos)
        if pos + k > self.n:
            raise DErr(self.n, 'truncated')
        return int.from_bytes(self.d[pos:pos + k], 'big'), pos + k

    def value(self, pos, depth, is_key):
        start = pos
        tag = self.byte(pos)
        pos += 1
        typ = tag >> 5
        info = tag & 31
        if is_key and typ not in (0, 1, 3):
            raise DErr(start, 'bad key')
        if typ in (4, 5) and depth + 1 > 64:
            raise DErr(start, 'too deep')
        self.cnt += 1
        if typ == 7:
            if info == 0:
                return ('const', 'false'), pos
            if info == 1:
                return ('const', 'true'), pos
            if info == 2:
                return ('const', 'null'), pos
            if info == 3:
                r, pos = self.varint(pos)
                if r >= len(self.strings):
                    raise DErr(start, 'bad reference')
                return self.strings[r], pos
            raise DErr(start, 'bad simple value')

        a, pos = self.arg(info, pos)
        if typ == 0:
            self.sum += a
            return ('int', a), pos
        if typ == 1:
            v = -1 - a
            self.sum += v
            return ('int', v), pos
        if typ == 2 or typ == 3:
            if pos + a > self.n:
                raise DErr(self.n, 'truncated')
            seg = self.d[pos:pos + a]
            if typ == 3:
                for i, b in enumerate(seg):
                    if b < 0x20 or b > 0x7e:
                        raise DErr(pos + i, 'bad text')
                node = ('text', seg.decode('ascii'))
            else:
                node = ('bytes', bytes(seg))
            self.strings.append(node)
            return node, pos + a
        if typ == 4:
            nd = depth + 1
            if nd > self.maxd:
                self.maxd = nd
            items = []
            for _ in range(a):
                it, pos = self.value(pos, nd, False)
                items.append(it)
            return ('list', items), pos
        if typ == 5:
            nd = depth + 1
            if nd > self.maxd:
                self.maxd = nd
            entries = []
            seen = set()
            for _ in range(a):
                kstart = pos
                key, pos = self.value(pos, nd, True)
                kk = ('i', key[1]) if key[0] == 'int' else ('t', key[1])
                if kk in seen:
                    raise DErr(kstart, 'duplicate key')
                seen.add(kk)
                val, pos = self.value(pos, nd, False)
                entries.append((key, val))
            return ('map', entries), pos
        # typ == 6
        if a > 1000:
            raise DErr(start, 'bad scale')
        dstart = pos
        dtag = self.byte(pos)
        pos += 1
        dt = dtag >> 5
        if dt not in (0, 1):
            raise DErr(dstart, 'bad digits')
        da, pos = self.arg(dtag & 31, pos)
        D = da if dt == 0 else -1 - da
        return ('dec', D, a), pos


def fmt_dec(D, A):
    neg = D < 0
    s = str(abs(D))
    if A == 0:
        body = s
    else:
        s = s.rjust(A + 1, '0')
        body = s[:-A] + '.' + s[-A:]
    return ('-' if neg else '') + body


def scalar(node):
    t = node[0]
    if t == 'int':
        return str(node[1])
    if t == 'bytes':
        return '<' + node[1].hex() + '>'
    if t == 'text':
        s = node[1]
        return '"' + s.replace('\\', '\\\\').replace('"', '\\"') + '"'
    if t == 'const':
        return node[1]
    if t == 'dec':
        return fmt_dec(node[1], node[2])
    return ''


def render(node, ind):
    t = node[0]
    if t == 'list':
        items = node[1]
        if not items:
            return ['[]']
        lines = ['[']
        pad = ' ' * (ind + 2)
        for it in items:
            sub = render(it, ind + 2)
            sub[0] = pad + sub[0]
            lines.extend(sub)
        lines.append(' ' * ind + ']')
        return lines
    if t == 'map':
        entries = node[1]
        if not entries:
            return ['{}']
        entries = sorted(
            entries,
            key=lambda e: (0, e[0][1]) if e[0][0] == 'int' else (1, e[0][1]))
        lines = ['{']
        pad = ' ' * (ind + 2)
        for k, v in entries:
            ks = scalar(k)
            vs = render(v, ind + 2)
            vs[0] = pad + ks + ': ' + vs[0]
            lines.extend(vs)
        lines.append(' ' * ind + '}')
        return lines
    return [scalar(node)]


def main():
    try:
        sys.set_int_max_str_digits(0)
    except Exception:
        pass
    raw = sys.stdin.read()
    lines = raw.split('\n')
    m = int(lines[0].strip())
    out = []
    for k in range(1, m + 1):
        line = lines[k].strip() if k < len(lines) else ''
        data = bytes.fromhex(line)
        out.append("message %d:" % k)
        dec = Dec(data)
        try:
            node, pos = dec.value(0, 0, False)
            if pos < dec.n:
                raise DErr(pos, 'trailing bytes')
        except DErr as e:
            out.append("error at byte %d: %s" % (e.pos, e.msg))
            continue
        out.extend(render(node, 0))
        out.append("ok values=%d depth=%d sum=%d" % (dec.cnt, dec.maxd, dec.sum))
    sys.stdout.write('\n'.join(out) + '\n')


main()
sys.exit(0)
```