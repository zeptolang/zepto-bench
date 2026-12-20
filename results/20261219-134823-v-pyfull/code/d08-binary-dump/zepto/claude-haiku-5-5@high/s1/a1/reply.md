```zepto
class Dec:
    data: list[int]
    n: int
    pos: int
    count: int
    maxd: int
    total: big
    strs: list[str]

def err(p: int, msg: str):
    fail(str(p) + "|" + msg)

def take(st: Dec) -> int:
    if st.pos >= st.n:
        err(st.n, "truncated")
    b = st.data[st.pos]
    st.pos += 1
    return b

def read_be(st: Dec, k: int) -> big:
    v = big(0)
    for i in range(k):
        v = v * big(256) + big(take(st))
    return v

def read_varint(st: Dec) -> big:
    start = st.pos
    v = big(0)
    mult = big(1)
    cnt = 0
    b = 128
    while (b & 128) != 0:
        b = take(st)
        cnt += 1
        v = v + big(b & 127) * mult
        mult = mult * big(128)
    if cnt > 1 and b == 0:
        err(start, "overlong varint")
    return v

def argument(st: Dec, info: int) -> big:
    if info < 28:
        return big(info)
    if info == 28:
        return read_be(st, 1)
    if info == 29:
        return read_be(st, 2)
    if info == 30:
        return read_be(st, 8)
    return read_varint(st)

def span(st: Dec, a: big) -> int:
    if a > big(st.n - st.pos):
        err(st.n, "truncated")
    start = st.pos
    st.pos += int(a)
    return start

def text_of(st: Dec, start: int, k: int) -> str:
    parts: list[str] = []
    for i in range(k):
        b = st.data[start + i]
        if b < 32 or b > 126:
            err(start + i, "bad text")
        parts.append(chr(b))
    return "".join(parts)

def hexstr(st: Dec, start: int, k: int) -> str:
    parts: list[str] = []
    for i in range(k):
        v = st.data[start + i]
        parts.append(f"{v:02x}")
    return "".join(parts)

def escape(t: str) -> str:
    return t.replace("\\", "\\\\").replace("\"", "\\\"")

def fmt_dec(d: big, scale: int) -> str:
    neg = d < big(0)
    a = d
    if neg:
        a = -d
    s = str(a)
    sign = ""
    if neg:
        sign = "-"
    if scale == 0:
        return sign + s
    while len(s) < scale + 1:
        s = "0" + s
    k = len(s) - scale
    return sign + s[:k] + "." + s[k:]

def value(st: Dec, ind: int, cur: int) -> str:
    tpos = st.pos
    tag = take(st)
    typ = tag >> 5
    info = tag & 31
    st.count += 1
    if typ <= 1:
        a = argument(st, info)
        if typ == 0:
            st.total = st.total + a
            return str(a)
        v = big(-1) - a
        st.total = st.total + v
        return str(v)
    if typ == 2:
        a = argument(st, info)
        start = span(st, a)
        r = "<" + hexstr(st, start, int(a)) + ">"
        st.strs.append(r)
        return r
    if typ == 3:
        a = argument(st, info)
        start = span(st, a)
        t = text_of(st, start, int(a))
        r = "\"" + escape(t) + "\""
        st.strs.append(r)
        return r
    if typ == 4 or typ == 5:
        if cur + 1 > 64:
            err(tpos, "too deep")
        if cur + 1 > st.maxd:
            st.maxd = cur + 1
        a = argument(st, info)
        remaining = st.n - st.pos
        cnt = remaining + 1
        if a <= big(remaining):
            cnt = int(a)
        pad = " " * ind
        pad2 = " " * (ind + 2)
        if typ == 4:
            if cnt == 0:
                return "[]"
            items: list[str] = []
            for i in range(cnt):
                items.append(pad2 + value(st, ind + 2, cur + 1))
            return "[\n" + "\n".join(items) + "\n" + pad + "]"
        if cnt == 0:
            return "{}"
        entries: list[tuple[int, big, str, str]] = []
        seen: set[str] = set()
        for i in range(cnt):
            kpos = st.pos
            ktag = take(st)
            ktyp = ktag >> 5
            kinfo = ktag & 31
            if ktyp != 0 and ktyp != 1 and ktyp != 3:
                err(kpos, "bad key")
            st.count += 1
            ka = argument(st, kinfo)
            group = 0
            ival = big(0)
            tval = ""
            ident = ""
            rend = ""
            if ktyp == 3:
                kstart = span(st, ka)
                tval = text_of(st, kstart, int(ka))
                group = 1
                ident = "t" + tval
                rend = "\"" + escape(tval) + "\""
                st.strs.append(rend)
            else:
                if ktyp == 0:
                    ival = ka
                else:
                    ival = big(-1) - ka
                st.total = st.total + ival
                ident = "i" + str(ival)
                rend = str(ival)
            if ident in seen:
                err(kpos, "duplicate key")
            seen.add(ident)
            vs = value(st, ind + 2, cur + 1)
            entries.append((group, ival, tval, pad2 + rend + ": " + vs))
        entries.sort()
        lines: list[str] = []
        for e in entries:
            lines.append(e[3])
        return "{\n" + "\n".join(lines) + "\n" + pad + "}"
    if typ == 6:
        a = argument(st, info)
        if a > big(1000):
            err(tpos, "bad scale")
        dpos = st.pos
        dtag = take(st)
        dtyp = dtag >> 5
        if dtyp != 0 and dtyp != 1:
            err(dpos, "bad digits")
        da = argument(st, dtag & 31)
        d = da
        if dtyp == 1:
            d = big(-1) - da
        return fmt_dec(d, int(a))
    # type 7
    if info == 0:
        return "false"
    if info == 1:
        return "true"
    if info == 2:
        return "null"
    if info == 3:
        ref = read_varint(st)
        if ref >= big(len(st.strs)):
            err(tpos, "bad reference")
        return st.strs[int(ref)]
    err(tpos, "bad simple value")
    return ""

def hexbytes(hx: str) -> list[int]:
    out: list[int] = []
    for i in range(0, len(hx), 2):
        out.append(int(hx[i:i + 2], 16))
    return out

def main():
    lines = read_lines()
    n = int(lines[0].strip())
    for k in range(1, n + 1):
        hx = ""
        if k < len(lines):
            hx = lines[k].strip()
        data = hexbytes(hx)
        print(f"message {k}:")
        try:
            st = Dec(data=data, n=len(data), pos=0, count=0, maxd=0, total=big(0), strs=[])
            text = value(st, 0, 0)
            if st.pos != st.n:
                err(st.pos, "trailing bytes")
            print(text)
            print(f"ok values={st.count} depth={st.maxd} sum={st.total}")
        except e:
            idx = e.find("|")
            p = int(e[:idx])
            print(f"error at byte {p}: {e[idx + 1:]}")
```