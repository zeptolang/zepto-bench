```zepto
import sys

HEXD = "0123456789abcdef"


class Val:
    kind: int
    num: big
    scale: int
    s: str
    items: list[Val]
    keys: list[Val]


class Dec:
    data: list[int]
    n: int
    pos: int
    refs: list[Val]
    count: int
    total: big
    maxd: int
    epos: int
    emsg: str


class ParseError(Exception):
    pass


def seterr(d: Dec, p: int, msg: str) -> None:
    d.epos = p
    d.emsg = msg


def clamp(a: big) -> int:
    if a > big(1000000000000):
        return 1000000000000
    return int(a)


def hexval(c: str) -> int:
    o = ord(c)
    if o >= 48 and o <= 57:
        return o - 48
    if o >= 97 and o <= 102:
        return o - 87
    return o - 55


def hex2(b: int) -> str:
    return HEXD[b // 16] + HEXD[b % 16]


def rb(d: Dec) -> int:
    if d.pos >= d.n:
        seterr(d, d.n, "truncated")
        raise ParseError("truncated")
    b = d.data[d.pos]
    d.pos += 1
    return b


def varint(d: Dec) -> big:
    start = d.pos
    acc = big(0)
    mul = big(1)
    last = 0
    nb = 0
    while True:
        b = rb(d)
        nb += 1
        acc = acc + mul * (b & 127)
        last = b
        if b < 128:
            break
        mul = mul * 128
    if nb > 1 and last == 0:
        seterr(d, start, "overlong varint")
        raise ParseError("overlong varint")
    return acc


def readuint(d: Dec, k: int) -> big:
    acc = big(0)
    for i in range(k):
        acc = acc * 256 + rb(d)
    return acc


def argument(d: Dec, info: int) -> big:
    if info <= 27:
        return big(info)
    if info == 28:
        return readuint(d, 1)
    if info == 29:
        return readuint(d, 2)
    if info == 30:
        return readuint(d, 8)
    return varint(d)


def rest(d: Dec, dep: int, p: int, tag: int) -> Val:
    t = tag >> 5
    info = tag & 31
    d.count += 1
    if t == 7:
        if info == 0:
            return Val(6, big(0), 0, "false", [], [])
        if info == 1:
            return Val(6, big(0), 0, "true", [], [])
        if info == 2:
            return Val(6, big(0), 0, "null", [], [])
        if info == 3:
            r = varint(d)
            idx = clamp(r)
            if idx >= len(d.refs):
                seterr(d, p, "bad reference")
                raise ParseError("bad reference")
            return d.refs[idx]
        seterr(d, p, "bad simple value")
        raise ParseError("bad simple value")
    if t == 0:
        a = argument(d, info)
        d.total = d.total + a
        return Val(0, a, 0, "", [], [])
    if t == 1:
        a = argument(d, info)
        num = big(-1) - a
        d.total = d.total + num
        return Val(0, num, 0, "", [], [])
    if t == 2 or t == 3:
        a = argument(d, info)
        la = clamp(a)
        if la > d.n - d.pos:
            seterr(d, d.n, "truncated")
            raise ParseError("truncated")
        start = d.pos
        s = ""
        kind = 1
        if t == 3:
            chars: list[str] = []
            for i in range(la):
                b = d.data[start + i]
                if b < 32 or b > 126:
                    seterr(d, start + i, "bad text")
                    raise ParseError("bad text")
                chars.append(chr(b))
            s = "".join(chars)
            kind = 2
        else:
            parts: list[str] = []
            for i in range(la):
                parts.append(hex2(d.data[start + i]))
            s = "".join(parts)
            kind = 1
        d.pos = start + la
        sv = Val(kind, big(0), 0, s, [], [])
        d.refs.append(sv)
        return sv
    if t == 4 or t == 5:
        own = dep + 1
        if own > 64:
            seterr(d, p, "too deep")
            raise ParseError("too deep")
        if own > d.maxd:
            d.maxd = own
        a = argument(d, info)
        cnt = clamp(a)
        if t == 4:
            items: list[Val] = []
            for i in range(cnt):
                items.append(value(d, own))
            return Val(3, big(0), 0, "", items, [])
        vals: list[Val] = []
        keys: list[Val] = []
        seen: set[str] = set()
        for i in range(cnt):
            kp = d.pos
            ktag = rb(d)
            kt = ktag >> 5
            if kt != 0 and kt != 1 and kt != 3:
                seterr(d, kp, "bad key")
                raise ParseError("bad key")
            k = rest(d, own, kp, ktag)
            sig = ""
            if k.kind == 0:
                sig = "i" + str(k.num)
            else:
                sig = "t" + k.s
            if sig in seen:
                seterr(d, kp, "duplicate key")
                raise ParseError("duplicate key")
            seen.add(sig)
            keys.append(k)
            vals.append(value(d, own))
        return Val(4, big(0), 0, "", vals, keys)
    # t == 6: decimal
    a = argument(d, info)
    if a > big(1000):
        seterr(d, p, "bad scale")
        raise ParseError("bad scale")
    sc = int(a)
    dp = d.pos
    dtag = rb(d)
    dt = dtag >> 5
    if dt != 0 and dt != 1:
        seterr(d, dp, "bad digits")
        raise ParseError("bad digits")
    da = argument(d, dtag & 31)
    dig = big(0)
    if dt == 0:
        dig = da
    else:
        dig = big(-1) - da
    return Val(5, dig, sc, "", [], [])


def value(d: Dec, dep: int) -> Val:
    p = d.pos
    tag = rb(d)
    return rest(d, dep, p, tag)


def scalar(v: Val) -> str:
    if v.kind == 0:
        return str(v.num)
    if v.kind == 1:
        return "<" + v.s + ">"
    if v.kind == 2:
        parts: list[str] = ['"']
        for c in v.s:
            if c == '"' or c == "\\":
                parts.append("\\")
            parts.append(c)
        parts.append('"')
        return "".join(parts)
    if v.kind == 5:
        neg = v.num < 0
        a = abs(v.num)
        digits = str(a)
        sc = v.scale
        if sc > 0:
            while len(digits) < sc + 1:
                digits = "0" + digits
            cut = len(digits) - sc
            digits = digits[:cut] + "." + digits[cut:]
        if neg:
            digits = "-" + digits
        return digits
    return v.s


def emit(v: Val, ind: int, prefix: str, out: list[str]) -> None:
    pad = " " * ind
    if v.kind == 3:
        if len(v.items) == 0:
            out.append(pad + prefix + "[]")
            return
        out.append(pad + prefix + "[")
        for it in v.items:
            emit(it, ind + 2, "", out)
        out.append(pad + "]")
        return
    if v.kind == 4:
        if len(v.keys) == 0:
            out.append(pad + prefix + "{}")
            return
        out.append(pad + prefix + "{")
        ii: list[int] = []
        tt: list[int] = []
        for i in range(len(v.keys)):
            if v.keys[i].kind == 0:
                ii.append(i)
            else:
                tt.append(i)
        ii2 = sorted(ii, key=lambda j: v.keys[j].num)
        tt2 = sorted(tt, key=lambda j: v.keys[j].s)
        order = ii2 + tt2
        for i in order:
            emit(v.items[i], ind + 2, scalar(v.keys[i]) + ": ", out)
        out.append(pad + "}")
        return
    out.append(pad + prefix + scalar(v))


def main() -> None:
    text = sys.stdin.read()
    lines = text.splitlines()
    n = int(lines[0].strip())
    out: list[str] = []
    for k in range(1, n + 1):
        line = ""
        if k < len(lines):
            line = lines[k].strip()
        data: list[int] = []
        for j in range(0, len(line), 2):
            data.append(hexval(line[j]) * 16 + hexval(line[j + 1]))
        out.append("message " + str(k) + ":")
        d = Dec(data, len(data), 0, [], 0, big(0), 0, 0, "")
        try:
            v = value(d, 0)
            if d.pos < d.n:
                seterr(d, d.pos, "trailing bytes")
                raise ParseError("trailing bytes")
            sub: list[str] = []
            emit(v, 0, "", sub)
            out.extend(sub)
            out.append("ok values=" + str(d.count) + " depth=" + str(d.maxd) + " sum=" + str(d.total))
        except ParseError as e:
            out.append("error at byte " + str(d.epos) + ": " + d.emsg)
    print("\n".join(out))


main()
```