```zepto
let data: [int] = []
let pos = 0
let strs: [str] = []
let vcount = 0
let maxdepth = 0
let total = big(0)
let errpos = 0
let hexd = "0123456789abcdef"

fn perr(p: int, msg: str) {
    errpos = p
    fail(msg)
}

fn nb() -> int {
    if pos >= len(data) { perr(len(data), "truncated") }
    let b = data[pos]
    pos += 1
    return b
}

fn fixed(k: int) -> big {
    let v = big(0)
    for _ in range(k) {
        v = v * big(256) + big(nb())
    }
    return v
}

fn varint() -> big {
    let start = pos
    let v = big(0)
    let mult = big(1)
    let count = 0
    let done = false
    while not done {
        let b = nb()
        v = v + big(b % 128) * mult
        mult = mult * big(128)
        count += 1
        if b < 128 {
            done = true
            if count > 1 and b == 0 { perr(start, "overlong varint") }
        }
    }
    return v
}

fn arg(info: int) -> big {
    if info < 28 { return big(info) }
    if info == 28 { return fixed(1) }
    if info == 29 { return fixed(2) }
    if info == 30 { return fixed(8) }
    return varint()
}

fn need_big(a: big) {
    if a > big(len(data) - pos) { perr(len(data), "truncated") }
}

fn count_of(a: big) -> int {
    if a > big(1000000000) { return 1000000000 }
    return int(a)
}

fn hexs(b: int) -> str {
    return hexd[b // 16] + hexd[b % 16]
}

fn pad(k: int) -> str {
    return " " * k
}

fn quote(s: str) -> str {
    return "\"" + s.replace("\\", "\\\\").replace("\"", "\\\"") + "\""
}

fn read_text(a: big) -> str {
    need_big(a)
    let L = int(a)
    let parts: [str] = []
    for i in range(L) {
        let b = data[pos + i]
        if b < 32 or b > 126 { perr(pos + i, "bad text") }
        parts.append(chr(b))
    }
    pos += L
    return "".join(parts)
}

fn read_bytes(a: big) -> str {
    need_big(a)
    let L = int(a)
    let parts: [str] = []
    for i in range(L) {
        parts.append(hexs(data[pos + i]))
    }
    pos += L
    return "<" + "".join(parts) + ">"
}

fn render_dec(dv: big, sc: int) -> str {
    let s = str(dv)
    let sign = ""
    if dv < big(0) {
        sign = "-"
        s = s[1:]
    }
    if sc == 0 { return sign + s }
    while len(s) < sc + 1 {
        s = "0" + s
    }
    let k = len(s) - sc
    return sign + s[:k] + "." + s[k:]
}

fn parse_value(d: int, ind: int) -> str {
    let tagpos = pos
    let b = nb()
    let typ = b // 32
    let info = b % 32
    vcount += 1
    if typ == 4 or typ == 5 {
        if d + 1 > 64 { perr(tagpos, "too deep") }
    }
    if typ == 0 {
        let a = arg(info)
        total = total + a
        return str(a)
    }
    if typ == 1 {
        let v = big(-1) - arg(info)
        total = total + v
        return str(v)
    }
    if typ == 2 {
        let s = read_bytes(arg(info))
        strs.append(s)
        return s
    }
    if typ == 3 {
        let s = quote(read_text(arg(info)))
        strs.append(s)
        return s
    }
    if typ == 4 {
        let depth = d + 1
        if depth > maxdepth { maxdepth = depth }
        let cnt = count_of(arg(info))
        if cnt == 0 { return "[]" }
        let out = "[\n"
        for _ in range(cnt) {
            let s = parse_value(depth, ind + 2)
            out += pad(ind + 2) + s + "\n"
        }
        return out + pad(ind) + "]"
    }
    if typ == 5 {
        let depth = d + 1
        if depth > maxdepth { maxdepth = depth }
        let cnt = count_of(arg(info))
        if cnt == 0 { return "{}" }
        let ints: [(big, str)] = []
        let texts: [(str, str)] = []
        let seen: {str} = set()
        for _ in range(cnt) {
            let kpos = pos
            let kb = nb()
            let kt = kb // 32
            let ki = kb % 32
            if kt != 0 and kt != 1 and kt != 3 { perr(kpos, "bad key") }
            vcount += 1
            if kt == 3 {
                let raw = read_text(arg(ki))
                strs.append(quote(raw))
                let ident = "t" + raw
                if ident in seen { perr(kpos, "duplicate key") }
                seen.add(ident)
                let v = parse_value(depth, ind + 2)
                texts.append((raw, pad(ind + 2) + quote(raw) + ": " + v + "\n"))
            } else {
                let kv = arg(ki)
                if kt == 1 { kv = big(-1) - kv }
                total = total + kv
                let ident = "i" + str(kv)
                if ident in seen { perr(kpos, "duplicate key") }
                seen.add(ident)
                let v = parse_value(depth, ind + 2)
                ints.append((kv, pad(ind + 2) + str(kv) + ": " + v + "\n"))
            }
        }
        ints.sort(key=e => e.0)
        texts.sort(key=e => e.0)
        let out = "{\n"
        for e in ints { out += e.1 }
        for e in texts { out += e.1 }
        return out + pad(ind) + "}"
    }
    if typ == 6 {
        let a = arg(info)
        if a > big(1000) { perr(tagpos, "bad scale") }
        let dpos = pos
        let db = nb()
        let dt = db // 32
        if dt != 0 and dt != 1 { perr(dpos, "bad digits") }
        let dv = arg(db % 32)
        if dt == 1 { dv = big(-1) - dv }
        return render_dec(dv, int(a))
    }
    # type 7
    if info == 0 { return "false" }
    if info == 1 { return "true" }
    if info == 2 { return "null" }
    if info == 3 {
        let r = varint()
        if r >= big(len(strs)) { perr(tagpos, "bad reference") }
        return strs[int(r)]
    }
    perr(tagpos, "bad simple value")
    return ""
}

fn to_bytes(s: str) -> [int] {
    let out: [int] = []
    for i in range(0, len(s), 2) {
        out.append(int(s[i:i + 2], 16))
    }
    return out
}

fn main() {
    let lines = read_lines()
    let cnt = int(lines[0].strip())
    for i in range(cnt) {
        let line = ""
        if i + 1 < len(lines) { line = lines[i + 1].strip() }
        print(f"message {i + 1}:")
        data = to_bytes(line)
        pos = 0
        strs = []
        vcount = 0
        maxdepth = 0
        total = big(0)
        try {
            let v = parse_value(0, 0)
            if pos < len(data) { perr(pos, "trailing bytes") }
            print(v)
            print(f"ok values={vcount} depth={maxdepth} sum={total}")
        } catch e {
            print(f"error at byte {errpos}: {e}")
        }
    }
}
```