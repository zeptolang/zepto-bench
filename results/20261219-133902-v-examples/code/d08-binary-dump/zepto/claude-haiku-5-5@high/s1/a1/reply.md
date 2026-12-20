```zepto
enum Val {
    VInt(n: big)
    VBytes(h: str)
    VText(s: str)
    VBool(b: bool)
    VNull
    VDec(d: big, sc: int)
    VList(items: [Val])
    VMap(ik: [IEnt], tk: [TEnt])
}

struct IEnt { k: big, v: Val }
struct TEnt { k: str, v: Val }

let HEX = "0123456789abcdef"

fn fail_at(p: int, msg: str) {
    fail(str(p) + "|" + msg)
}

fn keystr(v: Val) -> str {
    return match v {
        VInt(n) => "i" + str(n)
        VText(s) => "t" + s
        _ => ""
    }
}

struct Dec {
    data: [int]
    pos: int = 0
    strs: [Val] = []
    values: int = 0
    sum: big = 0
    maxdepth: int = 0

    fn truncated(self) {
        fail_at(len(self.data), "truncated")
    }

    fn take(self) -> int {
        if self.pos >= len(self.data) { self.truncated() }
        let b = self.data[self.pos]
        self.pos += 1
        return b
    }

    fn varint(self) -> big {
        let start = self.pos
        let v: big = 0
        let p: big = 1
        let nb = 0
        let last = 0
        while true {
            let b = self.take()
            nb += 1
            v = v + (b % 128) * p
            p = p * 128
            last = b
            if b < 128 { break }
        }
        if nb > 1 and last == 0 { fail_at(start, "overlong varint") }
        return v
    }

    fn uint(self, k: int) -> big {
        let v: big = 0
        for i in range(k) {
            v = v * 256 + self.take()
        }
        return v
    }

    fn argument(self, info: int) -> big {
        if info < 28 {
            let r: big = info
            return r
        }
        if info == 28 { return self.uint(1) }
        if info == 29 { return self.uint(2) }
        if info == 30 { return self.uint(8) }
        return self.varint()
    }

    fn read_value(self, depth: int) -> Val {
        let tp = self.pos
        let tag = self.take()
        let t = tag // 32
        let info = tag % 32
        self.values += 1
        if t == 0 {
            let a = self.argument(info)
            self.sum += a
            return VInt(a)
        }
        if t == 1 {
            let a = self.argument(info)
            let n = -1 - a
            self.sum += n
            return VInt(n)
        }
        if t == 2 or t == 3 {
            let a = self.argument(info)
            if a > len(self.data) - self.pos { self.truncated() }
            let cnt = int(a)
            let s = ""
            for k in range(cnt) {
                let b = self.data[self.pos]
                if t == 3 and (b < 32 or b > 126) { fail_at(self.pos, "bad text") }
                self.pos += 1
                if t == 2 {
                    s += HEX[b // 16] + HEX[b % 16]
                } else {
                    s += chr(b)
                }
            }
            if t == 2 {
                self.strs.append(VBytes(s))
                return VBytes(s)
            }
            self.strs.append(VText(s))
            return VText(s)
        }
        if t == 4 or t == 5 {
            let d = depth + 1
            if d > 64 { fail_at(tp, "too deep") }
            if d > self.maxdepth { self.maxdepth = d }
            let a = self.argument(info)
            if t == 4 {
                let items: [Val] = []
                let j: big = 0
                while j < a {
                    items.append(self.read_value(d))
                    j += 1
                }
                return VList(items)
            }
            let ik: [IEnt] = []
            let tk: [TEnt] = []
            let seen: {str} = set()
            let m: big = 0
            while m < a {
                let kp = self.pos
                if self.pos >= len(self.data) { self.truncated() }
                let kt = self.data[self.pos] // 32
                if kt != 0 and kt != 1 and kt != 3 { fail_at(kp, "bad key") }
                let kv = self.read_value(d)
                let ks = keystr(kv)
                if ks in seen { fail_at(kp, "duplicate key") }
                seen.add(ks)
                let vv = self.read_value(d)
                match kv {
                    VInt(n) => { ik.append(IEnt(n, vv)) }
                    VText(s) => { tk.append(TEnt(s, vv)) }
                    _ => { }
                }
                m += 1
            }
            return VMap(ik, tk)
        }
        if t == 6 {
            let a = self.argument(info)
            if a > 1000 { fail_at(tp, "bad scale") }
            let dp = self.pos
            if self.pos >= len(self.data) { self.truncated() }
            let dt = self.data[self.pos] // 32
            if dt != 0 and dt != 1 { fail_at(dp, "bad digits") }
            let dinfo = self.data[self.pos] % 32
            self.pos += 1
            let dd = self.argument(dinfo)
            if dt == 1 { dd = -1 - dd }
            return VDec(dd, int(a))
        }
        # type 7
        if info == 0 { return VBool(false) }
        if info == 1 { return VBool(true) }
        if info == 2 { return VNull }
        if info == 3 {
            let r = self.varint()
            if r >= len(self.strs) { fail_at(tp, "bad reference") }
            return self.strs[int(r)]
        }
        fail_at(tp, "bad simple value")
        return VNull
    }
}

fn quote(s: str) -> str {
    let out = chr(34)
    for c in s {
        if c == chr(34) or c == chr(92) { out += chr(92) }
        out += c
    }
    return out + chr(34)
}

fn decstr(d: big, sc: int) -> str {
    if sc == 0 { return str(d) }
    let neg = d < 0
    let mag = d
    if neg { mag = -d }
    let s = str(mag)
    while len(s) < sc + 1 { s = "0" + s }
    let ip = s[0:len(s) - sc]
    let fp = s[len(s) - sc:len(s)]
    let sign = "-" if neg else ""
    return sign + ip + "." + fp
}

fn render_list(items: [Val], ind: int) -> str {
    if len(items) == 0 { return "[]" }
    let sp = " " * (ind + 2)
    let out = "[\n"
    for it in items {
        out += sp + render(it, ind + 2) + "\n"
    }
    return out + (" " * ind) + "]"
}

fn render_map(ik: [IEnt], tk: [TEnt], ind: int) -> str {
    if len(ik) + len(tk) == 0 { return "{}" }
    ik.sort(key=e => e.k)
    tk.sort(key=e => e.k)
    let sp = " " * (ind + 2)
    let out = "{\n"
    for e in ik {
        out += sp + str(e.k) + ": " + render(e.v, ind + 2) + "\n"
    }
    for e in tk {
        out += sp + quote(e.k) + ": " + render(e.v, ind + 2) + "\n"
    }
    return out + (" " * ind) + "}"
}

fn render(v: Val, ind: int) -> str {
    return match v {
        VInt(n) => str(n)
        VBytes(h) => "<" + h + ">"
        VText(s) => quote(s)
        VBool(b) => ("true" if b else "false")
        VNull => "null"
        VDec(d, sc) => decstr(d, sc)
        VList(items) => render_list(items, ind)
        VMap(ik, tk) => render_map(ik, tk, ind)
    }
}

fn hexval(c: str) -> int {
    let o = ord(c)
    if o >= 48 and o <= 57 { return o - 48 }
    if o >= 97 { return o - 87 }
    return o - 55
}

fn decode(data: [int]) -> str {
    let d = Dec(data)
    let res = ""
    try {
        let v = d.read_value(0)
        if d.pos < len(data) { fail_at(d.pos, "trailing bytes") }
        res = render(v, 0) + "\n" + "ok values=" + str(d.values) + " depth=" + str(d.maxdepth) + " sum=" + str(d.sum)
    } catch e {
        let parts = e.split("|")
        if len(parts) < 2 {
            res = "error at byte " + str(len(data)) + ": truncated"
        } else {
            res = "error at byte " + parts[0] + ": " + parts[1]
        }
    }
    return res
}

fn main() {
    let lines = read_lines()
    let n = int(lines[0].strip())
    for k in range(n) {
        let line = ""
        if k + 1 < len(lines) { line = lines[k + 1].strip() }
        let data: [int] = []
        let i = 0
        while i + 1 < len(line) {
            data.append(hexval(line[i]) * 16 + hexval(line[i + 1]))
            i += 2
        }
        print("message " + str(k + 1) + ":")
        print(decode(data))
    }
}
```