This is a single-pass decoder. A `Dec` class holds the byte position, the list of completed strings (stored already rendered, so references can reuse them), the value count, the maximum depth and the big-integer sum. Errors raise through `fail` with the full error line as the message, and `main` catches it and prints it in place of the value. I have not compiled or run this against Zepto 0.1.0, so the parts I'm least sure of are the big/int conversions, `sort(key=...)` on `big` keys and the `dict` used as a set.

```zepto
def hexv(c: int) -> int:
    if c <= 57:
        return c - 48
    if c >= 97:
        return c - 87
    return c - 55

def hexd(x: int) -> str:
    if x < 10:
        return chr(48 + x)
    return chr(87 + x)

def render_text(raw: str) -> str:
    out = "\""
    for ch in raw:
        if ch == "\"" or ch == "\\":
            out += "\\"
        out += ch
    return out + "\""

def to_bytes(line: str) -> list[int]:
    vals: list[int] = []
    for ch in line:
        vals.append(hexv(ord(ch)))
    out: list[int] = []
    j = 0
    while j + 1 < len(vals):
        out.append(vals[j] * 16 + vals[j + 1])
        j += 2
    return out

class Dec:
    data: list[int]
    pos: int = 0
    nvals: int = 0
    maxd: int = 0
    total: big = big(0)
    strs: list[str] = []

    def byte(self) -> int:
        if self.pos >= len(self.data):
            fail(f"error at byte {len(self.data)}: truncated")
        b = self.data[self.pos]
        self.pos += 1
        return b

    def fixed(self, n: int) -> big:
        v = big(0)
        for i in range(n):
            v = v * 256 + self.byte()
        return v

    def varint(self) -> big:
        start = self.pos
        v = big(0)
        mult = big(1)
        while True:
            b = self.byte()
            v = v + mult * (b % 128)
            if b < 128:
                break
            mult = mult * 128
        if self.pos - start > 1 and self.data[self.pos - 1] == 0:
            fail(f"error at byte {start}: overlong varint")
        return v

    def arg(self, info: int) -> big:
        if info < 28:
            return big(info)
        if info == 28:
            return self.fixed(1)
        if info == 29:
            return self.fixed(2)
        if info == 30:
            return self.fixed(8)
        return self.varint()

    def take(self, A: big) -> int:
        rem = len(self.data) - self.pos
        if A > big(rem):
            fail(f"error at byte {len(self.data)}: truncated")
        return int(A)

    def cap(self, A: big) -> int:
        if A > big(1000000000):
            return 1000000000
        return int(A)

    def text_raw(self, A: big) -> str:
        n = self.take(A)
        raw = ""
        for i in range(n):
            b = self.data[self.pos]
            if b < 32 or b > 126:
                fail(f"error at byte {self.pos}: bad text")
            raw += chr(b)
            self.pos += 1
        return raw

    def bytes_hex(self, A: big) -> str:
        n = self.take(A)
        out = "<"
        for i in range(n):
            b = self.data[self.pos]
            self.pos += 1
            out += hexd(b // 16) + hexd(b % 16)
        return out + ">"

    def value(self, parent: int, indent: str) -> str:
        start = self.pos
        tag = self.byte()
        typ = tag // 32
        info = tag % 32
        self.nvals += 1
        if typ == 7:
            if info == 0:
                return "false"
            if info == 1:
                return "true"
            if info == 2:
                return "null"
            if info != 3:
                fail(f"error at byte {start}: bad simple value")
            r = self.varint()
            if r >= big(len(self.strs)):
                fail(f"error at byte {start}: bad reference")
            return self.strs[int(r)]
        if typ < 2:
            A = self.arg(info)
            v = A
            if typ == 1:
                v = big(0) - A - 1
            self.total = self.total + v
            return str(v)
        if typ == 2:
            A = self.arg(info)
            s = self.bytes_hex(A)
            self.strs.append(s)
            return s
        if typ == 3:
            A = self.arg(info)
            raw = self.text_raw(A)
            s = render_text(raw)
            self.strs.append(s)
            return s
        if typ == 4 or typ == 5:
            d = parent + 1
            if d > 64:
                fail(f"error at byte {start}: too deep")
            if d > self.maxd:
                self.maxd = d
            A = self.arg(info)
            child = indent + "  "
            cnt = self.cap(A)
            if typ == 4:
                if A == big(0):
                    return "[]"
                out = "[\n"
                for i in range(cnt):
                    out += child + self.value(d, child) + "\n"
                return out + indent + "]"
            if A == big(0):
                return "{}"
            seen: dict[str, bool] = {}
            ient: list[tuple[big, str]] = []
            tent: list[tuple[str, str]] = []
            for i in range(cnt):
                ktag_pos = self.pos
                ktag = self.byte()
                ktyp = ktag // 32
                kinfo = ktag % 32
                if ktyp != 0 and ktyp != 1 and ktyp != 3:
                    fail(f"error at byte {ktag_pos}: bad key")
                self.nvals += 1
                kA = self.arg(kinfo)
                if ktyp == 3:
                    raw = self.text_raw(kA)
                    ks = render_text(raw)
                    self.strs.append(ks)
                    canon = "t" + raw
                    if canon in seen:
                        fail(f"error at byte {ktag_pos}: duplicate key")
                    seen[canon] = True
                    vs = self.value(d, child)
                    tent.append((raw, ks + ": " + vs))
                else:
                    kv = kA
                    if ktyp == 1:
                        kv = big(0) - kA - 1
                    self.total = self.total + kv
                    canon = "i" + str(kv)
                    if canon in seen:
                        fail(f"error at byte {ktag_pos}: duplicate key")
                    seen[canon] = True
                    vs = self.value(d, child)
                    ient.append((kv, str(kv) + ": " + vs))
            ient.sort(key=lambda t: t[0])
            tent.sort(key=lambda t: t[0])
            out = "{\n"
            for e in ient:
                out += child + e[1] + "\n"
            for e in tent:
                out += child + e[1] + "\n"
            return out + indent + "}"
        # typ == 6: decimal
        A = self.arg(info)
        if A > big(1000):
            fail(f"error at byte {start}: bad scale")
        scale = int(A)
        dpos = self.pos
        dtag = self.byte()
        dtyp = dtag // 32
        if dtyp != 0 and dtyp != 1:
            fail(f"error at byte {dpos}: bad digits")
        D = self.arg(dtag % 32)
        if dtyp == 1:
            D = big(0) - D - 1
        neg = D < big(0)
        a = D
        if neg:
            a = big(0) - D
        s = str(a)
        if scale > 0:
            pad = scale + 1 - len(s)
            if pad > 0:
                s = "0" * pad + s
            k = len(s) - scale
            s = s[:k] + "." + s[k:]
        if neg:
            s = "-" + s
        return s

def decode(data: list[int]) -> str:
    d = Dec(data)
    v = d.value(0, "")
    if d.pos < len(data):
        fail(f"error at byte {d.pos}: trailing bytes")
    return v + "\nok values=" + str(d.nvals) + " depth=" + str(d.maxd) + " sum=" + str(d.total)

def main():
    lines = read_lines()
    n = int(lines[0].strip())
    for k in range(1, n + 1):
        print(f"message {k}:")
        line = ""
        if k < len(lines):
            line = lines[k].strip()
        data = to_bytes(line)
        try:
            print(decode(data))
        except e:
            print(e)
```