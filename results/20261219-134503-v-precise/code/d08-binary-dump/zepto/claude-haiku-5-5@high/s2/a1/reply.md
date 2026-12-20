```zepto
enum Val {
    IntV(v: big)
    BytesV(h: str)
    TextV(s: str)
    ListV(items: [Val])
    MapV(entries: [(Val, Val)])
    DecV(d: big, scale: int)
    BoolV(b: bool)
    NullV
}

struct St {
    data: [int]
    pos: int
    strs: [Val]
    values: int
    maxd: int
    total: big
}

fn fail_at(pos: int, msg: str) {
    fail(str(pos) + "|" + msg)
}

fn byte_at(st: St) -> int {
    if st.pos >= len(st.data) { fail_at(len(st.data), "truncated") }
    let b = st.data[st.pos]
    st.pos += 1
    return b
}

fn read_varint(st: St) -> big {
    let start = st.pos
    let v = big(0)
    let mult = big(1)
    let b = 128
    while b >= 128 {
        b = byte_at(st)
        v = v + big(b & 127) * mult
        mult = mult * big(128)
    }
    if st.pos - start > 1 and st.data[st.pos - 1] == 0 {
        fail_at(start, "overlong varint")
    }
    return v
}

fn read_arg(st: St, info: int) -> big {
    if info < 28 { return big(info) }
    if info == 31 { return read_varint(st) }
    let n = 1
    if info == 29 { n = 2 }
    if info == 30 { n = 8 }
    let v = big(0)
    for _ in range(n) {
        v = v * big(256) + big(byte_at(st))
    }
    return v
}

fn count_for(st: St, a: big) -> int {
    if a > big(len(st.data) - st.pos) { fail_at(len(st.data), "truncated") }
    return int(a)
}

fn read_digits(st: St) -> big {
    let dpos = st.pos
    let tag = byte_at(st)
    let typ = tag >> 5
    if typ != 0 and typ != 1 { fail_at(dpos, "bad digits") }
    let a = read_arg(st, tag & 31)
    if typ == 0 { return a }
    return big(-1) - a
}

fn key_id(k: Val) -> str {
    return match k {
        IntV(n) => "i" + str(n)
        TextV(s) => "t" + s
        _ => ""
    }
}

fn is_int(k: Val) -> bool {
    return match k {
        IntV(_) => true
        _ => false
    }
}

fn kval(k: Val) -> big {
    return match k {
        IntV(n) => n
        _ => big(0)
    }
}

fn kstr(k: Val) -> str {
    return match k {
        TextV(s) => s
        _ => ""
    }
}

fn read_value(st: St, depth: int) -> Val {
    let tagpos = st.pos
    let tag = byte_at(st)
    let typ = tag >> 5
    let info = tag & 31
    st.values += 1
    if typ == 0 {
        let v = read_arg(st, info)
        st.total = st.total + v
        return IntV(v)
    }
    if typ == 1 {
        let v = big(-1) - read_arg(st, info)
        st.total = st.total + v
        return IntV(v)
    }
    if typ == 2 {
        let n = count_for(st, read_arg(st, info))
        let parts: [str] = []
        for i in range(n) {
            let b = st.data[st.pos + i]
            parts.append(f"{b:02x}")
        }
        st.pos += n
        let v = BytesV("".join(parts))
        st.strs.append(v)
        return v
    }
    if typ == 3 {
        let n = count_for(st, read_arg(st, info))
        let parts: [str] = []
        for i in range(n) {
            let c = st.data[st.pos + i]
            if c < 32 or c > 126 { fail_at(st.pos + i, "bad text") }
            parts.append(chr(c))
        }
        st.pos += n
        let v = TextV("".join(parts))
        st.strs.append(v)
        return v
    }
    if typ == 4 or typ == 5 {
        let nd = depth + 1
        if nd > 64 { fail_at(tagpos, "too deep") }
        if nd > st.maxd { st.maxd = nd }
        let a = read_arg(st, info)
        if typ == 4 {
            let items: [Val] = []
            while big(len(items)) < a {
                items.append(read_value(st, nd))
            }
            return ListV(items)
        }
        let entries: [(Val, Val)] = []
        let seen: {str} = set()
        while big(len(entries)) < a {
            let kpos = st.pos
            if st.pos < len(st.data) {
                let kt = st.data[st.pos] >> 5
                if kt != 0 and kt != 1 and kt != 3 { fail_at(kpos, "bad key") }
            }
            let k = read_value(st, nd)
            let kid = key_id(k)
            if kid in seen { fail_at(kpos, "duplicate key") }
            seen.add(kid)
            let val = read_value(st, nd)
            entries.append((k, val))
        }
        return MapV(entries)
    }
    if typ == 6 {
        let a = read_arg(st, info)
        if a > big(1000) { fail_at(tagpos, "bad scale") }
        let d = read_digits(st)
        return DecV(d, int(a))
    }
    if info == 0 { return BoolV(false) }
    if info == 1 { return BoolV(true) }
    if info == 2 { return NullV }
    if info == 3 {
        let r = read_varint(st)
        if r >= big(len(st.strs)) { fail_at(tagpos, "bad reference") }
        return st.strs[int(r)]
    }
    fail_at(tagpos, "bad simple value")
    return NullV
}

fn fmt_dec(d: big, sc: int) -> str {
    if sc == 0 { return str(d) }
    let neg = d < big(0)
    let s = str(d)
    if neg { s = s[1:] }
    while len(s) < sc + 1 { s = "0" + s }
    let ip = s[0:len(s) - sc]
    let fp = s[len(s) - sc:]
    let r = ip + "." + fp
    if neg { return "-" + r }
    return r
}

fn render_list(items: [Val], ind: int) -> str {
    if len(items) == 0 { return "[]" }
    let pad = " " * (ind + 2)
    let lines: [str] = ["["]
    for it in items {
        lines.append(pad + render(it, ind + 2))
    }
    lines.append(" " * ind + "]")
    return "\n".join(lines)
}

fn render_map(entries: [(Val, Val)], ind: int) -> str {
    if len(entries) == 0 { return "{}" }
    let ints: [(Val, Val)] = []
    let texts: [(Val, Val)] = []
    for k, v in entries {
        if is_int(k) { ints.append((k, v)) } else { texts.append((k, v)) }
    }
    ints.sort(key=p => kval(p.0))
    texts.sort(key=p => kstr(p.0))
    let all = ints + texts
    let pad = " " * (ind + 2)
    let lines: [str] = ["{"]
    for k, v in all {
        lines.append(pad + render(k, ind + 2) + ": " + render(v, ind + 2))
    }
    lines.append(" " * ind + "}")
    return "\n".join(lines)
}

fn render(v: Val, ind: int) -> str {
    return match v {
        IntV(n) => str(n)
        BytesV(h) => "<" + h + ">"
        TextV(s) => "\"" + s.replace("\\", "\\\\").replace("\"", "\\\"") + "\""
        ListV(items) => render_list(items, ind)
        MapV(entries) => render_map(entries, ind)
        DecV(d, sc) => fmt_dec(d, sc)
        BoolV(b) => "true" if b else "false"
        NullV => "null"
    }
}

fn hex_bytes(s: str) -> [int] {
    let out: [int] = []
    let i = 0
    while i + 1 < len(s) {
        out.append(int(s[i:i + 2], 16))
        i += 2
    }
    return out
}

fn main() {
    let lines = read_lines()
    let n = int(lines[0].strip())
    let out: [str] = []
    for k in range(n) {
        let line = ""
        if k + 1 < len(lines) { line = lines[k + 1].strip() }
        out.append(f"message {k + 1}:")
        let data = hex_bytes(line)
        let st = St(data, 0, [], 0, 0, big(0))
        try {
            let v = read_value(st, 0)
            if st.pos < len(data) { fail_at(st.pos, "trailing bytes") }
            out.append(render(v, 0))
            out.append(f"ok values={st.values} depth={st.maxd} sum={st.total}")
        } catch e {
            let parts = e.split("|", 1)
            out.append(f"error at byte {parts[0]}: {parts[1]}")
        }
    }
    print("\n".join(out))
}
```