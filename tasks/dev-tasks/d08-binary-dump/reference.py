import sys


class Bad(Exception):
    pass


class Decoder:
    """Decodes one message into ("int", v), ("str", printed), ("list", [...]), ("map", [...])"""

    def __init__(self, data: bytes):
        self.d = data
        self.p = 0
        self.strings = []
        self.values = 0
        self.depth = 0
        self.sum = 0

    def byte(self):
        if self.p >= len(self.d):
            raise Bad(len(self.d), "truncated")
        self.p += 1
        return self.d[self.p - 1]

    def varint(self):
        start = self.p
        v = shift = 0
        while True:
            b = self.byte()
            v |= (b & 127) << shift
            shift += 7
            if b < 128:
                break
        if b == 0 and self.p - start > 1:
            raise Bad(start, "overlong varint")
        return v

    def argument(self, info):
        if info < 28:
            return info
        if info == 31:
            return self.varint()
        v = 0
        for _ in range({28: 1, 29: 2, 30: 8}[info]):
            v = v * 256 + self.byte()
        return v

    def take(self, n):
        if len(self.d) - self.p < n:
            raise Bad(len(self.d), "truncated")
        self.p += n
        return self.d[self.p - n : self.p]

    def value(self, depth, role="value"):
        """Returns (kind, payload); depth is the depth a list or map here would have."""
        at = self.p
        tag = self.byte()
        typ, info = tag >> 5, tag & 31
        if role == "key" and typ not in (0, 1, 3):
            raise Bad(at, "bad key")
        if role == "digits" and typ > 1:
            raise Bad(at, "bad digits")
        if role != "digits":
            self.values += 1
        if typ in (4, 5) and depth > 64:
            raise Bad(at, "too deep")
        if typ == 7:
            if info < 3:
                return "lit", ("false", "true", "null")[info]
            if info > 3:
                raise Bad(at, "bad simple value")
            r = self.varint()
            if r >= len(self.strings):
                raise Bad(at, "bad reference")
            return "lit", self.strings[r]
        a = self.argument(info)
        if typ <= 1:
            v = a if typ == 0 else -1 - a
            if role != "digits":
                self.sum += v
            return "int", v
        if typ == 2:
            s = "<" + self.take(a).hex() + ">"
            self.strings.append(s)
            return "lit", s
        if typ == 3:
            start = self.p
            raw = self.take(a)
            for i, b in enumerate(raw):
                if not 0x20 <= b <= 0x7E:
                    raise Bad(start + i, "bad text")
            text = raw.decode("ascii")
            s = '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'
            self.strings.append(s)
            return ("text", (text, s)) if role == "key" else ("lit", s)
        if typ == 6:
            if a > 1000:
                raise Bad(at, "bad scale")
            _, v = self.value(0, "digits")
            s = str(abs(v)).rjust(a + 1, "0")
            if a:
                s = s[:-a] + "." + s[-a:]
            return "lit", ("-" if v < 0 else "") + s
        self.depth = max(self.depth, depth)
        items = []
        if typ == 4:
            while a > 0:
                items.append(self.value(depth + 1))
                a -= 1
            return "list", items
        seen = set()
        while a > 0:
            at = self.p
            kind, k = self.value(depth + 1, "key")
            key = (0, k, "") if kind == "int" else (1, 0, k[0])
            if key in seen:
                raise Bad(at, "duplicate key")
            seen.add(key)
            items.append((key, str(k) if kind == "int" else k[1], self.value(depth + 1)))
            a -= 1
        items.sort(key=lambda e: e[0])
        return "map", items


def render(v, indent, prefix, out):
    kind, x = v
    pad = "  " * indent
    if kind not in ("list", "map"):
        out.append(f"{pad}{prefix}{x}")
        return
    o, c = "[]" if kind == "list" else "{}"
    if not x:
        out.append(f"{pad}{prefix}{o}{c}")
        return
    out.append(f"{pad}{prefix}{o}")
    for e in x:
        if kind == "list":
            render(e, indent + 1, "", out)
        else:
            render(e[2], indent + 1, e[1] + ": ", out)
    out.append(pad + c)


def solve(data: str) -> str:
    lines = data.split("\n")
    out = []
    for k in range(1, int(lines[0]) + 1):
        out.append(f"message {k}:")
        dec = Decoder(bytes.fromhex(lines[k]))
        try:
            v = dec.value(1)
            if dec.p < len(dec.d):
                raise Bad(dec.p, "trailing bytes")
            render(v, 0, "", out)
            out.append(f"ok values={dec.values} depth={dec.depth} sum={dec.sum}")
        except Bad as e:
            out.append(f"error at byte {e.args[0]}: {e.args[1]}")
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    sys.stdout.write(solve(sys.stdin.read()))
