```zepto
# Binary message dump: decodes a compact binary format and prints it as indented text.

struct St { buf: [int], pos: int, ended: [str], sum: big, vals: int, maxd: int }

fn fail_at(p: int, msg: str) {
    fail(str(p) + "|" + msg)
}

fn take_byte(st: St) -> int {
    if st.pos >= len(st.buf) { fail_at(len(st.buf), "truncated") }
    let b = st.buf[st.pos]
    st.pos += 1
    return b
}

# Consumes the end mark 0xff if it is the next byte.
fn at_end_mark(st: St) -> bool {
    if st.pos < len(st.buf) {
        if st.buf[st.pos] == 255 {
            st.pos += 1
            return true
        }
    }
    return false
}

fn take_bytes(st: St, a: big) -> [int] {
    let rem = len(st.buf) - st.pos
    if a > big(rem) { fail_at(len(st.buf), "truncated") }
    let n = int(a)
    let res = st.buf[st.pos:st.pos + n]
    st.pos += n
    return res
}

fn read_varint(st: St) -> big {
    let start = st.pos
    let acc = big(0)
    let mul = big(1)
    let count = 0
    let more = true
    let last = 0
    while more {
        let b = take_byte(st)
        count += 1
        acc = acc + big(b & 127) * mul
        if (b & 128) == 0 {
            more = false
            last = b
        } else {
            mul = mul * big(128)
        }
    }
    if count > 1 and last == 0 { fail_at(start, "overlong varint") }
    return acc
}

fn read_arg(st: St, info: int) -> big {
    if info < 28 { return big(info) }
    if info == 28 { return big(take_byte(st)) }
    if info == 29 {
        let a = take_byte(st)
        let b = take_byte(st)
        return big(a * 256 + b)
    }
    if info == 30 {
        let acc = big(0)
        for i in range(8) {
            acc = acc * big(256) + big(take_byte(st))
        }
        return acc
    }
    return read_varint(st)
}

fn clamp(a: big) -> int {
    if a > big(1000000000000) { return 1000000000000 }
    return int(a)
}

fn quote(raw: str) -> str {
    return "\"" + raw.replace("\\", "\\\\").replace("\"", "\\\"") + "\""
}

fn read_text(st: St, a: big) -> str {
    let start = st.pos
    let bs = take_bytes(st, a)
    let chars: [str] = []
    let i = 0
    for x in bs {
        if x < 32 or x > 126 { fail_at(start + i, "bad text") }
        chars.append(chr(x))
        i += 1
    }
    return "".join(chars)
}

fn fmt_decimal(d: big, scale: int) -> str {
    let neg = d < big(0)
    let s = str(abs(d))
    if scale == 0 {
        if neg { return "-" + s }
        return s
    }
    while len(s) < scale + 1 {
        s = "0" + s
    }
    let ip = s[0:len(s) - scale]
    let fp = s[len(s) - scale:]
    let r = ip + "." + fp
    if neg { return "-" + r }
    return r
}

fn decimal_value(st: St, tp: int, info: int) -> str {
    let a = read_arg(st, info)
    if a > big(1000) { fail_at(tp, "bad scale") }
    let scale = int(a)
    let dp = st.pos
    let dtag = take_byte(st)
    let dt = dtag >> 5
    if dt != 0 and dt != 1 { fail_at(dp, "bad digits") }
    let da = read_arg(st, dtag & 31)
    let dv = if dt == 0 { da } else { big(-1) - da }
    return fmt_decimal(dv, scale)
}

fn bytes_value(st: St, a: big) -> str {
    let bs = take_bytes(st, a)
    let parts: [str] = []
    for x in bs {
        parts.append(f"{x:02x}")
    }
    let r = "<" + "".join(parts) + ">"
    st.ended.append(r)
    return r
}

fn list_value(st: St, d: int, ind: str, cnt: int, is_open: bool) -> str {
    let ind2 = ind + "  "
    let lines: [str] = []
    let i = 0
    while true {
        if is_open {
            if at_end_mark(st) { break }
        } else {
            if i >= cnt { break }
        }
        lines.append(ind2 + value(st, d, ind2))
        i += 1
    }
    if len(lines) == 0 { return "[]" }
    return "[\n" + "\n".join(lines) + "\n" + ind + "]"
}

fn map_value(st: St, d: int, ind: str, cnt: int, is_open: bool) -> str {
    let ind2 = ind + "  "
    let ints: [(big, str)] = []
    let texts: [(str, str)] = []
    let seen: {str} = set()
    let i = 0
    while true {
        if is_open {
            if at_end_mark(st) { break }
        } else {
            if i >= cnt { break }
        }
        let ktp = st.pos
        let ktag = take_byte(st)
        let kt = ktag >> 5
        let kinfo = ktag & 31
        if kt != 0 and kt != 1 and kt != 3 { fail_at(ktp, "bad key") }
        st.vals += 1
        if kt == 3 {
            let ka = read_arg(st, kinfo)
            let raw = read_text(st, ka)
            let q = quote(raw)
            st.ended.append(q)
            let sk = "t" + raw
            if sk in seen { fail_at(ktp, "duplicate key") }
            seen.add(sk)
            let vs = value(st, d, ind2)
            texts.append((raw, ind2 + q + ": " + vs))
        } else {
            let ka = read_arg(st, kinfo)
            let kv = if kt == 0 { ka } else { big(-1) - ka }
            st.sum = st.sum + kv
            let sk = "i" + str(kv)
            if sk in seen { fail_at(ktp, "duplicate key") }
            seen.add(sk)
            let vs = value(st, d, ind2)
            ints.append((kv, ind2 + str(kv) + ": " + vs))
        }
        i += 1
    }
    if len(ints) + len(texts) == 0 { return "{}" }
    ints.sort()
    texts.sort()
    let lines: [str] = []
    for k, line in ints {
        lines.append(line)
    }
    for k, line in texts {
        lines.append(line)
    }
    return "{\n" + "\n".join(lines) + "\n" + ind + "}"
}

fn value(st: St, pd: int, ind: str) -> str {
    let tp = st.pos
    let tag = take_byte(st)
    let t = tag >> 5
    let info = tag & 31
    st.vals += 1
    if t == 4 or t == 5 {
        let d = pd + 1
        if d > 64 { fail_at(tp, "too deep") }
        if d > st.maxd { st.maxd = d }
        let cnt = clamp(read_arg(st, info))
        if t == 4 { return list_value(st, d, ind, cnt, false) }
        return map_value(st, d, ind, cnt, false)
    }
    if t == 0 {
        let a = read_arg(st, info)
        st.sum = st.sum + a
        return str(a)
    }
    if t == 1 {
        let a = read_arg(st, info)
        let v = big(-1) - a
        st.sum = st.sum + v
        return str(v)
    }
    if t == 2 {
        let a = read_arg(st, info)
        return bytes_value(st, a)
    }
    if t == 3 {
        let a = read_arg(st, info)
        let raw = read_text(st, a)
        let q = quote(raw)
        st.ended.append(q)
        return q
    }
    if t == 6 { return decimal_value(st, tp, info) }
    # type 7
    if info == 0 { return "false" }
    if info == 1 { return "true" }
    if info == 2 { return "null" }
    if info == 3 {
        let r = read_varint(st)
        if r >= big(len(st.ended)) { fail_at(tp, "bad reference") }
        return st.ended[int(r)]
    }
    if info == 4 or info == 5 {
        let d = pd + 1
        if d > 64 { fail_at(tp, "too deep") }
        if d > st.maxd { st.maxd = d }
        if info == 4 { return list_value(st, d, ind, 0, true) }
        return map_value(st, d, ind, 0, true)
    }
    if info == 6 {
        let lp = st.pos
        let ltag = take_byte(st)
        if (ltag >> 5) != 3 { fail_at(lp, "bad label") }
        let la = read_arg(st, ltag & 31)
        let raw = read_text(st, la)
        let q = quote(raw)
        st.ended.append(q)
        let inner = value(st, pd, ind)
        return q + "@" + inner
    }
    fail_at(tp, "bad simple value")
    return ""
}

fn hex_bytes(s: str) -> [int] {
    let res: [int] = []
    let i = 0
    while i + 1 < len(s) {
        res.append(int(s[i:i + 2], 16))
        i += 2
    }
    return res
}

fn main() {
    let lines = read_lines()
    let n = int(lines[0].strip())
    let out: [str] = []
    let k = 1
    while k <= n {
        let s = ""
        if k < len(lines) { s = lines[k].strip() }
        out.append(f"message {k}:")
        let st = St(hex_bytes(s), 0, [], big(0), 0, 0)
        try {
            let body = value(st, 0, "")
            if st.pos < len(st.buf) { fail_at(st.pos, "trailing bytes") }
            out.append(body)
            out.append(f"ok values={st.vals} depth={st.maxd} sum={st.sum}")
        } catch e {
            let i = e.find("|")
            let p = e[0:i]
            let msg = e[i + 1:]
            out.append(f"error at byte {p}: {msg}")
        }
        k += 1
    }
    print("\n".join(out))
}
```