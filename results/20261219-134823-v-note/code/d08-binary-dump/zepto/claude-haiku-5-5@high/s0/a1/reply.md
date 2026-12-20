```zepto
struct Node { kind: int, num: big, scale: int, text: str, items: [Node], ks: [Node] }

struct Dec { data: [int], pos: int, strs: [Node], nvals: int, total: big, maxdepth: int }

fn mk(kind: int, num: big, scale: int, text: str) -> Node {
    let e1: [Node] = []
    let e2: [Node] = []
    return Node(kind, num, scale, text, e1, e2)
}

fn mkc(kind: int, items: [Node], ks: [Node]) -> Node {
    return Node(kind, big(0), 0, "", items, ks)
}

fn fail_at(p: int, msg: str) {
    fail(str(p) + "|" + msg)
}

fn peek(d: Dec) -> int {
    if d.pos >= len(d.data) { fail_at(len(d.data), "truncated") }
    return d.data[d.pos]
}

fn read_byte(d: Dec) -> int {
    let b = peek(d)
    d.pos += 1
    return b
}

fn varint(d: Dec) -> big {
    let start = d.pos
    let v = big(0)
    let mult = big(1)
    let last = 0
    let cnt = 0
    let more = true
    while more {
        let b = read_byte(d)
        v += big(b & 127) * mult
        mult = mult * 128
        last = b
        cnt += 1
        if (b & 128) == 0 { more = false }
    }
    if cnt > 1 and last == 0 { fail_at(start, "overlong varint") }
    return v
}

fn read_be(d: Dec, k: int) -> big {
    let v = big(0)
    for i in range(k) {
        v = v * 256 + big(read_byte(d))
    }
    return v
}

fn read_arg(d: Dec, info: int) -> big {
    if info <= 27 { return big(info) }
    if info == 28 { return read_be(d, 1) }
    if info == 29 { return read_be(d, 2) }
    if info == 30 { return read_be(d, 8) }
    return varint(d)
}

fn need(d: Dec, a: big) -> int {
    let rem = big(len(d.data) - d.pos)
    if a > rem { fail_at(len(d.data), "truncated") }
    return int(a)
}

fn parse_value(d: Dec, parent: int) -> Node {
    let tp = d.pos
    let tag = read_byte(d)
    let typ = tag >> 5
    let info = tag & 31
    d.nvals += 1
    if typ <= 1 {
        let a = read_arg(d, info)
        if typ == 0 {
            d.total += a
            return mk(0, a, 0, "")
        }
        let v = big(-1) - a
        d.total += v
        return mk(0, v, 0, "")
    }
    if typ == 2 {
        let a = read_arg(d, info)
        let n = need(d, a)
        let hx = "0123456789abcdef"
        let parts: [str] = []
        for i in range(d.pos, d.pos + n) {
            let b = d.data[i]
            parts.append(hx[b // 16] + hx[b % 16])
        }
        d.pos += n
        let node = mk(1, big(0), 0, "".join(parts))
        d.strs.append(node)
        return node
    }
    if typ == 3 {
        let a = read_arg(d, info)
        let n = need(d, a)
        let parts: [str] = []
        for i in range(d.pos, d.pos + n) {
            let b = d.data[i]
            if b < 32 or b > 126 { fail_at(i, "bad text") }
            parts.append(chr(b))
        }
        d.pos += n
        let node = mk(2, big(0), 0, "".join(parts))
        d.strs.append(node)
        return node
    }
    if typ == 4 {
        let dep = parent + 1
        if dep > 64 { fail_at(tp, "too deep") }
        if dep > d.maxdepth { d.maxdepth = dep }
        let a = read_arg(d, info)
        let items: [Node] = []
        while big(len(items)) < a {
            items.append(parse_value(d, dep))
        }
        let ks: [Node] = []
        return mkc(3, items, ks)
    }
    if typ == 5 {
        let dep = parent + 1
        if dep > 64 { fail_at(tp, "too deep") }
        if dep > d.maxdepth { d.maxdepth = dep }
        let a = read_arg(d, info)
        let ks: [Node] = []
        let vs: [Node] = []
        let seen: {str} = set()
        while big(len(ks)) < a {
            let kp = d.pos
            let kt = peek(d) >> 5
            if kt != 0 and kt != 1 and kt != 3 { fail_at(kp, "bad key") }
            let k = parse_value(d, dep)
            let ident = ""
            if k.kind == 0 {
                ident = "i" + str(k.num)
            } else {
                ident = "t" + k.text
            }
            if ident in seen { fail_at(kp, "duplicate key") }
            seen.add(ident)
            let v = parse_value(d, dep)
            ks.append(k)
            vs.append(v)
        }
        return mkc(4, vs, ks)
    }
    if typ == 6 {
        let a = read_arg(d, info)
        if a > big(1000) { fail_at(tp, "bad scale") }
        let dp = d.pos
        let dt = peek(d) >> 5
        if dt != 0 and dt != 1 { fail_at(dp, "bad digits") }
        let dtag = read_byte(d)
        let digits = read_arg(d, dtag & 31)
        if dt == 1 { digits = big(-1) - digits }
        return mk(5, digits, int(a), "")
    }
    if info == 0 { return mk(6, big(0), 0, "false") }
    if info == 1 { return mk(6, big(0), 0, "true") }
    if info == 2 { return mk(6, big(0), 0, "null") }
    if info == 3 {
        let r = varint(d)
        if r >= big(len(d.strs)) { fail_at(tp, "bad reference") }
        return d.strs[int(r)]
    }
    fail_at(tp, "bad simple value")
    return mk(6, big(0), 0, "null")
}

fn esc(s: str) -> str {
    return s.replace("\\", "\\\\").replace("\"", "\\\"")
}

fn show_dec(v: big, a: int) -> str {
    let neg = v < big(0)
    let s = str(abs(v))
    let body = s
    if a > 0 {
        while len(s) <= a { s = "0" + s }
        body = s[0:len(s) - a] + "." + s[len(s) - a:]
    }
    if neg { return "-" + body }
    return body
}

fn show(n: Node, ind: int) -> str {
    if n.kind == 0 { return str(n.num) }
    if n.kind == 1 { return "<" + n.text + ">" }
    if n.kind == 2 { return "\"" + esc(n.text) + "\"" }
    if n.kind == 5 { return show_dec(n.num, n.scale) }
    if n.kind == 6 { return n.text }
    if n.kind == 3 {
        if len(n.items) == 0 { return "[]" }
        let pad = " " * (ind + 2)
        let parts: [str] = []
        for it in n.items {
            parts.append(pad + show(it, ind + 2))
        }
        return "[\n" + "\n".join(parts) + "\n" + " " * ind + "]"
    }
    if len(n.ks) == 0 { return "{}" }
    let ints: [int] = []
    let texts: [int] = []
    for j in range(len(n.ks)) {
        if n.ks[j].kind == 0 {
            ints.append(j)
        } else {
            texts.append(j)
        }
    }
    ints.sort(key=j => n.ks[j].num)
    texts.sort(key=j => n.ks[j].text)
    let order = ints + texts
    let pad = " " * (ind + 2)
    let parts: [str] = []
    for j in order {
        parts.append(pad + show(n.ks[j], ind + 2) + ": " + show(n.items[j], ind + 2))
    }
    return "{\n" + "\n".join(parts) + "\n" + " " * ind + "}"
}

fn hexval(c: str) -> int {
    return "0123456789abcdef".find(c.lower())
}

fn to_bytes(s: str) -> [int] {
    let out: [int] = []
    let i = 0
    while i + 1 < len(s) {
        out.append(hexval(s[i]) * 16 + hexval(s[i + 1]))
        i += 2
    }
    return out
}

fn main() {
    let lines = read_lines()
    let n = int(lines[0].strip())
    for k in range(1, n + 1) {
        let line = ""
        if k < len(lines) { line = lines[k].strip() }
        let data = to_bytes(line)
        print(f"message {k}:")
        try {
            let strs: [Node] = []
            let d = Dec(data, 0, strs, 0, big(0), 0)
            let root = parse_value(d, 0)
            if d.pos < len(data) { fail_at(d.pos, "trailing bytes") }
            print(show(root, 0))
            print(f"ok values={d.nvals} depth={d.maxdepth} sum={d.total}")
        } catch e {
            let parts = e.split("|")
            let p = parts[0]
            let msg = parts[1]
            print(f"error at byte {p}: {msg}")
        }
    }
}
```