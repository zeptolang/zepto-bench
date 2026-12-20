```zepto
struct Node {
    kind: int = 0
    neg: bool = false
    mag: big = 0
    scale: int = 0
    raw: str = ""
    word: str = ""
    items: [Node] = []
    vals: [Node] = []
}

struct Dec {
    bs: [int] = []
    pos: int = 0
    strs: [Node] = []
    count: int = 0
    maxd: int = 0
    sum: big = 0
}

fn perr(p: int, msg: str) {
    fail(str(p) + "|" + msg)
}

fn hv(c: str) -> int {
    let o = ord(c)
    if o >= 97 {
        return o - 87
    }
    if o >= 65 {
        return o - 55
    }
    return o - 48
}

fn hexbyte(b: int) -> str {
    let h = "0123456789abcdef"
    return h[b // 16] + h[b % 16]
}

fn byte_at(d: Dec) -> int {
    if d.pos >= len(d.bs) {
        perr(len(d.bs), "truncated")
    }
    let c = d.bs[d.pos]
    d.pos = d.pos + 1
    return c
}

fn read_be(d: Dec, n: int) -> big {
    let v: big = 0
    for i in range(n) {
        v = v * 256 + byte_at(d)
    }
    return v
}

fn read_varint(d: Dec) -> big {
    let start = d.pos
    let v: big = 0
    let p: big = 1
    let nb = 0
    let last = 0
    while true {
        let c = byte_at(d)
        nb = nb + 1
        v = v + (c % 128) * p
        last = c
        if c < 128 {
            break
        }
        p = p * 128
    }
    if nb > 1 and last == 0 {
        perr(start, "overlong varint")
    }
    return v
}

fn read_arg(d: Dec, info: int) -> big {
    if info < 28 {
        let v: big = info
        return v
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

fn keystr(n: Node) -> str {
    if n.kind == 0 {
        if n.neg {
            return "i-" + str(n.mag)
        }
        return "i" + str(n.mag)
    }
    return "t" + n.raw
}

fn decode_key(d: Dec, parent: int) -> Node {
    if d.pos < len(d.bs) {
        let kt = d.bs[d.pos] // 32
        if kt != 0 and kt != 1 and kt != 3 {
            perr(d.pos, "bad key")
        }
    }
    return decode_value(d, parent)
}

fn decode_value(d: Dec, parent: int) -> Node {
    let start = d.pos
    let tag = byte_at(d)
    let t = tag // 32
    let info = tag % 32
    d.count = d.count + 1
    let my = parent + 1
    if (t == 4 or t == 5) and my > 64 {
        perr(start, "too deep")
    }
    if t == 7 {
        if info == 0 {
            return Node(kind=6, word="false")
        }
        if info == 1 {
            return Node(kind=6, word="true")
        }
        if info == 2 {
            return Node(kind=6, word="null")
        }
        if info == 3 {
            let r = read_varint(d)
            if r >= len(d.strs) {
                perr(start, "bad reference")
            }
            return d.strs[int(r)]
        }
        perr(start, "bad simple value")
    }
    let a = read_arg(d, info)
    if t == 0 {
        d.sum = d.sum + a
        return Node(kind=0, mag=a)
    }
    if t == 1 {
        let m = a + 1
        d.sum = d.sum - m
        return Node(kind=0, neg=true, mag=m)
    }
    if t == 2 or t == 3 {
        if a > len(d.bs) - d.pos {
            perr(len(d.bs), "truncated")
        }
        let n = int(a)
        if t == 2 {
            let hparts: [str] = []
            for i in range(n) {
                hparts.append(hexbyte(d.bs[d.pos + i]))
            }
            d.pos = d.pos + n
            let bnode = Node(kind=1, raw="".join(hparts))
            d.strs.append(bnode)
            return bnode
        }
        let tparts: [str] = []
        for i in range(n) {
            let c = d.bs[d.pos + i]
            if c < 32 or c > 126 {
                perr(d.pos + i, "bad text")
            }
            tparts.append(chr(c))
        }
        d.pos = d.pos + n
        let tn = Node(kind=2, raw="".join(tparts))
        d.strs.append(tn)
        return tn
    }
    if t == 4 {
        if my > d.maxd {
            d.maxd = my
        }
        let node = Node(kind=3)
        let k: big = 0
        while k < a {
            node.items.append(decode_value(d, my))
            k = k + 1
        }
        return node
    }
    if t == 5 {
        if my > d.maxd {
            d.maxd = my
        }
        let node = Node(kind=4)
        let seen: {str: bool} = {}
        let k: big = 0
        while k < a {
            let kp = d.pos
            let key = decode_key(d, my)
            let ks = keystr(key)
            if ks in seen {
                perr(kp, "duplicate key")
            }
            seen[ks] = true
            let val = decode_value(d, my)
            node.items.append(key)
            node.vals.append(val)
            k = k + 1
        }
        return node
    }
    if t == 6 {
        if a > 1000 {
            perr(start, "bad scale")
        }
        let dp = d.pos
        let dtag = byte_at(d)
        let dt = dtag // 32
        if dt != 0 and dt != 1 {
            perr(dp, "bad digits")
        }
        let da = read_arg(d, dtag % 32)
        let node = Node(kind=5, scale=int(a))
        if dt == 0 {
            node.mag = da
        } else {
            node.neg = true
            node.mag = da + 1
        }
        return node
    }
    return Node()
}

fn sign_str(neg: bool) -> str {
    if neg {
        return "-"
    }
    return ""
}

fn escape(s: str) -> str {
    let parts: [str] = []
    for c in s {
        if c == "\"" or c == "\\" {
            parts.append("\\")
        }
        parts.append(c)
    }
    return "".join(parts)
}

fn sval(n: Node) -> big {
    if n.neg {
        return 0 - n.mag
    }
    return n.mag
}

fn render(n: Node, ind: int) -> str {
    if n.kind == 0 {
        return sign_str(n.neg) + str(n.mag)
    }
    if n.kind == 1 {
        return "<" + n.raw + ">"
    }
    if n.kind == 2 {
        return "\"" + escape(n.raw) + "\""
    }
    if n.kind == 6 {
        return n.word
    }
    if n.kind == 5 {
        let s = str(n.mag)
        let sg = sign_str(n.neg)
        if n.scale == 0 {
            return sg + s
        }
        while len(s) < n.scale + 1 {
            s = "0" + s
        }
        let cut = len(s) - n.scale
        return sg + s[0:cut] + "." + s[cut:len(s)]
    }
    let pad = " " * (ind + 2)
    if n.kind == 3 {
        if len(n.items) == 0 {
            return "[]"
        }
        let r = "[\n"
        for it in n.items {
            r += pad + render(it, ind + 2) + "\n"
        }
        return r + " " * ind + "]"
    }
    if len(n.items) == 0 {
        return "{}"
    }
    let ints: [int] = []
    let texts: [int] = []
    for i in range(len(n.items)) {
        if n.items[i].kind == 0 {
            ints.append(i)
        } else {
            texts.append(i)
        }
    }
    ints.sort(key=i => sval(n.items[i]))
    texts.sort(key=i => n.items[i].raw)
    let r = "{\n"
    for i in ints {
        r += pad + render(n.items[i], ind + 2) + ": " + render(n.vals[i], ind + 2) + "\n"
    }
    for i in texts {
        r += pad + render(n.items[i], ind + 2) + ": " + render(n.vals[i], ind + 2) + "\n"
    }
    return r + " " * ind + "}"
}

fn main() {
    let lines = read_lines()
    let n = int(lines[0].strip())
    for k in range(n) {
        let s = ""
        if k + 1 < len(lines) {
            s = lines[k + 1].strip()
        }
        print("message " + str(k + 1) + ":")
        let bs: [int] = []
        let i = 0
        while i + 1 < len(s) {
            bs.append(hv(s[i]) * 16 + hv(s[i + 1]))
            i = i + 2
        }
        let d = Dec(bs=bs)
        try {
            let root = decode_value(d, 0)
            if d.pos < len(bs) {
                perr(d.pos, "trailing bytes")
            }
            print(render(root, 0))
            print("ok values=" + str(d.count) + " depth=" + str(d.maxd) + " sum=" + str(d.sum))
        } catch e {
            let parts = e.split("|")
            print("error at byte " + parts[0] + ": " + parts[1])
        }
    }
}
```