```zepto
# Binary message dump: decodes compact binary values and prints them as indented text.

class Node:
    kind: int = 0          # 0 scalar, 1 list, 2 map
    s: str = ""            # rendering of a scalar
    isint: bool = False
    iv: big = 0            # integer value of an integer key
    raw: str = ""          # raw text of a text key
    items: list[Node] = []
    keys: list[Node] = []
    vals: list[Node] = []


def fail_at(p: int, msg: str):
    fail("error at byte " + str(p) + ": " + msg)


def hexchar(d: int) -> str:
    if d < 10:
        return chr(48 + d)
    return chr(87 + d)


class Dec:
    data: list[int] = []
    pos: int = 0
    strs: list[str] = []
    count: int = 0
    total: big = 0
    maxd: int = 0

    def read_byte(self) -> int:
        if self.pos >= len(self.data):
            fail_at(len(self.data), "truncated")
        b = self.data[self.pos]
        self.pos += 1
        return b

    def read_fixed(self, k: int) -> big:
        v: big = 0
        for i in range(k):
            v = v * 256 + self.read_byte()
        return v

    def read_varint(self) -> big:
        start = self.pos
        v: big = 0
        mult: big = 1
        cnt = 0
        b = 0
        more = True
        while more:
            b = self.read_byte()
            v = v + (b % 128) * mult
            mult = mult * 128
            cnt += 1
            more = b >= 128
        if cnt > 1 and b == 0:
            fail_at(start, "overlong varint")
        return v

    def read_arg(self, info: int) -> big:
        if info < 28:
            r: big = info
            return r
        if info == 28:
            return self.read_fixed(1)
        if info == 29:
            return self.read_fixed(2)
        if info == 30:
            return self.read_fixed(8)
        return self.read_varint()

    def read_value(self, pdepth: int) -> Node:
        p = self.pos
        tag = self.read_byte()
        typ = tag // 32
        info = tag % 32
        self.count += 1
        if typ <= 1:
            a = self.read_arg(info)
            x: big = a
            if typ == 1:
                x = -1 - a
            self.total = self.total + x
            return Node(kind=0, s=str(x), isint=True, iv=x)
        if typ == 2 or typ == 3:
            a = self.read_arg(info)
            if a > len(self.data) - self.pos:
                fail_at(len(self.data), "truncated")
            n = int(a)
            start = self.pos
            self.pos += n
            if typ == 2:
                s = "<"
                for i in range(n):
                    b = self.data[start + i]
                    s = s + hexchar(b // 16) + hexchar(b % 16)
                s = s + ">"
                self.strs.append(s)
                return Node(kind=0, s=s)
            for i in range(n):
                c = self.data[start + i]
                if c < 32 or c > 126:
                    fail_at(start + i, "bad text")
            raw = ""
            esc = ""
            for i in range(n):
                c = self.data[start + i]
                raw = raw + chr(c)
                if c == 34 or c == 92:
                    esc = esc + "\\"
                esc = esc + chr(c)
            s = "\"" + esc + "\""
            self.strs.append(s)
            return Node(kind=0, s=s, raw=raw)
        if typ == 4 or typ == 5:
            depth = pdepth + 1
            if depth > 64:
                fail_at(p, "too deep")
            if depth > self.maxd:
                self.maxd = depth
            a = self.read_arg(info)
            cap = len(self.data) + 1
            n = cap
            if a < cap:
                n = int(a)
            if typ == 4:
                items: list[Node] = []
                for i in range(n):
                    items.append(self.read_value(depth))
                return Node(kind=1, items=items)
            keys: list[Node] = []
            vals: list[Node] = []
            seen: set[str] = set()
            for i in range(n):
                if self.pos >= len(self.data):
                    fail_at(len(self.data), "truncated")
                kt = self.data[self.pos] // 32
                kp = self.pos
                if kt != 0 and kt != 1 and kt != 3:
                    fail_at(kp, "bad key")
                k = self.read_value(depth)
                ident = "T" + k.raw
                if k.isint:
                    ident = "I" + str(k.iv)
                if ident in seen:
                    fail_at(kp, "duplicate key")
                seen.add(ident)
                val = self.read_value(depth)
                keys.append(k)
                vals.append(val)
            ints: list[int] = []
            texts: list[int] = []
            for i in range(n):
                if keys[i].isint:
                    ints.append(i)
                else:
                    texts.append(i)
            ints.sort(key=lambda j: keys[j].iv)
            texts.sort(key=lambda j: keys[j].raw)
            skeys: list[Node] = []
            svals: list[Node] = []
            for j in ints:
                skeys.append(keys[j])
                svals.append(vals[j])
            for j in texts:
                skeys.append(keys[j])
                svals.append(vals[j])
            return Node(kind=2, keys=skeys, vals=svals)
        if typ == 6:
            a = self.read_arg(info)
            if a > 1000:
                fail_at(p, "bad scale")
            sc = int(a)
            dp = self.pos
            dt = self.read_byte()
            dtyp = dt // 32
            if dtyp != 0 and dtyp != 1:
                fail_at(dp, "bad digits")
            da = self.read_arg(dt % 32)
            m: big = da
            sign = ""
            if dtyp == 1:
                m = da + 1
                sign = "-"
            ds = str(m)
            s = ""
            if sc == 0:
                s = sign + ds
            else:
                if len(ds) <= sc:
                    ds = "0" * (sc + 1 - len(ds)) + ds
                cut = len(ds) - sc
                s = sign + ds[:cut] + "." + ds[cut:]
            return Node(kind=0, s=s)
        # typ == 7
        if info == 0:
            return Node(kind=0, s="false")
        if info == 1:
            return Node(kind=0, s="true")
        if info == 2:
            return Node(kind=0, s="null")
        if info == 3:
            r = self.read_varint()
            if r >= len(self.strs):
                fail_at(p, "bad reference")
            return Node(kind=0, s=self.strs[int(r)])
        fail_at(p, "bad simple value")
        return Node()


def emit(n: Node, ind: str, prefix: str, out: list[str]):
    if n.kind == 0:
        out.append(ind + prefix + n.s)
    elif n.kind == 1:
        if len(n.items) == 0:
            out.append(ind + prefix + "[]")
        else:
            out.append(ind + prefix + "[")
            for it in n.items:
                emit(it, ind + "  ", "", out)
            out.append(ind + "]")
    else:
        if len(n.keys) == 0:
            out.append(ind + prefix + "{}")
        else:
            out.append(ind + prefix + "{")
            for i in range(len(n.keys)):
                emit(n.vals[i], ind + "  ", n.keys[i].s + ": ", out)
            out.append(ind + "}")


def decode(data: list[int]) -> list[str]:
    d = Dec(data=data)
    root = d.read_value(0)
    if d.pos < len(data):
        fail_at(d.pos, "trailing bytes")
    out: list[str] = []
    emit(root, "", "", out)
    out.append("ok values=" + str(d.count) + " depth=" + str(d.maxd) + " sum=" + str(d.total))
    return out


def hexval(c: int) -> int:
    if c >= 48 and c <= 57:
        return c - 48
    if c >= 97 and c <= 102:
        return c - 87
    if c >= 65 and c <= 70:
        return c - 55
    return -1


def parse_hex(line: str) -> list[int]:
    vals: list[int] = []
    for ch in line:
        v = hexval(ord(ch))
        if v >= 0:
            vals.append(v)
    data: list[int] = []
    i = 0
    while i + 1 < len(vals):
        data.append(vals[i] * 16 + vals[i + 1])
        i += 2
    return data


def main():
    lines = read_lines()
    n = int(lines[0].strip())
    for k in range(1, n + 1):
        line = ""
        if k < len(lines):
            line = lines[k]
        data = parse_hex(line)
        print("message " + str(k) + ":")
        out: list[str] = []
        err = ""
        try:
            out = decode(data)
        except e:
            err = e
        if err != "":
            print(err)
        else:
            for l in out:
                print(l)
```