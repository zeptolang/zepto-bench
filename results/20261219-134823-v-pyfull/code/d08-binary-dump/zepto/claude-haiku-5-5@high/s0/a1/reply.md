```zepto
enum Val:
    VInt(n: big)
    VBytes(h: str)
    VText(s: str)
    VDec(d: big, scale: int)
    VList(items: list[Val])
    VMap(keys: list[Val], vals: list[Val])
    VBool(b: bool)
    VNull

def capn(a: big) -> int:
    if a > big(1000000000000):
        return 1000000000000
    return int(a)

def esc(s: str) -> str:
    parts: list[str] = []
    for c in s:
        if c == '"' or c == "\\":
            parts.append("\\")
        parts.append(c)
    return "".join(parts)

def decstr(d: big, a: int) -> str:
    sign = ""
    if d < big(0):
        sign = "-"
    s = str(abs(d))
    if a == 0:
        return sign + s
    s = s.rjust(a + 1, "0")
    k = len(s) - a
    return sign + s[:k] + "." + s[k:]

def render(v: Val, ind: int) -> str:
    match v:
        case VInt(n):
            return str(n)
        case VBytes(h):
            return "<" + h + ">"
        case VText(s):
            return '"' + esc(s) + '"'
        case VDec(d, sc):
            return decstr(d, sc)
        case VBool(b):
            if b:
                return "true"
            return "false"
        case VNull:
            return "null"
        case VList(items):
            if len(items) == 0:
                return "[]"
            partsl: list[str] = []
            for e in items:
                partsl.append(" " * (ind + 2) + render(e, ind + 2))
            return "[\n" + "\n".join(partsl) + "\n" + " " * ind + "]"
        case VMap(keys, vals):
            if len(keys) == 0:
                return "{}"
            partsm: list[str] = []
            for i in range(len(keys)):
                partsm.append(" " * (ind + 2) + render(keys[i], ind + 2) + ": " + render(vals[i], ind + 2))
            return "{\n" + "\n".join(partsm) + "\n" + " " * ind + "}"
    return ""

class Dec:
    b: list[int]
    hx: str
    pos: int
    count: int
    maxd: int
    total: big
    strs: list[Val]

    def byte(self) -> int:
        if self.pos >= len(self.b):
            fail(str(len(self.b)) + ";truncated")
        v = self.b[self.pos]
        self.pos = self.pos + 1
        return v

    def varint(self) -> big:
        start = self.pos
        res = big(0)
        mul = big(1)
        nb = 0
        last = 0
        while True:
            c = self.byte()
            nb += 1
            res = res + big(c % 128) * mul
            mul = mul * 128
            last = c
            if c < 128:
                break
        if nb > 1 and last == 0:
            fail(str(start) + ";overlong varint")
        return res

    def arg(self, info: int) -> big:
        if info <= 27:
            return big(info)
        k = 0
        if info == 28:
            k = 1
        elif info == 29:
            k = 2
        elif info == 30:
            k = 8
        else:
            return self.varint()
        res = big(0)
        for i in range(k):
            res = res * 256 + big(self.byte())
        return res

    def value(self, level: int) -> Val:
        tag_pos = self.pos
        tag = self.byte()
        typ = tag // 32
        info = tag % 32
        self.count = self.count + 1
        if typ == 0:
            a = self.arg(info)
            self.total = self.total + a
            v0: Val = VInt(a)
            return v0
        if typ == 1:
            a = big(-1) - self.arg(info)
            self.total = self.total + a
            v1: Val = VInt(a)
            return v1
        if typ == 2 or typ == 3:
            a = self.arg(info)
            rem = len(self.b) - self.pos
            if a > big(rem):
                fail(str(len(self.b)) + ";truncated")
            n = int(a)
            start = self.pos
            self.pos = self.pos + n
            if typ == 2:
                vb: Val = VBytes(self.hx[2 * start:2 * start + 2 * n])
                self.strs.append(vb)
                return vb
            for i in range(start, start + n):
                c = self.b[i]
                if c < 32 or c > 126:
                    fail(str(i) + ";bad text")
            chars: list[str] = []
            for i in range(start, start + n):
                chars.append(chr(self.b[i]))
            vt: Val = VText("".join(chars))
            self.strs.append(vt)
            return vt
        if typ == 4 or typ == 5:
            d = level + 1
            if d > 64:
                fail(str(tag_pos) + ";too deep")
            if d > self.maxd:
                self.maxd = d
            a = self.arg(info)
            cnt = capn(a)
            if typ == 5:
                return self.mapbody(d, cnt)
            items: list[Val] = []
            for i in range(cnt):
                items.append(self.value(d))
            lv: Val = VList(items)
            return lv
        if typ == 6:
            a = self.arg(info)
            if a > big(1000):
                fail(str(tag_pos) + ";bad scale")
            sc = int(a)
            dpos = self.pos
            if self.pos >= len(self.b):
                fail(str(len(self.b)) + ";truncated")
            dt = self.b[self.pos] // 32
            if dt != 0 and dt != 1:
                fail(str(dpos) + ";bad digits")
            dtag = self.byte()
            dd = self.arg(dtag % 32)
            if dt == 1:
                dd = big(-1) - dd
            dv: Val = VDec(dd, sc)
            return dv
        # typ == 7
        if info == 0:
            fv: Val = VBool(False)
            return fv
        if info == 1:
            tv: Val = VBool(True)
            return tv
        if info == 2:
            nv: Val = VNull
            return nv
        if info == 3:
            r = self.varint()
            if r >= big(len(self.strs)):
                fail(str(tag_pos) + ";bad reference")
            return self.strs[int(r)]
        fail(str(tag_pos) + ";bad simple value")
        return VNull

    def mapbody(self, d: int, cnt: int) -> Val:
        ik: list[tuple[big, Val, Val]] = []
        tk: list[tuple[str, Val, Val]] = []
        seen: set[str] = set()
        for i in range(cnt):
            kpos = self.pos
            if self.pos >= len(self.b):
                fail(str(len(self.b)) + ";truncated")
            kt = self.b[self.pos] // 32
            if kt != 0 and kt != 1 and kt != 3:
                fail(str(kpos) + ";bad key")
            key = self.value(d)
            ks = ""
            isint = False
            ival = big(0)
            sval = ""
            match key:
                case VInt(n):
                    ks = "i" + str(n)
                    ival = n
                    isint = True
                case VText(s):
                    ks = "t" + s
                    sval = s
                case _:
                    ks = "?"
            if ks in seen:
                fail(str(kpos) + ";duplicate key")
            seen.add(ks)
            val = self.value(d)
            if isint:
                ik.append((ival, key, val))
            else:
                tk.append((sval, key, val))
        ik.sort(key=lambda e: e[0])
        tk.sort(key=lambda e: e[0])
        keys: list[Val] = []
        vals: list[Val] = []
        for e in ik:
            keys.append(e[1])
            vals.append(e[2])
        for e in tk:
            keys.append(e[1])
            vals.append(e[2])
        mv: Val = VMap(keys, vals)
        return mv

    def run(self) -> Val:
        v = self.value(0)
        if self.pos != len(self.b):
            fail(str(self.pos) + ";trailing bytes")
        return v

def main():
    lines = read_lines()
    n = int(lines[0].strip())
    out: list[str] = []
    for k in range(1, n + 1):
        line = ""
        if k < len(lines):
            line = lines[k].strip()
        hx = line.lower()
        bs: list[int] = []
        for i in range(len(hx) // 2):
            bs.append(int(hx[2 * i:2 * i + 2], 16))
        out.append("message " + str(k) + ":")
        try:
            d = Dec(bs, hx, 0, 0, 0, big(0), [])
            v = d.run()
            out.append(render(v, 0))
            out.append("ok values=" + str(d.count) + " depth=" + str(d.maxd) + " sum=" + str(d.total))
        except e:
            idx = e.find(";")
            out.append("error at byte " + e[:idx] + ": " + e[idx + 1:])
    print("\n".join(out))
```