```zepto
# Binary message dump: decodes a compact binary format (CBOR-like) and prints it as indented text.

struct Dec {
    data: [int]
    pos: int
    strs: [str]
    nvals: int
    maxd: int
    sum: big
    epos: int
    emsg: str
}

struct Key {
    isint: bool
    iv: big
    tv: str
}

fn zero_big() -> big {
    let z: big = 0
    return z
}

fn fail_at(d: Dec, p: int, msg: str) {
    d.epos = p
    d.emsg = msg
    fail(msg)
}

fn hexv(c: str) -> int {
    let o = ord(c)
    if o <= 57 { return o - 48 }
    if o >= 97 { return o - 87 }
    return o - 55
}

fn hexch(v: int) -> str {
    if v < 10 { return chr(48 + v) }
    return chr(87 + v)
}

fn hex_bytes(h: str) -> [int] {
    let digs: [int] = []
    for c in h { digs.append(hexv(c)) }
    let out: [int] = []
    let i = 0
    while i + 1 < len(digs) {
        out.append(digs[i] * 16 + digs[i + 1])
        i += 2
    }
    return out
}

fn hex_of(bs: [int]) -> str {
    let parts: [str] = []
    for b in bs {
        parts.append(hexch(b // 16))
        parts.append(hexch(b % 16))
    }
    return "".join(parts)
}

fn byte_at(d: Dec) -> int {
    if d.pos >= len(d.data) {
        fail_at(d, len(d.data), "truncated")
    }
    let b = d.data[d.pos]
    d.pos += 1
    return b
}

fn read_varint(d: Dec) -> big {
    let start = d.pos
    let v: big = 0
    let mult: big = 1
    let count = 0
    let last = 0
    while true {
        let b = byte_at(d)
        v = v + (b % 128) * mult
        mult = mult * 128
        count += 1
        last = b
        if b < 128 { break }
    }
    if count > 1 and last == 0 {
        fail_at(d, start, "overlong varint")
    }
    return v
}

fn read_arg(d: Dec, info: int) -> big {
    let v: big = 0
    if info <= 27 {
        v = info
    } else {
        if info == 28 {
            v = byte_at(d)
        } else {
            if info == 29 {
                let a = byte_at(d)
                let b = byte_at(d)
                v = a * 256 + b
            } else {
                if info == 30 {
                    for i in range(8) {
                        let b = byte_at(d)
                        v = v * 256 + b
                    }
                } else {
                    v = read_varint(d)
                }
            }
        }
    }
    return v
}

fn int_value(typ: int, arg: big) -> big {
    if typ == 0 { return arg }
    let m: big = -1
    return m - arg
}

fn take_bytes(d: Dec, arg: big) -> [int] {
    let rem: big = len(d.data) - d.pos
    if arg > rem {
        fail_at(d, len(d.data), "truncated")
    }
    let n = int(str(arg))
    let out = d.data[d.pos:d.pos + n]
    d.pos += n
    return out
}

fn raw_text(d: Dec, arg: big) -> str {
    let start = d.pos
    let bs = take_bytes(d, arg)
    let parts: [str] = []
    for i in range(len(bs)) {
        let b = bs[i]
        if b < 32 or b > 126 {
            fail_at(d, start + i, "bad text")
        }
        parts.append(chr(b))
    }
    return "".join(parts)
}

fn escape(raw: str) -> str {
    let dq = chr(34)
    let bsl = chr(92)
    let parts: [str] = [dq]
    for c in raw {
        if c == dq or c == bsl { parts.append(bsl) }
        parts.append(c)
    }
    parts.append(dq)
    return "".join(parts)
}

fn count_of(d: Dec, arg: big) -> int {
    let cap: big = len(d.data) + 1
    if arg > cap { return len(d.data) + 1 }
    return int(str(arg))
}

fn dec_str(dv: big, a: int) -> str {
    let neg = dv < 0
    let mag = dv
    if neg { mag = -dv }
    let s = str(mag)
    while len(s) < a + 1 {
        s = "0" + s
    }
    let res = s
    if a > 0 {
        res = s[0:len(s) - a] + "." + s[len(s) - a:]
    }
    if neg { res = "-" + res }
    return res
}

fn decimal(d: Dec, arg: big, start: int) -> str {
    if arg > 1000 {
        fail_at(d, start, "bad scale")
    }
    let a = int(str(arg))
    let dstart = d.pos
    let dtag = byte_at(d)
    let dtyp = dtag // 32
    let dinfo = dtag % 32
    if dtyp != 0 and dtyp != 1 {
        fail_at(d, dstart, "bad digits")
    }
    let dig = read_arg(d, dinfo)
    return dec_str(int_value(dtyp, dig), a)
}

fn render_seq(items: [str], lb: str, rb: str) -> str {
    if len(items) == 0 { return lb + rb }
    let nl = chr(10)
    let parts: [str] = []
    for item in items {
        parts.append("  " + (nl + "  ").join(item.split(nl)))
    }
    return lb + nl + nl.join(parts) + nl + rb
}

fn parse_key(d: Dec) -> Key {
    let start = d.pos
    let tag = byte_at(d)
    let typ = tag // 32
    let info = tag % 32
    if typ != 0 and typ != 1 and typ != 3 {
        fail_at(d, start, "bad key")
    }
    let arg = read_arg(d, info)
    d.nvals += 1
    if typ == 3 {
        let raw = raw_text(d, arg)
        d.strs.append(escape(raw))
        return Key(false, zero_big(), raw)
    }
    let v = int_value(typ, arg)
    d.sum = d.sum + v
    return Key(true, v, "")
}

fn parse_value(d: Dec, pdepth: int) -> str {
    let start = d.pos
    let tag = byte_at(d)
    let typ = tag // 32
    let info = tag % 32
    let depth = pdepth + 1
    d.nvals += 1
    if typ == 7 {
        if info == 0 { return "false" }
        if info == 1 { return "true" }
        if info == 2 { return "null" }
        if info != 3 {
            fail_at(d, start, "bad simple value")
        }
        let r = read_varint(d)
        let cnt: big = len(d.strs)
        if r >= cnt {
            fail_at(d, start, "bad reference")
        }
        return d.strs[int(str(r))]
    }
    if typ == 4 or typ == 5 {
        if depth > 64 {
            fail_at(d, start, "too deep")
        }
        if depth > d.maxd { d.maxd = depth }
    }
    let arg = read_arg(d, info)
    if typ == 0 or typ == 1 {
        let v = int_value(typ, arg)
        d.sum = d.sum + v
        return str(v)
    }
    if typ == 2 {
        let bs = take_bytes(d, arg)
        let s = "<" + hex_of(bs) + ">"
        d.strs.append(s)
        return s
    }
    if typ == 3 {
        let s = escape(raw_text(d, arg))
        d.strs.append(s)
        return s
    }
    if typ == 4 {
        let n = count_of(d, arg)
        let items: [str] = []
        for i in range(n) {
            items.append(parse_value(d, depth))
        }
        return render_seq(items, "[", "]")
    }
    if typ == 5 {
        let n = count_of(d, arg)
        let seen: {str} = set()
        let ints: [(big, str)] = []
        let texts: [(str, str)] = []
        for i in range(n) {
            let kstart = d.pos
            let k = parse_key(d)
            let ident = ""
            if k.isint {
                ident = "i" + str(k.iv)
            } else {
                ident = "t" + k.tv
            }
            if ident in seen {
                fail_at(d, kstart, "duplicate key")
            }
            seen.add(ident)
            let v = parse_value(d, depth)
            if k.isint {
                ints.append((k.iv, str(k.iv) + ": " + v))
            } else {
                texts.append((k.tv, escape(k.tv) + ": " + v))
            }
        }
        ints.sort(key=e => e[0])
        texts.sort(key=e => e[0])
        let items: [str] = []
        for e in ints { items.append(e[1]) }
        for e in texts { items.append(e[1]) }
        return render_seq(items, "{", "}")
    }
    return decimal(d, arg, start)
}

fn main() {
    let lines = read_lines()
    let n = int(lines[0].strip())
    for k in range(n) {
        let h = ""
        if k + 1 < len(lines) {
            h = lines[k + 1].strip()
        }
        let data = hex_bytes(h)
        let d = Dec(data, 0, [], 0, 0, zero_big(), 0, "")
        try {
            let out = parse_value(d, 0)
            if d.pos < len(data) {
                fail_at(d, d.pos, "trailing bytes")
            }
            print(f"message {k + 1}:")
            print(out)
            print(f"ok values={d.nvals} depth={d.maxd} sum={d.sum}")
        } catch e {
            let msg = d.emsg
            if msg == "" { msg = e }
            print(f"message {k + 1}:")
            print(f"error at byte {d.epos}: {msg}")
        }
    }
}
```