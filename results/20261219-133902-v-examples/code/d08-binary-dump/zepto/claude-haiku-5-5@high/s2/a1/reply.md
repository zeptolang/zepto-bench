```zepto
# Binary message dump: decode a compact binary format and print it as indented text.

struct Dec {
    data: [int]
    pos: int = 0
    strs: [str] = []
    values: int = 0
    maxdepth: int = 0
    total: big = 0
    errpos: int = 0

    fn err(self, p: int, msg: str) {
        self.errpos = p
        fail(msg)
    }

    fn take(self) -> int {
        if self.pos >= len(self.data) {
            self.err(len(self.data), "truncated")
        }
        let b = self.data[self.pos]
        self.pos += 1
        return b
    }

    fn uint_be(self, k: int) -> big {
        let v: big = 0
        for _ in range(k) {
            let b = self.take()
            v = v * 256 + b
        }
        return v
    }

    fn varint(self) -> big {
        let p = self.pos
        let v: big = 0
        let mul: big = 1
        let count = 0
        while true {
            let b = self.take()
            count += 1
            v = v + (b % 128) * mul
            if b < 128 {
                if count > 1 and b == 0 {
                    self.err(p, "overlong varint")
                }
                return v
            }
            mul = mul * 128
        }
        return v
    }

    fn argument(self, info: int) -> big {
        if info <= 27 {
            let r: big = info
            return r
        }
        if info == 28 {
            return self.uint_be(1)
        }
        if info == 29 {
            return self.uint_be(2)
        }
        if info == 30 {
            return self.uint_be(8)
        }
        return self.varint()
    }

    fn take_n(self, n: big) -> [int] {
        let left: big = len(self.data) - self.pos
        if n > left {
            self.err(len(self.data), "truncated")
        }
        let k = int(n)
        let out: [int] = []
        for i in range(k) {
            out.append(self.data[self.pos + i])
        }
        self.pos += k
        return out
    }

    fn text_bytes(self, info: int) -> [int] {
        let n = self.argument(info)
        let start = self.pos
        let bs = self.take_n(n)
        for i in range(len(bs)) {
            let b = bs[i]
            if b < 32 or b > 126 {
                self.err(start + i, "bad text")
            }
        }
        return bs
    }

    fn message(self) -> str {
        let s = self.value(0)
        if self.pos < len(self.data) {
            self.err(self.pos, "trailing bytes")
        }
        return s
    }

    fn value(self, pd: int) -> str {
        let q = self.pos
        let t = self.take()
        return self.body(t, q, pd)
    }

    fn body(self, t: int, q: int, pd: int) -> str {
        let typ = t // 32
        let info = t % 32
        self.values += 1
        if typ == 0 {
            let a = self.argument(info)
            self.total += a
            return str(a)
        }
        if typ == 1 {
            let a = self.argument(info)
            let v: big = -1 - a
            self.total += v
            return str(v)
        }
        if typ == 2 {
            let r = hex_render(self.take_n(self.argument(info)))
            self.strs.append(r)
            return r
        }
        if typ == 3 {
            let r = text_render(self.text_bytes(info))
            self.strs.append(r)
            return r
        }
        if typ == 4 {
            let depth = pd + 1
            if depth > 64 {
                self.err(q, "too deep")
            }
            if depth > self.maxdepth {
                self.maxdepth = depth
            }
            let a = self.argument(info)
            if a == 0 {
                return "[]"
            }
            let s = "["
            let i: big = 0
            while i < a {
                let item = self.value(depth)
                s += "\n" + " " * (2 * depth) + item
                i += 1
            }
            return s + "\n" + " " * (2 * pd) + "]"
        }
        if typ == 5 {
            let depth = pd + 1
            if depth > 64 {
                self.err(q, "too deep")
            }
            if depth > self.maxdepth {
                self.maxdepth = depth
            }
            let a = self.argument(info)
            if a == 0 {
                return "{}"
            }
            let seen: {str} = set()
            let ints: [(big, str)] = []
            let texts: [(str, str)] = []
            let i: big = 0
            while i < a {
                let q2 = self.pos
                let t2 = self.take()
                let kt = t2 // 32
                if kt != 0 and kt != 1 and kt != 3 {
                    self.err(q2, "bad key")
                }
                self.values += 1
                if kt == 3 {
                    let bs = self.text_bytes(t2 % 32)
                    let kr = text_render(bs)
                    self.strs.append(kr)
                    if kr in seen {
                        self.err(q2, "duplicate key")
                    }
                    seen.add(kr)
                    let raw = raw_of(bs)
                    let vs = self.value(depth)
                    let entry = " " * (2 * depth) + kr + ": " + vs
                    texts.append((raw, entry))
                } else {
                    let a2 = self.argument(t2 % 32)
                    let v: big = a2 if kt == 0 else -1 - a2
                    self.total += v
                    let kr = str(v)
                    if kr in seen {
                        self.err(q2, "duplicate key")
                    }
                    seen.add(kr)
                    let vs = self.value(depth)
                    let entry = " " * (2 * depth) + kr + ": " + vs
                    ints.append((v, entry))
                }
                i += 1
            }
            ints.sort(key=p => p[0])
            texts.sort(key=p => p[0])
            let parts: [str] = []
            for p in ints {
                parts.append(p[1])
            }
            for p in texts {
                parts.append(p[1])
            }
            return "{\n" + "\n".join(parts) + "\n" + " " * (2 * pd) + "}"
        }
        if typ == 6 {
            let a = self.argument(info)
            if a > 1000 {
                self.err(q, "bad scale")
            }
            let q2 = self.pos
            let t2 = self.take()
            let dt = t2 // 32
            if dt != 0 and dt != 1 {
                self.err(q2, "bad digits")
            }
            let d0 = self.argument(t2 % 32)
            let dv: big = d0 if dt == 0 else -1 - d0
            return decimal_text(dv, int(a))
        }
        # typ == 7
        if info == 0 {
            return "false"
        }
        if info == 1 {
            return "true"
        }
        if info == 2 {
            return "null"
        }
        if info == 3 {
            let r = self.varint()
            let nstr: big = len(self.strs)
            if r >= nstr {
                self.err(q, "bad reference")
            }
            return self.strs[int(r)]
        }
        self.err(q, "bad simple value")
        return ""
    }
}

fn hexv(c: int) -> int {
    if c >= 97 {
        return c - 87
    }
    if c >= 65 {
        return c - 55
    }
    return c - 48
}

fn hex_bytes(s: str) -> [int] {
    let bs = s.bytes()
    let out: [int] = []
    let i = 0
    while i + 1 < len(bs) {
        out.append(hexv(bs[i]) * 16 + hexv(bs[i + 1]))
        i += 2
    }
    return out
}

fn hex_render(bs: [int]) -> str {
    let digits = "0123456789abcdef"
    let out = "<"
    for b in bs {
        out += digits[b // 16] + digits[b % 16]
    }
    return out + ">"
}

fn text_render(bs: [int]) -> str {
    let out = "\""
    for b in bs {
        if b == 34 or b == 92 {
            out += "\\"
        }
        out += chr(b)
    }
    return out + "\""
}

fn raw_of(bs: [int]) -> str {
    let out = ""
    for b in bs {
        out += chr(b)
    }
    return out
}

fn decimal_text(dv: big, k: int) -> str {
    let s = str(dv)
    let neg = s[0:1] == "-"
    let mag = s
    if neg {
        mag = s[1:len(s)]
    }
    if len(mag) <= k {
        mag = "0" * (k + 1 - len(mag)) + mag
    }
    let text = mag
    if k > 0 {
        text = mag[0:len(mag) - k] + "." + mag[len(mag) - k:len(mag)]
    }
    if neg {
        return "-" + text
    }
    return text
}

fn main() {
    let lines = read_lines()
    let n = int(lines[0].strip())
    for k in range(n) {
        let line = ""
        if k + 1 < len(lines) {
            line = lines[k + 1].strip()
        }
        print(f"message {k + 1}:")
        let d = Dec(hex_bytes(line))
        try {
            let s = d.message()
            print(s)
            print(f"ok values={d.values} depth={d.maxdepth} sum={d.total}")
        } catch e {
            print(f"error at byte {d.errpos}: {e}")
        }
    }
}
```