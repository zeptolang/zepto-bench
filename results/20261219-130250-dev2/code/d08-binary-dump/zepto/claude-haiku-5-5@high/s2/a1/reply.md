```zepto
struct Dec {
    data: [int]
    pos: int
    strs: [str]
    count: int
    maxdepth: int
    total: big
}

struct Key {
    kind: int
    num: big
    txt: str
    printed: str
}

fn err(p: int, msg: str) {
    fail(str(p) + "|" + msg)
}

fn byte_at(d: Dec) -> int {
    if d.pos >= len(d.data) {
        err(len(d.data), "truncated")
    }
    let b = d.data[d.pos]
    d.pos = d.pos + 1
    return b
}

fn read_uint(d: Dec, k: int) -> big {
    let v = big(0)
    for i in range(k) {
        let b = byte_at(d)
        v = v * big(256) + big(b)
    }
    return v
}

fn read_varint(d: Dec) -> big {
    let start = d.pos
    let v = big(0)
    let mult = big(1)
    let last = 0
    let cnt = 0
    let more = true
    while more {
        let b = byte_at(d)
        cnt = cnt + 1
        v = v + big(b % 128) * mult
        mult = mult * big(128)
        last = b
        if b < 128 {
            more = false
        }
    }
    if cnt > 1 and last == 0 {
        err(start, "overlong varint")
    }
    return v
}

fn read_arg(d: Dec, info: int) -> big {
    if info < 28 {
        return big(info)
    }
    if info == 28 {
        return read_uint(d, 1)
    }
    if info == 29 {
        return read_uint(d, 2)
    }
    if info == 30 {
        return read_uint(d, 8)
    }
    return read_varint(d)
}

fn check_len(d: Dec, a: big) {
    if a > big(len(d.data) - d.pos) {
        err(len(d.data), "truncated")
    }
}

fn read_text(d: Dec, info: int) -> str {
    let a = read_arg(d, info)
    check_len(d, a)
    let n = int(a)
    let parts: [str] = []
    for i in range(n) {
        let c = d.data[d.pos + i]
        if c < 32 or c > 126 {
            err(d.pos + i, "bad text")
        }
        parts.append(chr(c))
    }
    d.pos = d.pos + n
    return "".join(parts)
}

fn quote(raw: str) -> str {
    return "\"" + raw.replace("\\", "\\\\").replace("\"", "\\\"") + "\""
}

fn hexstr(d: Dec, start: int, n: int) -> str {
    let hx = "0123456789abcdef"
    let parts: [str] = []
    for i in range(n) {
        let b = d.data[start + i]
        parts.append(hx[b // 16] + hx[b % 16])
    }
    return "<" + "".join(parts) + ">"
}

fn format_decimal(dig: big, scale: int) -> str {
    if scale == 0 {
        return str(dig)
    }
    let neg = dig < big(0)
    let mag = dig
    if neg {
        mag = big(0) - dig
    }
    let s = str(mag)
    if len(s) <= scale {
        s = "0" * (scale - len(s) + 1) + s
    }
    let k = len(s) - scale
    let res = s[:k] + "." + s[k:]
    if neg {
        return "-" + res
    }
    return res
}

fn parse_key(d: Dec) -> Key {
    let kpos = d.pos
    let tag = byte_at(d)
    d.count = d.count + 1
    let typ = tag // 32
    let info = tag % 32
    if typ == 3 {
        let raw = read_text(d, info)
        let q = quote(raw)
        d.strs.append(q)
        return Key(kind=1, num=big(0), txt=raw, printed=q)
    }
    if typ != 0 and typ != 1 {
        err(kpos, "bad key")
    }
    let a = read_arg(d, info)
    if typ == 0 {
        d.total = d.total + a
        return Key(kind=0, num=a, txt="", printed=str(a))
    }
    let v = big(-1) - a
    d.total = d.total + v
    return Key(kind=0, num=v, txt="", printed=str(v))
}

fn parse_value(d: Dec, depth: int) -> str {
    let start = d.pos
    let tag = byte_at(d)
    d.count = d.count + 1
    let typ = tag // 32
    let info = tag % 32
    if typ == 0 {
        let a = read_arg(d, info)
        d.total = d.total + a
        return str(a)
    }
    if typ == 1 {
        let a = read_arg(d, info)
        let v = big(-1) - a
        d.total = d.total + v
        return str(v)
    }
    if typ == 2 {
        let a = read_arg(d, info)
        check_len(d, a)
        let n = int(a)
        let s = hexstr(d, d.pos, n)
        d.pos = d.pos + n
        d.strs.append(s)
        return s
    }
    if typ == 3 {
        let raw = read_text(d, info)
        let s = quote(raw)
        d.strs.append(s)
        return s
    }
    if typ == 4 or typ == 5 {
        let nd = depth + 1
        if nd > 64 {
            err(start, "too deep")
        }
        if nd > d.maxdepth {
            d.maxdepth = nd
        }
        let a = read_arg(d, info)
        let pad = " " * (2 * depth)
        let cpad = " " * (2 * nd)
        if typ == 4 {
            let items: [str] = []
            let k = big(0)
            while k < a {
                let e = parse_value(d, nd)
                items.append(cpad + e)
                k = k + big(1)
            }
            if len(items) == 0 {
                return "[]"
            }
            return "[\n" + "\n".join(items) + "\n" + pad + "]"
        }
        let entries: [(int, big, str, str)] = []
        let seen: {str} = set()
        let k = big(0)
        while k < a {
            let kstart = d.pos
            let key = parse_key(d)
            let dk = ""
            if key.kind == 0 {
                dk = "i" + str(key.num)
            } else {
                dk = "t" + key.txt
            }
            if dk in seen {
                err(kstart, "duplicate key")
            }
            seen.add(dk)
            let val = parse_value(d, nd)
            entries.append((key.kind, key.num, key.txt, cpad + key.printed + ": " + val))
            k = k + big(1)
        }
        if len(entries) == 0 {
            return "{}"
        }
        let texts: [str] = []
        for e in sorted(entries) {
            texts.append(e.3)
        }
        return "{\n" + "\n".join(texts) + "\n" + pad + "}"
    }
    if typ == 6 {
        let a = read_arg(d, info)
        if a > big(1000) {
            err(start, "bad scale")
        }
        let scale = int(a)
        let qpos = d.pos
        let qtag = byte_at(d)
        let qtyp = qtag // 32
        if qtyp != 0 and qtyp != 1 {
            err(qpos, "bad digits")
        }
        let dig = read_arg(d, qtag % 32)
        if qtyp == 1 {
            dig = big(-1) - dig
        }
        return format_decimal(dig, scale)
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
            err(start, "bad reference")
        }
        return d.strs[int(r)]
    }
    err(start, "bad simple value")
    return ""
}

fn decode(data: [int]) -> str {
    let d = Dec(data=data, pos=0, strs=[], count=0, maxdepth=0, total=big(0))
    let out = ""
    try {
        let body = parse_value(d, 0)
        if d.pos < len(data) {
            err(d.pos, "trailing bytes")
        }
        out = body + "\n" + "ok values=" + str(d.count) + " depth=" + str(d.maxdepth) + " sum=" + str(d.total)
    } catch e {
        let i = e.find("|")
        out = "error at byte " + e[:i] + ": " + e[i + 1:]
    }
    return out
}

fn main() {
    let lines = read_lines()
    let n = int(lines[0].strip())
    for k in range(n) {
        let s = ""
        if k + 1 < len(lines) {
            s = lines[k + 1].strip()
        }
        let data: [int] = []
        let i = 0
        while i + 1 < len(s) {
            data.append(int(s[i:i + 2], 16))
            i = i + 2
        }
        print("message " + str(k + 1) + ":")
        print(decode(data))
    }
}
```