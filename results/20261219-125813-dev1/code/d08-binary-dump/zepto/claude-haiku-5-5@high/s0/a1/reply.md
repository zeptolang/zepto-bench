```zepto
struct Parser {
    bs: [int]
    n: int
    pos: int
    strs: [str]
    count: int
    maxd: int
    total: big
    epos: int
    emsg: str

    fn fail_at(self, p: int, msg: str) {
        self.epos = p
        self.emsg = msg
        fail(msg)
    }

    fn read_fixed(self, k: int) -> big {
        if self.pos + k > self.n { self.fail_at(self.n, "truncated") }
        let v = big(0)
        for i in range(k) {
            v = v * 256 + self.bs[self.pos]
            self.pos = self.pos + 1
        }
        return v
    }

    fn parse_varint(self) -> big {
        let start = self.pos
        let v = big(0)
        let shift = big(1)
        let b = 128
        while b >= 128 {
            if self.pos >= self.n { self.fail_at(self.n, "truncated") }
            b = self.bs[self.pos]
            self.pos = self.pos + 1
            v = v + big(b & 127) * shift
            shift = shift * 128
        }
        if self.pos - start > 1 and b == 0 { self.fail_at(start, "overlong varint") }
        return v
    }

    fn parse_arg(self, info: int) -> big {
        if info <= 27 { return big(info) }
        if info == 28 { return self.read_fixed(1) }
        if info == 29 { return self.read_fixed(2) }
        if info == 30 { return self.read_fixed(8) }
        return self.parse_varint()
    }

    fn take_bytes(self, a: big) -> int {
        let rem = self.n - self.pos
        if a > big(rem) { self.fail_at(self.n, "truncated") }
        let s = self.pos
        self.pos = self.pos + int(a)
        return s
    }

    fn hex_of(self, s: int, e: int) -> str {
        let hx = "0123456789abcdef"
        let parts: [str] = []
        for i in range(s, e) {
            let b = self.bs[i]
            parts.append(hx[b // 16])
            parts.append(hx[b % 16])
        }
        return "<" + "".join(parts) + ">"
    }

    fn raw_text(self, s: int, e: int) -> str {
        let parts: [str] = []
        for i in range(s, e) {
            let c = self.bs[i]
            if c < 32 or c > 126 { self.fail_at(i, "bad text") }
            parts.append(chr(c))
        }
        return "".join(parts)
    }

    fn parse_key(self, seen: {str}) -> (int, big, str) {
        if self.pos >= self.n { self.fail_at(self.n, "truncated") }
        let tagpos = self.pos
        let tag = self.bs[self.pos]
        self.pos = self.pos + 1
        let t = tag >> 5
        let info = tag & 31
        self.count = self.count + 1
        if t != 0 and t != 1 and t != 3 { self.fail_at(tagpos, "bad key") }
        let a = self.parse_arg(info)
        if t == 3 {
            let s = self.take_bytes(a)
            let raw = self.raw_text(s, self.pos)
            let canon = "t" + raw
            if canon in seen { self.fail_at(tagpos, "duplicate key") }
            seen.add(canon)
            self.strs.append(quote(raw))
            return (1, big(0), raw)
        }
        let v = big(0)
        if t == 0 {
            v = a
        } else {
            v = big(-1) - a
        }
        self.total = self.total + v
        let canon2 = "i" + str(v)
        if canon2 in seen { self.fail_at(tagpos, "duplicate key") }
        seen.add(canon2)
        return (0, v, "")
    }

    fn parse_value(self, ind: int, pd: int) -> str {
        if self.pos >= self.n { self.fail_at(self.n, "truncated") }
        let tagpos = self.pos
        let tag = self.bs[self.pos]
        self.pos = self.pos + 1
        let t = tag >> 5
        let info = tag & 31
        self.count = self.count + 1
        if t == 4 or t == 5 {
            if pd + 1 > 64 { self.fail_at(tagpos, "too deep") }
        }
        if t == 7 {
            if info == 0 { return "false" }
            if info == 1 { return "true" }
            if info == 2 { return "null" }
            if info == 3 {
                let r = self.parse_varint()
                if big(len(self.strs)) <= r { self.fail_at(tagpos, "bad reference") }
                return self.strs[int(r)]
            }
            self.fail_at(tagpos, "bad simple value")
            return ""
        }
        if t == 6 {
            let a = self.parse_arg(info)
            if a > big(1000) { self.fail_at(tagpos, "bad scale") }
            let dpos = self.pos
            if self.pos >= self.n { self.fail_at(self.n, "truncated") }
            let dtag = self.bs[self.pos]
            self.pos = self.pos + 1
            let dt = dtag >> 5
            if dt != 0 and dt != 1 { self.fail_at(dpos, "bad digits") }
            let da = self.parse_arg(dtag & 31)
            let dv = big(0)
            if dt == 0 {
                dv = da
            } else {
                dv = big(-1) - da
            }
            return decimal(dv, int(a))
        }
        let a = self.parse_arg(info)
        if t == 0 {
            self.total = self.total + a
            return str(a)
        }
        if t == 1 {
            let v = big(-1) - a
            self.total = self.total + v
            return str(v)
        }
        if t == 2 {
            let s = self.take_bytes(a)
            let h = self.hex_of(s, self.pos)
            self.strs.append(h)
            return h
        }
        if t == 3 {
            let s = self.take_bytes(a)
            let q = quote(self.raw_text(s, self.pos))
            self.strs.append(q)
            return q
        }
        let d = pd + 1
        if d > self.maxd { self.maxd = d }
        if t == 4 {
            if a == big(0) { return "[]" }
            let pad = " " * (ind + 2)
            let items: [str] = []
            let k = big(0)
            while k < a {
                items.append(pad + self.parse_value(ind + 2, d))
                k = k + 1
            }
            return "[\n" + "\n".join(items) + "\n" + (" " * ind) + "]"
        }
        # t == 5: map
        if a == big(0) { return "{}" }
        let seen: {str} = set()
        let ints: [(big, str)] = []
        let texts: [(str, str)] = []
        let pad = " " * (ind + 2)
        let k = big(0)
        while k < a {
            let kk = self.parse_key(seen)
            let vt = self.parse_value(ind + 2, d)
            if kk.0 == 0 {
                ints.append((kk.1, pad + str(kk.1) + ": " + vt))
            } else {
                texts.append((kk.2, pad + quote(kk.2) + ": " + vt))
            }
            k = k + 1
        }
        let si = sorted(ints, key=q => q.0)
        let st = sorted(texts, key=q => q.0)
        let lines: [str] = []
        for q in si { lines.append(q.1) }
        for q in st { lines.append(q.1) }
        return "{\n" + "\n".join(lines) + "\n" + (" " * ind) + "}"
    }

    fn parse_message(self) -> str {
        let v = self.parse_value(0, 0)
        if self.pos < self.n { self.fail_at(self.pos, "trailing bytes") }
        return v
    }
}

fn quote(raw: str) -> str {
    let parts: [str] = []
    for ch in raw {
        if ch == "\"" or ch == "\\" { parts.append("\\") }
        parts.append(ch)
    }
    return "\"" + "".join(parts) + "\""
}

fn decimal(d: big, sc: int) -> str {
    let neg = d < big(0)
    let mag = d
    if neg { mag = big(0) - d }
    let sign = ""
    if neg { sign = "-" }
    let s = str(mag)
    if sc == 0 { return sign + s }
    while len(s) < sc + 1 { s = "0" + s }
    let cut = len(s) - sc
    return sign + s[0:cut] + "." + s[cut:len(s)]
}

fn to_bytes(h: str) -> [int] {
    let bs: [int] = []
    let i = 0
    while i + 1 < len(h) {
        bs.append(int(h[i:i + 2], 16))
        i = i + 2
    }
    return bs
}

fn main() {
    let lines = read_lines()
    let n = int(lines[0].strip())
    for k in range(1, n + 1) {
        let hex = ""
        if k < len(lines) { hex = lines[k].strip() }
        let bs = to_bytes(hex)
        let p = Parser(bs, len(bs), 0, [], 0, 0, big(0), 0, "")
        let ok = true
        let res = ""
        try {
            res = p.parse_message()
        } catch e {
            ok = false
        }
        print("message " + str(k) + ":")
        if ok {
            print(res)
            print("ok values=" + str(p.count) + " depth=" + str(p.maxd) + " sum=" + str(p.total))
        } else {
            print("error at byte " + str(p.epos) + ": " + p.emsg)
        }
    }
}
```