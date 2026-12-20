```zepto
class Dec:
    data: list[int]
    n: int
    pos: int
    total: big
    errpos: int
    errmsg: str
    strs: list[str] = []
    nvals: int = 0
    maxdepth: int = 0

    def err(self, p: int, msg: str):
        self.errpos = p
        self.errmsg = msg
        fail(msg)

    def read_byte(self) -> int:
        if self.pos >= self.n:
            self.err(self.n, "truncated")
        b = self.data[self.pos]
        self.pos = self.pos + 1
        return b

    def read_varint(self) -> big:
        start = self.pos
        v = big(0)
        mul = big(1)
        cnt = 0
        last = 0
        while True:
            b = self.read_byte()
            v = v + big(b & 127) * mul
            mul = mul * big(128)
            cnt = cnt + 1
            last = b
            if b < 128:
                break
        if cnt > 1 and last == 0:
            self.err(start, "overlong varint")
        return v

    def read_arg(self, info: int) -> big:
        if info < 28:
            return big(info)
        if info == 31:
            return self.read_varint()
        k = 1
        if info == 29:
            k = 2
        if info == 30:
            k = 8
        v = big(0)
        for i in range(k):
            b = self.read_byte()
            v = v * big(256) + big(b)
        return v

    def read_text(self, info: int) -> str:
        a = self.read_arg(info)
        k = cl(a)
        if self.pos + k > self.n:
            self.err(self.n, "truncated")
        chars: list[str] = []
        for i in range(k):
            b = self.data[self.pos + i]
            if b < 32 or b > 126:
                self.err(self.pos + i, "bad text")
            chars.append(chr(b))
        self.pos = self.pos + k
        return "".join(chars)

    def read_bytes(self, info: int) -> str:
        a = self.read_arg(info)
        k = cl(a)
        if self.pos + k > self.n:
            self.err(self.n, "truncated")
        parts: list[str] = []
        for i in range(k):
            parts.append(f"{self.data[self.pos + i]:02x}")
        self.pos = self.pos + k
        return "<" + "".join(parts) + ">"

    def value(self, ind: int, nest: int) -> str:
        p = self.pos
        tag = self.read_byte()
        typ = tag >> 5
        info = tag & 31
        self.nvals = self.nvals + 1
        if typ == 4 or typ == 5:
            if nest + 1 > 64:
                self.err(p, "too deep")
            if nest + 1 > self.maxdepth:
                self.maxdepth = nest + 1
        if typ == 0 or typ == 1:
            a = self.read_arg(info)
            v = a
            if typ == 1:
                v = big(-1) - a
            self.total = self.total + v
            return str(v)
        if typ == 2:
            s = self.read_bytes(info)
            self.strs.append(s)
            return s
        if typ == 3:
            t = self.read_text(info)
            s = "\"" + esc(t) + "\""
            self.strs.append(s)
            return s
        if typ == 4:
            cnt = cl(self.read_arg(info))
            if cnt == 0:
                return "[]"
            inner = " " * (ind + 2)
            items: list[str] = []
            for i in range(cnt):
                items.append(inner + self.value(ind + 2, nest + 1))
            return "[\n" + "\n".join(items) + "\n" + " " * ind + "]"
        if typ == 5:
            mcnt = cl(self.read_arg(info))
            if mcnt == 0:
                return "{}"
            minner = " " * (ind + 2)
            seen: set[str] = set()
            ents: list[tuple[int, big, str, str, str]] = []
            for j in range(mcnt):
                kp = self.pos
                kt = self.read_byte()
                ktyp = kt >> 5
                if ktyp != 0 and ktyp != 1 and ktyp != 3:
                    self.err(kp, "bad key")
                kinfo = kt & 31
                ktxt = ""
                kbig = big(0)
                grp = 0
                ks = ""
                kid = ""
                if ktyp == 3:
                    ktxt = self.read_text(kinfo)
                    ks = "\"" + esc(ktxt) + "\""
                    self.strs.append(ks)
                    kid = "t:" + ktxt
                    grp = 1
                else:
                    ka = self.read_arg(kinfo)
                    kbig = ka
                    if ktyp == 1:
                        kbig = big(-1) - ka
                    self.total = self.total + kbig
                    ks = str(kbig)
                    kid = "i:" + ks
                self.nvals = self.nvals + 1
                if kid in seen:
                    self.err(kp, "duplicate key")
                seen.add(kid)
                vs = self.value(ind + 2, nest + 1)
                ents.append((grp, kbig, ktxt, ks, vs))
            ents.sort(key=lambda e: (e[0], e[1], e[2]))
            lines: list[str] = []
            for e in ents:
                lines.append(minner + e[3] + ": " + e[4])
            return "{\n" + "\n".join(lines) + "\n" + " " * ind + "}"
        if typ == 6:
            sa = self.read_arg(info)
            if sa > big(1000):
                self.err(p, "bad scale")
            scale = int(sa)
            dp = self.pos
            dt = self.read_byte()
            dtyp = dt >> 5
            if dtyp != 0 and dtyp != 1:
                self.err(dp, "bad digits")
            da = self.read_arg(dt & 31)
            dv = da
            if dtyp == 1:
                dv = big(-1) - da
            neg = dv < big(0)
            mag = dv
            if neg:
                mag = big(0) - dv
            ds = str(mag)
            if scale == 0:
                return str(dv)
            if len(ds) < scale + 1:
                ds = "0" * (scale + 1 - len(ds)) + ds
            ip = ds[:len(ds) - scale]
            fp = ds[len(ds) - scale:]
            r = ip + "." + fp
            if neg:
                r = "-" + r
            return r
        # type 7
        if info == 0:
            return "false"
        if info == 1:
            return "true"
        if info == 2:
            return "null"
        if info == 3:
            rr = cl(self.read_varint())
            if rr >= len(self.strs):
                self.err(p, "bad reference")
            return self.strs[rr]
        self.err(p, "bad simple value")
        return ""

def esc(t: str) -> str:
    return t.replace("\\", "\\\\").replace("\"", "\\\"")

def cl(a: big) -> int:
    if a > big(1000000000000):
        return 1000000000000
    return int(a)

def hex_to_bytes(h: str) -> list[int]:
    res: list[int] = []
    for i in range(0, len(h), 2):
        res.append(int(h[i:i + 2], 16))
    return res

def solve_one(bs: list[int]) -> str:
    st = Dec(data=bs, n=len(bs), pos=0, total=big(0), errpos=0, errmsg="")
    try:
        body = st.value(0, 0)
        if st.pos < st.n:
            st.err(st.pos, "trailing bytes")
        return body + "\nok values=" + str(st.nvals) + " depth=" + str(st.maxdepth) + " sum=" + str(st.total)
    except e:
        return "error at byte " + str(st.errpos) + ": " + e

def main():
    lines = read_lines()
    cnt = int(lines[0].strip())
    out: list[str] = []
    for k in range(cnt):
        hx = ""
        if k + 1 < len(lines):
            hx = lines[k + 1].strip()
        bs = hex_to_bytes(hx)
        out.append("message " + str(k + 1) + ":")
        out.append(solve_one(bs))
    print("\n".join(out))
```