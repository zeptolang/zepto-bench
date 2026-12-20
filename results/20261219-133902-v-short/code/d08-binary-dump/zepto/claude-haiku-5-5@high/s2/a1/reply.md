```zepto
# Binary message dump: decodes a CBOR-like format and prints it as indented text.

struct Ent {
    num: big
    txt: str
    kp: str
    val: str
}

struct Dec {
    data: [int]
    pos: int
    errpos: int
    nvals: int
    maxdepth: int
    total: big
    strs: [str]
    lastbig: big
    lasttxt: str

    fn getbyte(self) -> int {
        if self.pos >= len(self.data) {
            self.errpos = len(self.data)
            fail("truncated")
        }
        let b = self.data[self.pos]
        self.pos += 1
        return b
    }

    fn fixed(self, n: int) -> big {
        let v: big = 0
        for i in range(n) {
            v = v * 256 + self.getbyte()
        }
        return v
    }

    fn varint(self) -> big {
        let first = self.pos
        let v: big = 0
        let mul: big = 1
        let last = 0
        let cnt = 0
        while true {
            let b = self.getbyte()
            v = v + (b % 128) * mul
            mul = mul * 128
            cnt += 1
            last = b
            if b < 128 { break }
        }
        if cnt > 1 and last == 0 {
            self.errpos = first
            fail("overlong varint")
        }
        return v
    }

    fn arg(self, info: int) -> big {
        if info < 28 { return info }
        if info == 28 { return self.fixed(1) }
        if info == 29 { return self.fixed(2) }
        if info == 30 { return self.fixed(8) }
        return self.varint()
    }

    fn avail(self, a: big) -> int {
        if a > len(self.data) - self.pos {
            self.errpos = len(self.data)
            fail("truncated")
        }
        return int(a)
    }

    fn value(self, depth: int, indent: int) -> str {
        let start = self.pos
        let tag = self.getbyte()
        self.nvals += 1
        return self.item(tag, start, depth, indent)
    }

    fn item(self, tag: int, start: int, depth: int, indent: int) -> str {
        let t = tag // 32
        let info = tag % 32
        if t == 7 {
            if info == 0 { return "false" }
            if info == 1 { return "true" }
            if info == 2 { return "null" }
            if info != 3 {
                self.errpos = start
                fail("bad simple value")
            }
            let r = self.varint()
            if r >= len(self.strs) {
                self.errpos = start
                fail("bad reference")
            }
            return self.strs[int(r)]
        }
        if t == 0 {
            let a = self.arg(info)
            self.total += a
            self.lastbig = a
            return str(a)
        }
        if t == 1 {
            let a = self.arg(info)
            let v: big = -1 - a
            self.total += v
            self.lastbig = v
            return str(v)
        }
        if t == 2 {
            let a = self.arg(info)
            let k = self.avail(a)
            let hx = ""
            for i in range(k) {
                let b = self.data[self.pos + i]
                hx += hexdig(b // 16) + hexdig(b % 16)
            }
            self.pos += k
            let r = "<" + hx + ">"
            self.strs.append(r)
            return r
        }
        if t == 3 {
            let a = self.arg(info)
            let k = self.avail(a)
            for i in range(k) {
                let b = self.data[self.pos + i]
                if b < 32 or b > 126 {
                    self.errpos = self.pos + i
                    fail("bad text")
                }
            }
            let raw = ""
            let esc = ""
            for i in range(k) {
                let b = self.data[self.pos + i]
                raw += chr(b)
                if b == 34 or b == 92 { esc += "\\" }
                esc += chr(b)
            }
            self.pos += k
            self.lasttxt = raw
            let r = "\"" + esc + "\""
            self.strs.append(r)
            return r
        }
        if t == 4 {
            let nd = depth + 1
            if nd > 64 {
                self.errpos = start
                fail("too deep")
            }
            if nd > self.maxdepth { self.maxdepth = nd }
            let a = self.arg(info)
            if a == 0 { return "[]" }
            let n = capcount(a)
            let s = "[\n"
            for k in range(n) {
                let e = self.value(nd, indent + 2)
                s += spaces(indent + 2) + e + "\n"
            }
            return s + spaces(indent) + "]"
        }
        if t == 5 {
            let nd = depth + 1
            if nd > 64 {
                self.errpos = start
                fail("too deep")
            }
            if nd > self.maxdepth { self.maxdepth = nd }
            let a = self.arg(info)
            if a == 0 { return "{}" }
            let n = capcount(a)
            let ints: [Ent] = []
            let texts: [Ent] = []
            let seen: {str: bool} = {}
            for k in range(n) {
                let kstart = self.pos
                let ktag = self.getbyte()
                let kt = ktag // 32
                if kt != 0 and kt != 1 and kt != 3 {
                    self.errpos = kstart
                    fail("bad key")
                }
                self.nvals += 1
                let kp = self.item(ktag, kstart, nd, indent + 2)
                let kb: big = self.lastbig
                let kx = self.lasttxt
                let canon = ""
                if kt == 3 {
                    canon = "T" + kx
                } else {
                    canon = "I" + str(kb)
                }
                if canon in seen {
                    self.errpos = kstart
                    fail("duplicate key")
                }
                seen[canon] = true
                let v = self.value(nd, indent + 2)
                if kt == 3 {
                    texts.append(Ent(0, kx, kp, v))
                } else {
                    ints.append(Ent(kb, "", kp, v))
                }
            }
            ints.sort(key=x => x.num)
            texts.sort(key=x => x.txt)
            let s = "{\n"
            for x in ints {
                s += spaces(indent + 2) + x.kp + ": " + x.val + "\n"
            }
            for x in texts {
                s += spaces(indent + 2) + x.kp + ": " + x.val + "\n"
            }
            return s + spaces(indent) + "}"
        }
        if t == 6 {
            let a = self.arg(info)
            if a > 1000 {
                self.errpos = start
                fail("bad scale")
            }
            let sc = int(a)
            let dstart = self.pos
            let dtag = self.getbyte()
            let dt = dtag // 32
            if dt != 0 and dt != 1 {
                self.errpos = dstart
                fail("bad digits")
            }
            let da = self.arg(dtag % 32)
            let mag: big = da
            let neg = false
            if dt == 1 {
                neg = true
                mag = da + 1
            }
            return render_dec(mag, neg, sc)
        }
        return ""
    }
}

fn capcount(a: big) -> int {
    if a > 1000000000000 { return 1000000000000 }
    return int(a)
}

fn hexdig(v: int) -> str {
    if v < 10 { return chr(48 + v) }
    return chr(87 + v)
}

fn hexval(c: int) -> int {
    if c >= 48 and c <= 57 { return c - 48 }
    if c >= 97 { return c - 87 }
    return c - 55
}

fn hexbytes(s: str) -> [int] {
    let bs = s.bytes()
    let out: [int] = []
    let i = 0
    while i + 1 < len(bs) {
        out.append(hexval(bs[i]) * 16 + hexval(bs[i + 1]))
        i += 2
    }
    return out
}

fn spaces(k: int) -> str {
    return " " * k
}

fn render_dec(mag: big, neg: bool, sc: int) -> str {
    let m = str(mag)
    let sign = ""
    if neg { sign = "-" }
    if sc == 0 { return sign + m }
    while len(m) < sc + 1 {
        m = "0" + m
    }
    let ip = m[0 : len(m) - sc]
    let fp = m[len(m) - sc : len(m)]
    return sign + ip + "." + fp
}

fn main() {
    let lines = read_lines()
    let n = int(lines[0].strip())
    for k in range(n) {
        let line = ""
        if k + 1 < len(lines) {
            line = lines[k + 1].strip()
        }
        let data = hexbytes(line)
        let d = Dec(data, 0, 0, 0, 0, 0, [], 0, "")
        print(f"message {k + 1}:")
        try {
            let out = d.value(0, 0)
            if d.pos < len(data) {
                d.errpos = d.pos
                fail("trailing bytes")
            }
            print(out)
            print(f"ok values={d.nvals} depth={d.maxdepth} sum={str(d.total)}")
        } catch e {
            print(f"error at byte {d.errpos}: {e}")
        }
    }
}
```