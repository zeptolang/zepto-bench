```zepto
# Binary message dump: decodes a CBOR-like binary format and prints it as indented text.

struct Dec {
    bs: [int]
    pos: int
    epos: int
    nvals: int
    maxd: int
    total: big
    strs: [str]
}

struct Ent {
    isint: bool
    kv: big
    kt: str
    kr: str
    vs: str
}

fn hexval(c: int) -> int {
    if c >= 97 { return c - 87 }
    if c >= 65 { return c - 55 }
    return c - 48
}

fn hexbytes(line: str) -> [int] {
    let hb = line.bytes()
    let out: [int] = []
    let i = 0
    while i + 1 < len(hb) {
        out.append(hexval(hb[i]) * 16 + hexval(hb[i + 1]))
        i += 2
    }
    return out
}

fn hexc(v: int) -> int {
    if v < 10 { return 48 + v }
    return 87 + v
}

fn hex2(b: int) -> str {
    return chr(hexc(b // 16)) + chr(hexc(b % 16))
}

fn spaces(n: int) -> str {
    return " " * n
}

fn quote(raw: str) -> str {
    let q = chr(34)
    let bsl = chr(92)
    let out = q
    for b in raw.bytes() {
        if b == 34 { out += bsl }
        if b == 92 { out += bsl }
        out += chr(b)
    }
    return out + q
}

fn need(d: Dec, k: int) {
    if d.pos + k > len(d.bs) {
        d.epos = len(d.bs)
        fail("truncated")
    }
}

fn need_big(d: Dec, a: big) {
    let rem: big = len(d.bs) - d.pos
    if a > rem {
        d.epos = len(d.bs)
        fail("truncated")
    }
}

fn big_bytes(d: Dec, k: int) -> big {
    need(d, k)
    let acc: big = 0
    for i in range(k) {
        acc = acc * 256 + d.bs[d.pos]
        d.pos += 1
    }
    return acc
}

fn read_varint(d: Dec) -> big {
    let start = d.pos
    let acc: big = 0
    let mult: big = 1
    let cnt = 0
    let last = 0
    let more = true
    while more {
        need(d, 1)
        let b = d.bs[d.pos]
        d.pos += 1
        cnt += 1
        acc = acc + (b % 128) * mult
        mult = mult * 128
        last = b
        if b < 128 { more = false }
    }
    if cnt > 1 {
        if last == 0 {
            d.epos = start
            fail("overlong varint")
        }
    }
    return acc
}

fn read_arg(d: Dec, info: int) -> big {
    if info <= 27 {
        let r: big = info
        return r
    }
    if info == 28 { return big_bytes(d, 1) }
    if info == 29 { return big_bytes(d, 2) }
    if info == 30 { return big_bytes(d, 8) }
    return read_varint(d)
}

fn is_key_type(t: int) -> bool {
    if t == 0 { return true }
    if t == 1 { return true }
    return t == 3
}

fn printable(b: int) -> bool {
    if b < 32 { return false }
    if b > 126 { return false }
    return true
}

fn take_text(d: Dec, a: big) -> str {
    need_big(d, a)
    let n = int(str(a))
    let raw = ""
    for i in range(n) {
        let b = d.bs[d.pos + i]
        if printable(b) == false {
            d.epos = d.pos + i
            fail("bad text")
        }
        raw += chr(b)
    }
    d.pos += n
    return raw
}

fn render_dec(dv: big, sc: int) -> str {
    let neg = dv < 0
    let mag: big = dv
    let sign = ""
    if neg {
        mag = 0 - dv
        sign = "-"
    }
    let ms = str(mag)
    if sc == 0 { return sign + ms }
    while len(ms) < sc + 1 {
        ms = "0" + ms
    }
    let cut = len(ms) - sc
    return sign + ms[0:cut] + "." + ms[cut:len(ms)]
}

fn same_key(a: Ent, b: Ent) -> bool {
    if a.isint != b.isint { return false }
    if a.isint { return a.kv == b.kv }
    return a.kt == b.kt
}

fn value(d: Dec, depth: int, ind: int) -> str {
    let tpos = d.pos
    need(d, 1)
    let tb = d.bs[d.pos]
    d.pos += 1
    let t = tb // 32
    let info = tb % 32
    d.nvals += 1

    if t == 0 {
        let a = read_arg(d, info)
        d.total += a
        return str(a)
    }
    if t == 1 {
        let a = read_arg(d, info)
        let v = -1 - a
        d.total += v
        return str(v)
    }
    if t == 2 {
        let a = read_arg(d, info)
        need_big(d, a)
        let n = int(str(a))
        let out = "<"
        for i in range(n) {
            out += hex2(d.bs[d.pos + i])
        }
        d.pos += n
        out += ">"
        d.strs.append(out)
        return out
    }
    if t == 3 {
        let a = read_arg(d, info)
        let raw = take_text(d, a)
        let q = quote(raw)
        d.strs.append(q)
        return q
    }
    if t == 4 {
        let nd = depth + 1
        if nd > 64 {
            d.epos = tpos
            fail("too deep")
        }
        if nd > d.maxd { d.maxd = nd }
        let a = read_arg(d, info)
        if a == 0 { return "[]" }
        let s = "[\n"
        let i: big = 0
        while i < a {
            let item = value(d, nd, ind + 2)
            s += spaces(ind + 2) + item + "\n"
            i += 1
        }
        s += spaces(ind) + "]"
        return s
    }
    if t == 5 {
        let nd = depth + 1
        if nd > 64 {
            d.epos = tpos
            fail("too deep")
        }
        if nd > d.maxd { d.maxd = nd }
        let a = read_arg(d, info)
        if a == 0 { return "{}" }
        let ents: [Ent] = []
        let i: big = 0
        while i < a {
            let kpos = d.pos
            need(d, 1)
            let ktb = d.bs[d.pos]
            d.pos += 1
            let kt = ktb // 32
            if is_key_type(kt) == false {
                d.epos = kpos
                fail("bad key")
            }
            let ka = read_arg(d, ktb % 32)
            d.nvals += 1
            let isint = kt != 3
            let kv: big = 0
            let kt2 = ""
            let kr = ""
            if kt == 3 {
                let raw = take_text(d, ka)
                kt2 = raw
                kr = quote(raw)
                d.strs.append(kr)
            } else {
                kv = ka
                if kt == 1 { kv = -1 - ka }
                d.total += kv
                kr = str(kv)
            }
            let e = Ent(isint=isint, kv=kv, kt=kt2, kr=kr, vs="")
            for o in ents {
                if same_key(o, e) {
                    d.epos = kpos
                    fail("duplicate key")
                }
            }
            ents.append(e)
            e.vs = value(d, nd, ind + 2)
            i += 1
        }
        let ints: [Ent] = []
        let texts: [Ent] = []
        for e in ents {
            if e.isint { ints.append(e) }
            if e.isint == false { texts.append(e) }
        }
        ints.sort(key=x => x.kv)
        texts.sort(key=x => x.kt)
        let s = "{\n"
        for x in ints {
            s += spaces(ind + 2) + x.kr + ": " + x.vs + "\n"
        }
        for x in texts {
            s += spaces(ind + 2) + x.kr + ": " + x.vs + "\n"
        }
        s += spaces(ind) + "}"
        return s
    }
    if t == 6 {
        let a = read_arg(d, info)
        if a > 1000 {
            d.epos = tpos
            fail("bad scale")
        }
        let sc = int(str(a))
        let dpos = d.pos
        need(d, 1)
        let dtb = d.bs[d.pos]
        d.pos += 1
        let dt = dtb // 32
        if dt > 1 {
            d.epos = dpos
            fail("bad digits")
        }
        let da = read_arg(d, dtb % 32)
        let dv: big = da
        if dt == 1 { dv = -1 - da }
        return render_dec(dv, sc)
    }
    # type 7
    if info == 0 { return "false" }
    if info == 1 { return "true" }
    if info == 2 { return "null" }
    if info == 3 {
        let r = read_varint(d)
        let nst: big = len(d.strs)
        if r >= nst {
            d.epos = tpos
            fail("bad reference")
        }
        let idx = int(str(r))
        return d.strs[idx]
    }
    d.epos = tpos
    fail("bad simple value")
    return ""
}

fn main() {
    let lines = read_lines()
    let n = int(lines[0].strip())
    for k in range(n) {
        let line = ""
        if k + 1 < len(lines) { line = lines[k + 1].strip() }
        print(f"message {k + 1}:")
        let d = Dec(bs=hexbytes(line), pos=0, epos=0, nvals=0, maxd=0, total=0, strs=[])
        try {
            let s = value(d, 0, 0)
            if d.pos < len(d.bs) {
                d.epos = d.pos
                fail("trailing bytes")
            }
            print(s)
            print(f"ok values={d.nvals} depth={d.maxd} sum={d.total}")
        } catch e {
            print(f"error at byte {d.epos}: {e}")
        }
    }
}
```