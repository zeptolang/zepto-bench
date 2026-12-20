```zepto
import sys

HEX = "0123456789abcdef"


class DecodeError(Exception):
    pass


class Node:
    kind: int
    ival: big
    sval: str
    items: list[Node]
    keys: list[Node]
    scale: int


class Parser:
    data: list[int]
    n: int
    pos: int
    strs: list[Node]
    sumv: big
    count: int
    maxdepth: int
    errpos: int
    errmsg: str


def mk(kind: int) -> Node:
    return Node(kind, big(0), "", [], [], 0)


def fail(p: Parser, pos: int, msg: str) -> None:
    p.errpos = pos
    p.errmsg = msg
    raise DecodeError()


def read_byte(p: Parser) -> int:
    if p.pos >= p.n:
        fail(p, p.n, "truncated")
    b = p.data[p.pos]
    p.pos += 1
    return b


def read_varint(p: Parser) -> big:
    start = p.pos
    val = big(0)
    mul = big(1)
    last = 0
    while True:
        b = read_byte(p)
        val = val + big(b % 128) * mul
        mul = mul * 128
        last = b
        if b < 128:
            break
    if p.pos - start > 1 and last == 0:
        fail(p, start, "overlong varint")
    return val


def read_arg(p: Parser, info: int) -> big:
    if info < 28:
        return big(info)
    if info == 28:
        return big(read_byte(p))
    if info == 29:
        a = read_byte(p)
        b = read_byte(p)
        return big(a * 256 + b)
    if info == 30:
        v = big(0)
        for i in range(8):
            v = v * 256 + read_byte(p)
        return v
    return read_varint(p)


def clamp(a: big) -> int:
    if a > 1000000000:
        return 1000000000
    return int(a)


def keystr(nd: Node) -> str:
    if nd.kind == 0:
        return "i" + str(nd.ival)
    return "t" + nd.sval


def parse_value(p: Parser, pdepth: int) -> Node:
    tp = p.pos
    tag = read_byte(p)
    return parse_tagged(p, pdepth, tp, tag)


def parse_tagged(p: Parser, pdepth: int, tp: int, tag: int) -> Node:
    typ = tag // 32
    info = tag % 32
    p.count += 1
    if typ == 0:
        a = read_arg(p, info)
        nd = mk(0)
        nd.ival = a
        p.sumv = p.sumv + a
        return nd
    if typ == 1:
        a = read_arg(p, info)
        v = big(-1) - a
        nd = mk(0)
        nd.ival = v
        p.sumv = p.sumv + v
        return nd
    if typ == 2:
        L = clamp(read_arg(p, info))
        if L > p.n - p.pos:
            fail(p, p.n, "truncated")
        parts: list[str] = []
        for i in range(L):
            b = p.data[p.pos + i]
            parts.append(HEX[b // 16])
            parts.append(HEX[b % 16])
        p.pos += L
        nd = mk(1)
        nd.sval = "".join(parts)
        p.strs.append(nd)
        return nd
    if typ == 3:
        L = clamp(read_arg(p, info))
        if L > p.n - p.pos:
            fail(p, p.n, "truncated")
        chars: list[str] = []
        for i in range(L):
            b = p.data[p.pos + i]
            if b < 32 or b > 126:
                fail(p, p.pos + i, "bad text")
            chars.append(chr(b))
        p.pos += L
        nd = mk(2)
        nd.sval = "".join(chars)
        p.strs.append(nd)
        return nd
    if typ == 4 or typ == 5:
        d = pdepth + 1
        if d > 64:
            fail(p, tp, "too deep")
        if d > p.maxdepth:
            p.maxdepth = d
        cnt = clamp(read_arg(p, info))
        if typ == 4:
            lst = mk(3)
            for i in range(cnt):
                lst.items.append(parse_value(p, d))
            return lst
        mp = mk(4)
        kset: set[str] = set()
        for i in range(cnt):
            ktp = p.pos
            kt = read_byte(p)
            kty = kt // 32
            if kty != 0 and kty != 1 and kty != 3:
                fail(p, ktp, "bad key")
            key = parse_tagged(p, d, ktp, kt)
            ks = keystr(key)
            if ks in kset:
                fail(p, ktp, "duplicate key")
            kset.add(ks)
            mp.keys.append(key)
            mp.items.append(parse_value(p, d))
        return mp
    if typ == 6:
        sc = read_arg(p, info)
        if sc > 1000:
            fail(p, tp, "bad scale")
        dtp = p.pos
        dt = read_byte(p)
        dty = dt // 32
        if dty != 0 and dty != 1:
            fail(p, dtp, "bad digits")
        da = read_arg(p, dt % 32)
        dv = da
        if dty == 1:
            dv = big(-1) - da
        nd = mk(5)
        nd.ival = dv
        nd.scale = clamp(sc)
        return nd
    if typ == 7:
        if info == 0:
            return mk(7)
        if info == 1:
            return mk(6)
        if info == 2:
            return mk(8)
        if info == 3:
            R = read_varint(p)
            rc = clamp(R)
            if rc >= len(p.strs):
                fail(p, tp, "bad reference")
            return p.strs[rc]
        fail(p, tp, "bad simple value")
    return mk(8)


def dec_str(d: big, a: int) -> str:
    neg = d < 0
    s = ""
    if neg:
        s = str(big(0) - d)
    else:
        s = str(d)
    body = s
    if a > 0:
        while len(s) <= a:
            s = "0" + s
        body = s[:len(s) - a] + "." + s[len(s) - a:]
    if neg:
        return "-" + body
    return body


def scalar(nd: Node) -> str:
    if nd.kind == 0:
        return str(nd.ival)
    if nd.kind == 1:
        return "<" + nd.sval + ">"
    if nd.kind == 2:
        return '"' + nd.sval.replace("\\", "\\\\").replace('"', '\\"') + '"'
    if nd.kind == 5:
        return dec_str(nd.ival, nd.scale)
    if nd.kind == 6:
        return "true"
    if nd.kind == 7:
        return "false"
    return "null"


def map_order(nd: Node) -> list[int]:
    ints: list[int] = []
    texts: list[int] = []
    for i in range(len(nd.keys)):
        if nd.keys[i].kind == 0:
            ints.append(i)
        else:
            texts.append(i)
    ints2 = sorted(ints, key=lambda i: nd.keys[i].ival)
    texts2 = sorted(texts, key=lambda i: nd.keys[i].sval)
    return ints2 + texts2


def render(nd: Node, ind: str, prefix: str, out: list[str]) -> None:
    if nd.kind == 3:
        if len(nd.items) == 0:
            out.append(ind + prefix + "[]")
            return
        out.append(ind + prefix + "[")
        for it in nd.items:
            render(it, ind + "  ", "", out)
        out.append(ind + "]")
        return
    if nd.kind == 4:
        if len(nd.items) == 0:
            out.append(ind + prefix + "{}")
            return
        out.append(ind + prefix + "{")
        for i in map_order(nd):
            render(nd.items[i], ind + "  ", scalar(nd.keys[i]) + ": ", out)
        out.append(ind + "}")
        return
    out.append(ind + prefix + scalar(nd))


def hexval(c: str) -> int:
    o = ord(c)
    if o >= 97:
        return o - 87
    if o >= 65:
        return o - 55
    return o - 48


def main() -> None:
    lines = sys.stdin.read().splitlines()
    n = int(lines[0].strip())
    out: list[str] = []
    for k in range(1, n + 1):
        line = ""
        if k < len(lines):
            line = lines[k].strip()
        data: list[int] = []
        i = 0
        while i + 1 < len(line):
            data.append(hexval(line[i]) * 16 + hexval(line[i + 1]))
            i += 2
        p = Parser(data, len(data), 0, [], big(0), 0, 0, 0, "")
        out.append("message " + str(k) + ":")
        bad = False
        root = mk(8)
        try:
            root = parse_value(p, 0)
            if p.pos < p.n:
                fail(p, p.pos, "trailing bytes")
        except DecodeError:
            bad = True
        if bad:
            out.append("error at byte " + str(p.errpos) + ": " + p.errmsg)
        else:
            render(root, "", "", out)
            out.append("ok values=" + str(p.count) + " depth=" + str(p.maxdepth) + " sum=" + str(p.sumv))
    print("\n".join(out))


main()
```