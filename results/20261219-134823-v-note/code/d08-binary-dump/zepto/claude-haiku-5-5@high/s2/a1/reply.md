```zepto
struct Ps {
    data: [int]
    pos: int
    strs: [str]
    nvals: int
    total: big
    maxd: int
}

fn mkerr(pos: int, text: str) -> str {
    return f"{pos}|{text}"
}

fn hexval(c: str) -> int {
    let o = ord(c)
    if o >= 48 and o <= 57 { return o - 48 }
    if o >= 97 { return o - 87 }
    return o - 55
}

fn decode(h: str) -> [int] {
    let out: [int] = []
    let j = 0
    while j + 1 < len(h) {
        out.append(hexval(h[j]) * 16 + hexval(h[j + 1]))
        j += 2
    }
    return out
}

fn read_byte(p: Ps) -> int {
    if p.pos >= len(p.data) { fail(mkerr(len(p.data), "truncated")) }
    let b = p.data[p.pos]
    p.pos += 1
    return b
}

fn read_be(p: Ps, n: int) -> big {
    let v = big(0)
    for i in range(n) {
        v = v * big(256) + big(read_byte(p))
    }
    return v
}

fn read_varint(p: Ps) -> big {
    let start = p.pos
    let b = read_byte(p)
    let v = big(b & 127)
    let mult = big(128)
    let nb = 1
    while b >= 128 {
        b = read_byte(p)
        v = v + mult * big(b & 127)
        mult = mult * big(128)
        nb += 1
    }
    if nb > 1 and b == 0 { fail(mkerr(start, "overlong varint")) }
    return v
}

fn read_arg(p: Ps, info: int) -> big {
    if info <= 27 { return big(info) }
    if info == 28 { return read_be(p, 1) }
    if info == 29 { return read_be(p, 2) }
    if info == 30 { return read_be(p, 8) }
    return read_varint(p)
}

fn text_body(p: Ps, a: big) -> (str, str) {
    let rem = len(p.data) - p.pos
    if a > big(rem) { fail(mkerr(len(p.data), "truncated")) }
    let n = int(a)
    let raw = ""
    let esc = "\""
    for i in range(n) {
        let b = p.data[p.pos + i]
        if b < 32 or b > 126 { fail(mkerr(p.pos + i, "bad text")) }
        let c = chr(b)
        if b == 34 or b == 92 {
            esc += "\\" + c
        } else {
            esc += c
        }
        raw += c
    }
    esc += "\""
    p.pos += n
    return (raw, esc)
}

fn bytes_body(p: Ps, a: big) -> str {
    let rem = len(p.data) - p.pos
    if a > big(rem) { fail(mkerr(len(p.data), "truncated")) }
    let n = int(a)
    let hx = "0123456789abcdef"
    let s = "<"
    for i in range(n) {
        let b = p.data[p.pos + i]
        s += hx[b // 16] + hx[b % 16]
    }
    p.pos += n
    return s + ">"
}

fn decimal_str(d: big, sc: int) -> str {
    let neg = d < big(0)
    let mag = d
    if neg { mag = big(0) - d }
    let ds = str(mag)
    let body = ds
    if sc > 0 {
        while len(ds) < sc + 1 { ds = "0" + ds }
        body = ds[0:len(ds) - sc] + "." + ds[len(ds) - sc:]
    }
    if neg { return "-" + body }
    return body
}

fn read_key(p: Ps) -> (int, big, str, str) {
    let tagpos = p.pos
    let tag = read_byte(p)
    let typ = tag >> 5
    let info = tag & 31
    if typ == 0 or typ == 1 {
        let a = read_arg(p, info)
        let v = a
        if typ == 1 { v = big(-1) - a }
        p.nvals += 1
        p.total += v
        return (0, v, "", str(v))
    }
    if typ == 3 {
        let a = read_arg(p, info)
        let raw, esc = text_body(p, a)
        p.nvals += 1
        p.strs.append(esc)
        return (1, big(0), raw, esc)
    }
    fail(mkerr(tagpos, "bad key"))
}

fn value(p: Ps, ind: int, outer: int) -> str {
    let tagpos = p.pos
    let tag = read_byte(p)
    let typ = tag >> 5
    let info = tag & 31
    p.nvals += 1
    if typ == 7 {
        if info == 0 { return "false" }
        if info == 1 { return "true" }
        if info == 2 { return "null" }
        if info == 3 {
            let r = read_varint(p)
            if r >= big(len(p.strs)) { fail(mkerr(tagpos, "bad reference")) }
            return p.strs[int(r)]
        }
        fail(mkerr(tagpos, "bad simple value"))
    }
    if typ == 4 or typ == 5 {
        if outer >= 64 { fail(mkerr(tagpos, "too deep")) }
    }
    if typ == 0 {
        let a = read_arg(p, info)
        p.total += a
        return str(a)
    }
    if typ == 1 {
        let a = read_arg(p, info)
        let v = big(-1) - a
        p.total += v
        return str(v)
    }
    if typ == 2 {
        let a = read_arg(p, info)
        let r = bytes_body(p, a)
        p.strs.append(r)
        return r
    }
    if typ == 3 {
        let a = read_arg(p, info)
        let raw, esc = text_body(p, a)
        p.strs.append(esc)
        return esc
    }
    if typ == 4 {
        let d = outer + 1
        if d > p.maxd { p.maxd = d }
        let a = read_arg(p, info)
        if a == big(0) { return "[]" }
        let s = "["
        let k = big(0)
        while k < a {
            s += "\n" + " " * (ind + 2) + value(p, ind + 2, d)
            k += big(1)
        }
        return s + "\n" + " " * ind + "]"
    }
    if typ == 5 {
        let d = outer + 1
        if d > p.maxd { p.maxd = d }
        let a = read_arg(p, info)
        if a == big(0) { return "{}" }
        let ints: [(big, str)] = []
        let texts: [(str, str)] = []
        let seen: {str} = set()
        let k = big(0)
        while k < a {
            let kpos = p.pos
            let kind, num, raw, rend = read_key(p)
            let id = ""
            if kind == 0 {
                id = "i" + str(num)
            } else {
                id = "s" + raw
            }
            if id in seen { fail(mkerr(kpos, "duplicate key")) }
            seen.add(id)
            let v = value(p, ind + 2, d)
            let entry = " " * (ind + 2) + rend + ": " + v
            if kind == 0 {
                ints.append((num, entry))
            } else {
                texts.append((raw, entry))
            }
            k += big(1)
        }
        ints.sort(key=e => e[0])
        texts.sort(key=e => e[0])
        let s = "{"
        for e in ints {
            s += "\n" + e[1]
        }
        for e in texts {
            s += "\n" + e[1]
        }
        return s + "\n" + " " * ind + "}"
    }
    if typ == 6 {
        let a = read_arg(p, info)
        if a > big(1000) { fail(mkerr(tagpos, "bad scale")) }
        let dpos = p.pos
        let dtag = read_byte(p)
        let dtyp = dtag >> 5
        let dinfo = dtag & 31
        if dtyp != 0 and dtyp != 1 { fail(mkerr(dpos, "bad digits")) }
        let dn = read_arg(p, dinfo)
        let d = dn
        if dtyp == 1 { d = big(-1) - dn }
        return decimal_str(d, int(a))
    }
    fail(mkerr(tagpos, "bad simple value"))
}

fn main() {
    let lines = read_lines()
    let n = int(lines[0].strip())
    for idx in range(1, n + 1) {
        let h = ""
        if idx < len(lines) { h = lines[idx].strip() }
        let p = Ps(data=decode(h), pos=0, strs=[], nvals=0, total=big(0), maxd=0)
        let body = ""
        let bad = ""
        try {
            body = value(p, 0, 0)
            if p.pos < len(p.data) { fail(mkerr(p.pos, "trailing bytes")) }
        } catch e {
            bad = e
        }
        print(f"message {idx}:")
        if bad != "" {
            let parts = bad.split("|")
            let pos_s = parts[0]
            let txt = parts[1]
            print(f"error at byte {pos_s}: {txt}")
        } else {
            print(body)
            print(f"ok values={p.nvals} depth={p.maxd} sum={p.total}")
        }
    }
}
```