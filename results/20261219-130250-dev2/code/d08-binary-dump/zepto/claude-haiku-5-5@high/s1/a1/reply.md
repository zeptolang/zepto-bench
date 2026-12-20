```zepto
struct Dec { data: [int], pos: int, strs: [Val], vals: int, maxdepth: int, total: big }

enum Val {
    VInt(v: big)
    VBytes(h: str)
    VText(s: str)
    VList(items: [Val])
    VMap(entries: [(Val, Val)])
    VDec(m: big, a: int)
    VBool(b: bool)
    VNull
}

fn err(p: int, msg: str) -> str {
    return str(p) + "|" + msg
}

fn to_bytes(line: str) -> [int] {
    let out: [int] = []
    let i = 0
    while i + 1 < len(line) {
        out.append(int(line[i:i + 2], 16))
        i += 2
    }
    return out
}

fn next_byte(d: Dec) -> int {
    if d.pos >= len(d.data) {
        fail(err(len(d.data), "truncated"))
    }
    let c = d.data[d.pos]
    d.pos = d.pos + 1
    return c
}

fn read_varint(d: Dec) -> big {
    let start = d.pos
    let acc = big(0)
    let mul = big(1)
    let nb = 0
    let done = false
    while not done {
        let b = next_byte(d)
        nb += 1
        acc = acc + big(b & 127) * mul
        mul = mul * big(128)
        if b < 128 {
            done = true
            if nb > 1 and b == 0 {
                fail(err(start, "overlong varint"))
            }
        }
    }
    return acc
}

fn read_arg(d: Dec, info: int) -> big {
    if info < 28 {
        return big(info)
    }
    if info == 28 {
        return big(next_byte(d))
    }
    if info == 29 {
        let hi = next_byte(d)
        let lo = next_byte(d)
        return big(hi * 256 + lo)
    }
    if info == 30 {
        let acc = big(0)
        for _ in range(8) {
            acc = acc * big(256) + big(next_byte(d))
        }
        return acc
    }
    return read_varint(d)
}

fn take_span(d: Dec, a: big) -> int {
    let rem = len(d.data) - d.pos
    if a > big(rem) {
        fail(err(len(d.data), "truncated"))
    }
    let start = d.pos
    d.pos = d.pos + int(a)
    return start
}

fn hex_of(data: [int], start: int, n: int) -> str {
    let hx = "0123456789abcdef"
    let parts: [str] = []
    for i in range(start, start + n) {
        let c = data[i]
        parts.append(hx[c >> 4])
        parts.append(hx[c & 15])
    }
    return "".join(parts)
}

fn text_of(data: [int], start: int, n: int) -> str {
    let parts: [str] = []
    for i in range(start, start + n) {
        let c = data[i]
        if c < 32 or c > 126 {
            fail(err(i, "bad text"))
        }
        parts.append(chr(c))
    }
    return "".join(parts)
}

fn key_id(v: Val) -> str {
    return match v {
        VInt(x) => "i" + str(x)
        VText(s) => "t" + s
        _ => ""
    }
}

fn parse_value(d: Dec, depth: int) -> Val {
    let tp = d.pos
    let b = next_byte(d)
    d.vals = d.vals + 1
    let t = b >> 5
    let info = b & 31
    if t == 0 {
        let a = read_arg(d, info)
        d.total = d.total + a
        return VInt(a)
    }
    if t == 1 {
        let a = read_arg(d, info)
        let v = big(-1) - a
        d.total = d.total + v
        return VInt(v)
    }
    if t == 2 {
        let a = read_arg(d, info)
        let start = take_span(d, a)
        let s = hex_of(d.data, start, int(a))
        d.strs.append(VBytes(s))
        return VBytes(s)
    }
    if t == 3 {
        let a = read_arg(d, info)
        let start = take_span(d, a)
        let s = text_of(d.data, start, int(a))
        d.strs.append(VText(s))
        return VText(s)
    }
    if t == 4 {
        let nd = depth + 1
        if nd > 64 {
            fail(err(tp, "too deep"))
        }
        if nd > d.maxdepth {
            d.maxdepth = nd
        }
        let a = read_arg(d, info)
        let items: [Val] = []
        let i = big(0)
        while i < a {
            items.append(parse_value(d, nd))
            i = i + big(1)
        }
        return VList(items)
    }
    if t == 5 {
        let nd = depth + 1
        if nd > 64 {
            fail(err(tp, "too deep"))
        }
        if nd > d.maxdepth {
            d.maxdepth = nd
        }
        let a = read_arg(d, info)
        let entries: [(Val, Val)] = []
        let seen: {str} = set()
        let i = big(0)
        while i < a {
            if d.pos >= len(d.data) {
                fail(err(len(d.data), "truncated"))
            }
            let kty = d.data[d.pos] >> 5
            if kty != 0 and kty != 1 and kty != 3 {
                fail(err(d.pos, "bad key"))
            }
            let ktp = d.pos
            let key = parse_value(d, nd)
            let sk = key_id(key)
            if sk in seen {
                fail(err(ktp, "duplicate key"))
            }
            seen.add(sk)
            let val = parse_value(d, nd)
            entries.append((key, val))
            i = i + big(1)
        }
        return VMap(entries)
    }
    if t == 6 {
        let a = read_arg(d, info)
        if a > big(1000) {
            fail(err(tp, "bad scale"))
        }
        if d.pos >= len(d.data) {
            fail(err(len(d.data), "truncated"))
        }
        let dtag = d.data[d.pos]
        let dt = dtag >> 5
        if dt != 0 and dt != 1 {
            fail(err(d.pos, "bad digits"))
        }
        d.pos = d.pos + 1
        let arg = read_arg(d, dtag & 31)
        let digits = arg
        if dt == 1 {
            digits = big(-1) - arg
        }
        return VDec(digits, int(a))
    }
    # type 7
    if info > 3 {
        fail(err(tp, "bad simple value"))
    }
    if info == 0 {
        return VBool(false)
    }
    if info == 1 {
        return VBool(true)
    }
    if info == 2 {
        return VNull
    }
    let r = read_varint(d)
    if r >= big(len(d.strs)) {
        fail(err(tp, "bad reference"))
    }
    return d.strs[int(r)]
}

fn spaces(n: int) -> str {
    return " " * n
}

fn esc(s: str) -> str {
    return s.replace("\\", "\\\\").replace("\"", "\\\"")
}

fn bool_str(b: bool) -> str {
    if b {
        return "true"
    }
    return "false"
}

fn fmt_dec(m: big, a: int) -> str {
    let neg = m < big(0)
    let mag = m
    if neg {
        mag = big(0) - m
    }
    let s = str(mag)
    if a == 0 {
        if neg {
            return "-" + s
        }
        return s
    }
    let need = a + 1 - len(s)
    if need > 0 {
        s = "0" * need + s
    }
    let ip = s[:len(s) - a]
    let fp = s[len(s) - a:]
    let sign = ""
    if neg {
        sign = "-"
    }
    return sign + ip + "." + fp
}

fn keyint(v: Val) -> big {
    return match v {
        VInt(x) => x
        _ => big(0)
    }
}

fn keytext(v: Val) -> str {
    return match v {
        VText(s) => s
        _ => ""
    }
}

fn sorted_entries(entries: [(Val, Val)]) -> [(Val, Val)] {
    let ints: [(Val, Val)] = []
    let texts: [(Val, Val)] = []
    for e in entries {
        match e.0 {
            VInt(_) => ints.append(e)
            _ => texts.append(e)
        }
    }
    let si = sorted(ints, key=e => keyint(e.0))
    let st = sorted(texts, key=e => keytext(e.0))
    return si + st
}

fn render_list(items: [Val], indent: int) -> str {
    if len(items) == 0 {
        return "[]"
    }
    let out = "[\n"
    for it in items {
        out += spaces(indent + 2) + render(it, indent + 2) + "\n"
    }
    return out + spaces(indent) + "]"
}

fn render_map(entries: [(Val, Val)], indent: int) -> str {
    if len(entries) == 0 {
        return "{}"
    }
    let out = "{\n"
    for e in sorted_entries(entries) {
        out += spaces(indent + 2) + render(e.0, indent + 2) + ": " + render(e.1, indent + 2) + "\n"
    }
    return out + spaces(indent) + "}"
}

fn render(v: Val, indent: int) -> str {
    return match v {
        VInt(x) => str(x)
        VBytes(h) => "<" + h + ">"
        VText(s) => "\"" + esc(s) + "\""
        VBool(b) => bool_str(b)
        VNull => "null"
        VDec(m, a) => fmt_dec(m, a)
        VList(items) => render_list(items, indent)
        VMap(entries) => render_map(entries, indent)
    }
}

fn decode_msg(bs: [int]) -> str {
    let d = Dec(data=bs, pos=0, strs=[], vals=0, maxdepth=0, total=big(0))
    let res = ""
    try {
        let v = parse_value(d, 0)
        if d.pos < len(bs) {
            fail(err(d.pos, "trailing bytes"))
        }
        res = render(v, 0) + "\nok values=" + str(d.vals) + " depth=" + str(d.maxdepth) + " sum=" + str(d.total)
    } catch e {
        let i = e.find("|")
        res = "error at byte " + e[:i] + ": " + e[i + 1:]
    }
    return res
}

fn main() {
    let lines = read_lines()
    let n = int(lines[0].strip())
    for k in range(1, n + 1) {
        let line = ""
        if k < len(lines) {
            line = lines[k].strip()
        }
        let bs = to_bytes(line)
        print("message " + str(k) + ":")
        print(decode_msg(bs))
    }
}
```