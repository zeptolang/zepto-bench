```zepto
# Binary message dump: decodes a compact binary format and prints values as indented text.

HEX = "0123456789abcdef"

def hexd(o: int) -> int:
    if o <= 57:
        return o - 48
    if o >= 97:
        return o - 87
    return o - 55

def parse_hex(line: str) -> list[int]:
    out: list[int] = []
    i = 0
    while i + 1 < len(line):
        out.append(hexd(ord(line[i])) * 16 + hexd(ord(line[i + 1])))
        i += 2
    return out

def dec_text(D: big, scale: int) -> str:
    neg = D < 0
    m: big = D
    if neg:
        m = -D
    s = f"{m}"
    body = s
    if scale > 0:
        while len(s) < scale + 1:
            s = "0" + s
        cut = len(s) - scale
        body = s[:cut] + "." + s[cut:]
    if neg:
        body = "-" + body
    return body

class Dec:
    data: list[int]
    pos: int = 0
    strs: list[str] = []
    count: int = 0
    total: big = 0
    maxd: int = 0
    lastraw: str = ""
    lastnum: big = 0

    def rd_byte(self) -> int:
        if self.pos >= len(self.data):
            fail(f"{len(self.data)}|truncated")
        b = self.data[self.pos]
        self.pos += 1
        return b

    def uint(self, k: int) -> big:
        v: big = 0
        for i in range(k):
            v = v * 256 + self.rd_byte()
        return v

    def varint(self) -> big:
        start = self.pos
        v: big = 0
        mult: big = 1
        last = 0
        more = True
        while more:
            b = self.rd_byte()
            v = v + (b % 128) * mult
            mult = mult * 128
            last = b
            more = b >= 128
        if self.pos - start > 1 and last == 0:
            fail(f"{start}|overlong varint")
        return v

    def arg(self, info: int) -> big:
        x: big = 0
        if info < 28:
            x = info
            return x
        if info == 28:
            return self.uint(1)
        if info == 29:
            return self.uint(2)
        if info == 30:
            return self.uint(8)
        return self.varint()

    def value(self, d: int, ind: int) -> str:
        tagpos = self.pos
        tag = self.rd_byte()
        typ = tag // 32
        info = tag % 32
        self.count += 1
        if typ == 0:
            a = self.arg(info)
            self.total += a
            self.lastnum = a
            return f"{a}"
        if typ == 1:
            a = self.arg(info)
            v = -1 - a
            self.total += v
            self.lastnum = v
            return f"{v}"
        if typ == 2 or typ == 3:
            a = self.arg(info)
            left = len(self.data) - self.pos
            if a > left:
                fail(f"{len(self.data)}|truncated")
            n = int(a)
            start = self.pos
            self.pos += n
            if typ == 2:
                hx = ""
                for i in range(n):
                    b = self.data[start + i]
                    hx += HEX[b // 16] + HEX[b % 16]
                r = "<" + hx + ">"
                self.strs.append(r)
                return r
            raw = ""
            esc = ""
            for i in range(n):
                b = self.data[start + i]
                if b < 32 or b > 126:
                    fail(f"{start + i}|bad text")
                ch = chr(b)
                raw += ch
                if b == 34 or b == 92:
                    esc += "\\"
                esc += ch
            r = "\"" + esc + "\""
            self.strs.append(r)
            self.lastraw = raw
            return r
        if typ == 4 or typ == 5:
            if d > 64:
                fail(f"{tagpos}|too deep")
            if d > self.maxd:
                self.maxd = d
            a = self.arg(info)
            if typ == 4:
                body = ""
                cnt: big = 0
                while cnt < a:
                    body += " " * (ind + 2) + self.value(d + 1, ind + 2) + "\n"
                    cnt += 1
                if body == "":
                    return "[]"
                return "[\n" + body + " " * ind + "]"
            ints: list[tuple[big, str]] = []
            texts: list[tuple[str, str]] = []
            seen: dict[str, bool] = {}
            mcnt: big = 0
            kt: int = -1
            kp: int = 0
            kr: str = ""
            ident: str = ""
            tkey: str = ""
            nkey: big = 0
            while mcnt < a:
                kp = self.pos
                kt = -1
                if self.pos < len(self.data):
                    kt = self.data[self.pos] // 32
                    if kt != 0 and kt != 1 and kt != 3:
                        fail(f"{kp}|bad key")
                kr = self.value(d + 1, ind + 2)
                if kt == 3:
                    tkey = self.lastraw
                    ident = "t" + tkey
                    nkey = 0
                else:
                    tkey = ""
                    nkey = self.lastnum
                    ident = "i" + kr
                if ident in seen:
                    fail(f"{kp}|duplicate key")
                seen[ident] = True
                vr = self.value(d + 1, ind + 2)
                line = " " * (ind + 2) + kr + ": " + vr
                if kt == 3:
                    texts.append((tkey, line))
                else:
                    ints.append((nkey, line))
                mcnt += 1
            if len(ints) + len(texts) == 0:
                return "{}"
            ints.sort(key=lambda p: p[0])
            texts.sort(key=lambda p: p[0])
            body = ""
            for en in ints:
                body += en[1] + "\n"
            for en in texts:
                body += en[1] + "\n"
            return "{\n" + body + " " * ind + "}"
        if typ == 6:
            a = self.arg(info)
            if a > 1000:
                fail(f"{tagpos}|bad scale")
            scale = int(a)
            dpos = self.pos
            dtag = self.rd_byte()
            dt = dtag // 32
            if dt != 0 and dt != 1:
                fail(f"{dpos}|bad digits")
            da = self.arg(dtag % 32)
            D: big = da
            if dt == 1:
                D = -1 - da
            return dec_text(D, scale)
        # typ == 7
        if info == 0:
            return "false"
        if info == 1:
            return "true"
        if info == 2:
            return "null"
        if info == 3:
            r = self.varint()
            if r >= len(self.strs):
                fail(f"{tagpos}|bad reference")
            return self.strs[int(r)]
        fail(f"{tagpos}|bad simple value")
        return ""

def main():
    lines = read_lines()
    n = int(lines[0].strip())
    for k in range(1, n + 1):
        raw = ""
        if k < len(lines):
            raw = lines[k].strip()
        bs = parse_hex(raw)
        print(f"message {k}:")
        try:
            p = Dec(bs)
            text = p.value(1, 0)
            if p.pos < len(bs):
                fail(f"{p.pos}|trailing bytes")
            print(text)
            print(f"ok values={p.count} depth={p.maxd} sum={p.total}")
        except e:
            parts = e.split("|")
            if len(parts) >= 2:
                print(f"error at byte {parts[0]}: {parts[1]}")
            else:
                print(f"error at byte 0: {e}")

main()
```