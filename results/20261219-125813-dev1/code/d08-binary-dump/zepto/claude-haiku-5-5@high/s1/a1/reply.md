```zepto
struct Dec {
    data: [int]
    pos: int
    strs: [str]
    count: int
    sum: big
    maxd: int
    errpos: int
}

fn err(d: Dec, p: int, msg: str) {
    d.errpos = p
    fail(msg)
}

fn spaces(n: int) -> str {
    return " " * n
}

fn hexv(c: str) -> int {
    let o = ord(c)
    if o >= 48 and o <= 57 {
        return o - 48
    }
    if o >= 97 {
        return o - 87
    }
    return o - 55
}

fn to_bytes(line: str) -> [int] {
    let res: [int] = []
    let i = 0
    while i + 1 < len(line) {
        res.append(hexv(line[i]) * 16 + hexv(line[i + 1]))
        i += 2
    }
    return res
}

fn byte_at(d: Dec) -> int {
    if d.pos >= len(d.data) {
        err(d, len(d.data), "truncated")
    }
    let b = d.data[d.pos]
    d.pos = d.pos + 1
    return b
}

fn read_varint(d: Dec) -> big {
    let start = d.pos
    let val = big(0)
    let mult = big(1)
    let cnt = 0
    let more = true
    while more {
        let b = byte_at(d)
        cnt += 1
        val = val + big(b & 127) * mult
        if b < 128 {
            more = false
            if cnt > 1 and b == 0 {
                err(d, start, "overlong varint")
            }
        } else {
            mult = mult * big(128)
        }
    }
    return val
}

fn read_be(d: Dec, nbytes: int) -> big {
    if d.pos + nbytes > len(d.data) {
        err(d, len(d.data), "truncated")
    }
    let v = big(0)
    for _ in range(nbytes) {
        v = v * big(256) + big(byte_at(d))
    }
    return v
}

fn read_arg(d: Dec, info: int) -> big {
    if info <= 27 {
        return big(info)
    }
    if info == 28 {
        return read_be(d, 1)
    }
    if info == 29 {
        return read_be(d, 2)
    }
    if info == 30 {
        return read_be(d, 8)
    }
    return read_varint(d)
}

fn avail(d: Dec, a: big) -> int {
    let rem = len(d.data) - d.pos
    if a > big(rem) {
        err(d, len(d.data), "truncated")
    }
    return int(a)
}

fn read_text(d: Dec, a: big) -> str {
    let n = avail(d, a)
    let parts: [str] = []
    for _ in range(n) {
        let b = d.data[d.pos]
        if b < 32 or b > 126 {
            err(d, d.pos, "bad text")
        }
        parts.append(chr(b))
        d.pos = d.pos + 1
    }
    return "".join(parts)
}

fn quote(raw: str) -> str {
    return '"' + raw.replace("\\", "\\\\").replace('"', '\\"') + '"'
}

fn read_bytes_hex(d: Dec, a: big) -> str {
    let n = avail(d, a)
    let hx = "0123456789abcdef"
    let parts: [str] = ["<"]
    for _ in range(n) {
        let b = d.data[d.pos]
        parts.append(hx[b // 16])
        parts.append(hx[b % 16])
        d.pos = d.pos + 1
    }
    parts.append(">")
    return "".join(parts)
}

fn render_dec(dv: big, sc: int) -> str {
    let neg = dv < big(0)
    let mag = dv
    if neg {
        mag = big(0) - dv
    }
    let s = str(mag)
    let sign = ""
    if neg {
        sign = "-"
    }
    if sc == 0 {
        return sign + s
    }
    let need = sc + 1 - len(s)
    if need > 0 {
        s = "0" * need + s
    }
    let k = len(s) - sc
    return sign + s[:k] + "." + s[k:]
}

fn list_body(d: Dec, depth: int, a: big) -> str {
    if a == big(0) {
        return "[]"
    }
    let parts: [str] = []
    let k = big(0)
    while k < a {
        let e = parse(d, depth + 1)
        parts.append("\n" + spaces(2 * depth) + e)
        k = k + big(1)
    }
    return "[" + "".join(parts) + "\n" + spaces(2 * (depth - 1)) + "]"
}

fn map_body(d: Dec, depth: int, a: big) -> str {
    if a == big(0) {
        return "{}"
    }
    let seen: {str} = set()
    let ints: [(big, str)] = []
    let texts: [(str, str)] = []
    let k = big(0)
    while k < a {
        let kp = d.pos
        if kp >= len(d.data) {
            err(d, len(d.data), "truncated")
        }
        let kt = d.data[kp]
        let kty = kt >> 5
        if kty != 0 and kty != 1 and kty != 3 {
            err(d, kp, "bad key")
        }
        d.pos = kp + 1
        d.count = d.count + 1
        let ka = read_arg(d, kt & 31)
        if kty == 3 {
            let raw = read_text(d, ka)
            let rq = quote(raw)
            d.strs.append(rq)
            let dk = "t" + raw
            if dk in seen {
                err(d, kp, "duplicate key")
            }
            seen.add(dk)
            let v = parse(d, depth + 1)
            texts.append((raw, rq + ": " + v))
        } else {
            let kv = ka
            if kty == 1 {
                kv = big(-1) - ka
            }
            d.sum = d.sum + kv
            let dk = "i" + str(kv)
            if dk in seen {
                err(d, kp, "duplicate key")
            }
            seen.add(dk)
            let v = parse(d, depth + 1)
            ints.append((kv, str(kv) + ": " + v))
        }
        k = k + big(1)
    }
    let sorted_ints = sorted(ints, key=p => p.0)
    let sorted_texts = sorted(texts, key=p => p.0)
    let parts: [str] = []
    for p in sorted_ints {
        parts.append("\n" + spaces(2 * depth) + p.1)
    }
    for p in sorted_texts {
        parts.append("\n" + spaces(2 * depth) + p.1)
    }
    return "{" + "".join(parts) + "\n" + spaces(2 * (depth - 1)) + "}"
}

fn parse(d: Dec, depth: int) -> str {
    if d.pos >= len(d.data) {
        err(d, len(d.data), "truncated")
    }
    let tp = d.pos
    let tag = d.data[tp]
    d.pos = tp + 1
    let typ = tag >> 5
    let info = tag & 31
    d.count = d.count + 1

    if typ <= 1 {
        let a = read_arg(d, info)
        let v = a
        if typ == 1 {
            v = big(-1) - a
        }
        d.sum = d.sum + v
        return str(v)
    }
    if typ == 2 {
        let a = read_arg(d, info)
        let r = read_bytes_hex(d, a)
        d.strs.append(r)
        return r
    }
    if typ == 3 {
        let a = read_arg(d, info)
        let raw = read_text(d, a)
        let r = quote(raw)
        d.strs.append(r)
        return r
    }
    if typ == 4 or typ == 5 {
        if depth > 64 {
            err(d, tp, "too deep")
        }
        if depth > d.maxd {
            d.maxd = depth
        }
        let a = read_arg(d, info)
        if typ == 4 {
            return list_body(d, depth, a)
        }
        return map_body(d, depth, a)
    }
    if typ == 6 {
        let a = read_arg(d, info)
        if a > big(1000) {
            err(d, tp, "bad scale")
        }
        let sc = int(a)
        if d.pos >= len(d.data) {
            err(d, len(d.data), "truncated")
        }
        let dp = d.pos
        let dt = d.data[dp]
        let dty = dt >> 5
        if dty != 0 and dty != 1 {
            err(d, dp, "bad digits")
        }
        d.pos = dp + 1
        let dv = read_arg(d, dt & 31)
        if dty == 1 {
            dv = big(-1) - dv
        }
        return render_dec(dv, sc)
    }
    # type 7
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
        let r = read_varint(d)
        if r >= big(len(d.strs)) {
            err(d, tp, "bad reference")
        }
        return d.strs[int(r)]
    }
    err(d, tp, "bad simple value")
    return ""
}

fn solve_one(data: [int]) -> str {
    let d = Dec(data=data, pos=0, strs=[], count=0, sum=big(0), maxd=0, errpos=0)
    let result = ""
    try {
        let s = parse(d, 1)
        if d.pos < len(data) {
            err(d, d.pos, "trailing bytes")
        }
        result = s + "\nok values=" + str(d.count) + " depth=" + str(d.maxd) + " sum=" + str(d.sum)
    } catch e {
        result = "error at byte " + str(d.errpos) + ": " + e
    }
    return result
}

fn main() {
    let lines = read_lines()
    let n = int(lines[0].strip())
    for k in range(n) {
        let line = ""
        if k + 1 < len(lines) {
            line = lines[k + 1].strip()
        }
        print("message " + str(k + 1) + ":")
        print(solve_one(to_bytes(line)))
    }
}
```