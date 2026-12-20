```zepto
import sys


class DecodeError(Exception):
    pass


HEX: str = "0123456789abcdef"
data: list[int] = []
pos: int = 0
nvals: int = 0
maxdepth: int = 0
total: big = big(0)
strs: list[str] = []
errpos: int = 0


def fail(p: int, msg: str) -> None:
    global errpos
    errpos = p
    raise DecodeError(msg)


def byte_at() -> int:
    global pos
    if pos >= len(data):
        fail(len(data), "truncated")
    b: int = data[pos]
    pos += 1
    return b


def read_be(n: int) -> big:
    val: big = big(0)
    for i in range(n):
        bb: int = byte_at()
        val = val * 256 + bb
    return val


def read_varint() -> big:
    start: int = pos
    val: big = big(0)
    mult: big = big(1)
    count: int = 0
    done: bool = False
    while not done:
        vb: int = byte_at()
        count += 1
        val = val + big(vb & 127) * mult
        mult = mult * 128
        if (vb & 128) == 0:
            if count > 1 and vb == 0:
                fail(start, "overlong varint")
            done = True
    return val


def read_arg(info: int) -> big:
    if info <= 27:
        return big(info)
    if info == 28:
        return read_be(1)
    if info == 29:
        return read_be(2)
    if info == 30:
        return read_be(8)
    return read_varint()


def cap(a: big) -> int:
    if a > big(1000000000000):
        return 1000000000000
    return int(a)


def span(a: big) -> int:
    global pos
    rem: int = len(data) - pos
    if a > big(rem):
        fail(len(data), "truncated")
    start: int = pos
    pos = pos + int(a)
    return start


def hexstr(start: int, n: int) -> str:
    parts: list[str] = []
    for i in range(n):
        b: int = data[start + i]
        parts.append(HEX[b // 16])
        parts.append(HEX[b % 16])
    return "".join(parts)


def text_raw(start: int, n: int) -> str:
    parts: list[str] = []
    for i in range(n):
        b: int = data[start + i]
        if b < 32 or b > 126:
            fail(start + i, "bad text")
        parts.append(chr(b))
    return "".join(parts)


def escape(raw: str) -> str:
    parts: list[str] = []
    for i in range(len(raw)):
        c: str = raw[i]
        if c == '"' or c == "\\":
            parts.append("\\")
        parts.append(c)
    return '"' + "".join(parts) + '"'


def parse_value(depth: int) -> list[str]:
    global nvals, total, maxdepth
    tagpos: int = pos
    tag: int = byte_at()
    typ: int = tag // 32
    info: int = tag % 32
    nvals += 1
    if typ == 4 or typ == 5:
        if depth + 1 > 64:
            fail(tagpos, "too deep")
        if depth + 1 > maxdepth:
            maxdepth = depth + 1
    if typ == 0:
        ia: big = read_arg(info)
        total = total + ia
        return [str(ia)]
    if typ == 1:
        ib: big = read_arg(info)
        iv: big = -1 - ib
        total = total + iv
        return [str(iv)]
    if typ == 2:
        ba: big = read_arg(info)
        bst: int = span(ba)
        brep: str = "<" + hexstr(bst, int(ba)) + ">"
        strs.append(brep)
        return [brep]
    if typ == 3:
        ta: big = read_arg(info)
        tst: int = span(ta)
        traw: str = text_raw(tst, int(ta))
        trep: str = escape(traw)
        strs.append(trep)
        return [trep]
    if typ == 4:
        la: big = read_arg(info)
        n4: int = cap(la)
        if n4 == 0:
            return ["[]"]
        lines4: list[str] = ["["]
        for i in range(n4):
            child: list[str] = parse_value(depth + 1)
            for cl in child:
                lines4.append("  " + cl)
        lines4.append("]")
        return lines4
    if typ == 5:
        ma: big = read_arg(info)
        n5: int = cap(ma)
        if n5 == 0:
            return ["{}"]
        seen: dict[str, bool] = {}
        ints: list[tuple[big, list[str]]] = []
        texts: list[tuple[str, list[str]]] = []
        for i in range(n5):
            kpos: int = pos
            ktag: int = byte_at()
            ktyp: int = ktag // 32
            kinfo: int = ktag % 32
            if ktyp != 0 and ktyp != 1 and ktyp != 3:
                fail(kpos, "bad key")
            nvals += 1
            if ktyp == 3:
                ka: big = read_arg(kinfo)
                kst: int = span(ka)
                kraw: str = text_raw(kst, int(ka))
                krep: str = escape(kraw)
                strs.append(krep)
                dk: str = "t" + krep
                if dk in seen:
                    fail(kpos, "duplicate key")
                seen[dk] = True
                vl: list[str] = parse_value(depth + 1)
                texts.append((kraw, [krep + ": " + vl[0]] + vl[1:]))
            else:
                ka2: big = read_arg(kinfo)
                kv: big = ka2
                if ktyp == 1:
                    kv = -1 - ka2
                total = total + kv
                dk2: str = "i" + str(kv)
                if dk2 in seen:
                    fail(kpos, "duplicate key")
                seen[dk2] = True
                vl2: list[str] = parse_value(depth + 1)
                ints.append((kv, [str(kv) + ": " + vl2[0]] + vl2[1:]))
        ints_sorted = sorted(ints, key=lambda p: p[0])
        texts_sorted = sorted(texts, key=lambda p: p[0])
        lines5: list[str] = ["{"]
        for ent in ints_sorted:
            for el in ent[1]:
                lines5.append("  " + el)
        for ent2 in texts_sorted:
            for el2 in ent2[1]:
                lines5.append("  " + el2)
        lines5.append("}")
        return lines5
    if typ == 6:
        sc: big = read_arg(info)
        if sc > big(1000):
            fail(tagpos, "bad scale")
        scale: int = int(sc)
        dpos: int = pos
        dtag: int = byte_at()
        dtyp: int = dtag // 32
        dinfo: int = dtag % 32
        if dtyp != 0 and dtyp != 1:
            fail(dpos, "bad digits")
        dg: big = read_arg(dinfo)
        neg: bool = False
        mag: big = dg
        if dtyp == 1:
            neg = True
            mag = dg + 1
        ds: str = str(mag)
        while len(ds) < scale + 1:
            ds = "0" + ds
        body: str = ds
        if scale > 0:
            body = ds[0:len(ds) - scale] + "." + ds[len(ds) - scale:]
        if neg:
            body = "-" + body
        return [body]
    # typ == 7
    if info == 0:
        return ["false"]
    if info == 1:
        return ["true"]
    if info == 2:
        return ["null"]
    if info == 3:
        rr: big = read_varint()
        if rr >= big(len(strs)):
            fail(tagpos, "bad reference")
        return [strs[int(rr)]]
    fail(tagpos, "bad simple value")
    return []


def hexval(c: str) -> int:
    o: int = ord(c)
    if o >= 97:
        return o - 87
    if o >= 65:
        return o - 55
    return o - 48


def main() -> None:
    global data, pos, nvals, maxdepth, total, strs
    text: str = sys.stdin.read()
    lines: list[str] = text.splitlines()
    n: int = int(lines[0].strip())
    out: list[str] = []
    for k in range(n):
        h: str = ""
        if k + 1 < len(lines):
            h = lines[k + 1].strip()
        bs: list[int] = []
        for j in range(0, len(h), 2):
            bs.append(hexval(h[j]) * 16 + hexval(h[j + 1]))
        data = bs
        pos = 0
        nvals = 0
        maxdepth = 0
        total = big(0)
        strs = []
        out.append("message " + str(k + 1) + ":")
        try:
            res: list[str] = parse_value(0)
            if pos != len(data):
                fail(pos, "trailing bytes")
            for rl in res:
                out.append(rl)
            out.append("ok values=" + str(nvals) + " depth=" + str(maxdepth) + " sum=" + str(total))
        except DecodeError as e:
            out.append("error at byte " + str(errpos) + ": " + str(e))
    sys.stdout.write("\n".join(out) + "\n")


main()
```