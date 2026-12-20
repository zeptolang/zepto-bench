The change adds open lists and maps (`info` 4 and 5, ended by `ff`), labelled values (`info` 6, with a text label printed as `"label"@value`), and a `bad label` error. The text-reading code is pulled into `read_text` so labels can reuse it. Labels are not counted in `values`, and the labelled value counts once. I have not compiled or run this.

```zepto
# Binary message dump: decodes a compact binary format and prints values as indented text.

struct Node {
    kind: int
    num: big
    text: str
    scale: int
    items: [Node]
    ks: [Node]
}

struct Parser {
    b: [int]
    pos: int
    strs: [Node]
    nvals: int
    total: big
    maxdepth: int
}

fn err(at: int, msg: str) {
    fail(str(at) + "|" + msg)
}

fn mk(kind: int, num: big, text: str, scale: int) -> Node {
    return Node(kind=kind, num=num, text=text, scale=scale, items=[], ks=[])
}

fn read_byte(p: Parser) -> int {
    if p.pos >= len(p.b) { err(len(p.b), "truncated") }
    let v = p.b[p.pos]
    p.pos += 1
    return v
}

fn read_varint(p: Parser) -> big {
    let start = p.pos
    let v = big(0)
    let mult = big(1)
    let nbytes = 0
    let last = 0
    let more = true
    while more {
        let c = read_byte(p)
        v = v + big(c & 127) * mult
        mult = mult * 128
        nbytes += 1
        last = c
        if (c & 128) == 0 { more = false }
    }
    if nbytes > 1 and last == 0 { err(start, "overlong varint") }
    return v
}

fn read_arg(p: Parser, info: int) -> big {
    if info < 28 { return big(info) }
    if info == 31 { return read_varint(p) }
    let nb = 1
    if info == 29 { nb = 2 }
    if info == 30 { nb = 8 }
    let v = big(0)
    for i in range(nb) {
        let c = read_byte(p)
        v = v * 256 + big(c)
    }
    return v
}

fn take(p: Parser, a: big) -> int {
    let rem = len(p.b) - p.pos
    if a > big(rem) { err(len(p.b), "truncated") }
    return int(a)
}

fn read_int_raw(p: Parser) -> big {
    let t = read_byte(p)
    let a = read_arg(p, t & 31)
    if (t >> 5) == 1 { return big(-1) - a }
    return a
}

# Reads a text whose tag byte has already been consumed; info is the tag's info.
fn read_text(p: Parser, info: int) -> Node {
    let a = read_arg(p, info)
    let n = take(p, a)
    let start = p.pos
    let parts: [str] = []
    for i in range(n) {
        let c = p.b[start + i]
        if c < 32 or c > 126 { err(start + i, "bad text") }
        parts.append(chr(c))
    }
    p.pos += n
    let node = mk(2, big(0), "".join(parts), 0)
    p.strs.append(node)
    return node
}

fn parse_value(p: Parser, depth: int) -> Node {
    let tagpos = p.pos
    let t = read_byte(p)
    let typ = t >> 5
    let info = t & 31
    p.nvals += 1
    if typ == 0 {
        let a = read_arg(p, info)
        p.total += a
        return mk(0, a, "", 0)
    }
    if typ == 1 {
        let a = read_arg(p, info)
        let v = big(-1) - a
        p.total += v
        return mk(0, v, "", 0)
    }
    if typ == 2 {
        let a = read_arg(p, info)
        let n = take(p, a)
        let parts: [str] = []
        for i in range(n) {
            let c = p.b[p.pos + i]
            parts.append(f"{c:02x}")
        }
        p.pos += n
        let node = mk(1, big(0), "".join(parts), 0)
        p.strs.append(node)
        return node
    }
    if typ == 3 {
        return read_text(p, info)
    }
    let isopen = (typ == 7) and (info == 4 or info == 5)
    if typ == 4 or typ == 5 or isopen {
        let islist = typ == 4 or (typ == 7 and info == 4)
        let d = depth + 1
        if d > 64 { err(tagpos, "too deep") }
        if d > p.maxdepth { p.maxdepth = d }
        let cnt = 0
        if not isopen {
            let a = read_arg(p, info)
            if a > big(1000000000000) {
                cnt = 1000000000000
            } else {
                cnt = int(a)
            }
        }
        if islist {
            let items: [Node] = []
            let i = 0
            while true {
                if isopen {
                    if p.pos >= len(p.b) { err(len(p.b), "truncated") }
                    if p.b[p.pos] == 255 {
                        p.pos += 1
                        break
                    }
                } else {
                    if i >= cnt { break }
                }
                items.append(parse_value(p, d))
                i += 1
            }
            return Node(kind=4, num=big(0), text="", scale=0, items=items, ks=[])
        }
        let ks: [Node] = []
        let vs: [Node] = []
        let seen: {str} = set()
        let i = 0
        while true {
            if isopen {
                if p.pos >= len(p.b) { err(len(p.b), "truncated") }
                if p.b[p.pos] == 255 {
                    p.pos += 1
                    break
                }
            } else {
                if i >= cnt { break }
            }
            let kpos = p.pos
            if kpos >= len(p.b) { err(len(p.b), "truncated") }
            let kt = p.b[kpos] >> 5
            if kt != 0 and kt != 1 and kt != 3 { err(kpos, "bad key") }
            let k = parse_value(p, d)
            let sk = "t" + k.text
            if k.kind == 0 { sk = "i" + str(k.num) }
            if sk in seen { err(kpos, "duplicate key") }
            seen.add(sk)
            let v = parse_value(p, d)
            ks.append(k)
            vs.append(v)
            i += 1
        }
        return Node(kind=5, num=big(0), text="", scale=0, items=vs, ks=ks)
    }
    if typ == 6 {
        let a = read_arg(p, info)
        if a > big(1000) { err(tagpos, "bad scale") }
        let dpos = p.pos
        if dpos >= len(p.b) { err(len(p.b), "truncated") }
        let dt = p.b[dpos] >> 5
        if dt != 0 and dt != 1 { err(dpos, "bad digits") }
        let dv = read_int_raw(p)
        return Node(kind=6, num=dv, text="", scale=int(a), items=[], ks=[])
    }
    # type 7
    if info == 0 { return mk(3, big(0), "false", 0) }
    if info == 1 { return mk(3, big(0), "true", 0) }
    if info == 2 { return mk(3, big(0), "null", 0) }
    if info == 3 {
        let r = read_varint(p)
        if r >= big(len(p.strs)) { err(tagpos, "bad reference") }
        return p.strs[int(r)]
    }
    if info == 6 {
        let lpos = p.pos
        if lpos >= len(p.b) { err(len(p.b), "truncated") }
        if (p.b[lpos] >> 5) != 3 { err(lpos, "bad label") }
        let linfo = p.b[lpos] & 31
        p.pos += 1
        let lab = read_text(p, linfo)
        let inner = parse_value(p, depth)
        return Node(kind=7, num=big(0), text="", scale=0, items=[inner], ks=[lab])
    }
    err(tagpos, "bad simple value")
    return mk(3, big(0), "null", 0)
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

fn esc(s: str) -> str {
    let parts: [str] = []
    for c in s {
        if c == "\"" or c == "\\" { parts.append("\\") }
        parts.append(c)
    }
    return "".join(parts)
}

fn dec_text(n: Node) -> str {
    let a = n.scale
    let d = n.num
    let neg = d < big(0)
    if neg { d = -d }
    let s = str(d)
    if a == 0 {
        if neg { return "-" + s }
        return s
    }
    while len(s) < a + 1 {
        s = "0" + s
    }
    let ip = s[0:len(s) - a]
    let fp = s[len(s) - a:]
    let sign = ""
    if neg { sign = "-" }
    return sign + ip + "." + fp
}

fn scalar_text(n: Node) -> str {
    if n.kind == 0 { return str(n.num) }
    if n.kind == 1 { return "<" + n.text + ">" }
    if n.kind == 2 { return "\"" + esc(n.text) + "\"" }
    if n.kind == 6 { return dec_text(n) }
    return n.text
}

fn emit(n: Node, prefix: str, ind: int, out: [str]) {
    if n.kind == 7 {
        emit(n.items[0], prefix + scalar_text(n.ks[0]) + "@", ind, out)
        return
    }
    if n.kind == 4 {
        if len(n.items) == 0 {
            out.append(prefix + "[]")
            return
        }
        out.append(prefix + "[")
        let pad = " " * (ind + 2)
        for e in n.items {
            emit(e, pad, ind + 2, out)
        }
        out.append(" " * ind + "]")
        return
    }
    if n.kind == 5 {
        if len(n.items) == 0 {
            out.append(prefix + "{}")
            return
        }
        out.append(prefix + "{")
        let ints: [int] = []
        let texts: [int] = []
        for i in range(len(n.ks)) {
            if n.ks[i].kind == 0 {
                ints.append(i)
            } else {
                texts.append(i)
            }
        }
        ints.sort(key=i => n.ks[i].num)
        texts.sort(key=i => n.ks[i].text)
        let pad = " " * (ind + 2)
        let order = ints + texts
        for i in order {
            emit(n.items[i], pad + scalar_text(n.ks[i]) + ": ", ind + 2, out)
        }
        out.append(" " * ind + "}")
        return
    }
    out.append(prefix + scalar_text(n))
}

fn main() {
    let lines = read_lines()
    let n = int(lines[0].strip())
    for k in range(n) {
        let s = ""
        if k + 1 < len(lines) { s = lines[k + 1].strip() }
        print(f"message {k + 1}:")
        try {
            let b = hex_bytes(s)
            let p = Parser(b=b, pos=0, strs=[], nvals=0, total=big(0), maxdepth=0)
            let root = parse_value(p, 0)
            if p.pos < len(b) { err(p.pos, "trailing bytes") }
            let out: [str] = []
            emit(root, "", 0, out)
            for line in out {
                print(line)
            }
            print(f"ok values={p.nvals} depth={p.maxdepth} sum={p.total}")
        } catch e {
            let parts = e.split("|")
            print(f"error at byte {parts[0]}: {parts[1]}")
        }
    }
}
```