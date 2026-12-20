```zepto
# JSON validator and canonicalizer.
# Pass 1: strict recursive-descent parse into a tree. A syntax error is raised
# with fail("S<offset>"), where the offset is the first byte that cannot continue
# a valid JSON text (or the input length). Unpaired surrogates and duplicate keys
# are recorded during the parse, which visits positions in increasing order.
# Pass 2: print SURROGATE / DUPLICATE, or the canonical form.

struct Node {
    kind: int               # 0 null, 1 true, 2 false, 3 number, 4 string, 5 array, 6 object
    text: str = ""          # number literal, or decoded string
    items: [Node] = []
    keys: [str] = []        # decoded keys, parallel to items for objects
}

struct P {
    s: str
    bs: [int]
    n: int
    pos: int = 0
    surr: int = -1
    dupflag: bool = false
    dup: str = ""
}

fn fail_at(pos: int) {
    fail("S" + str(pos))
}

fn is_digit(b: int) -> bool {
    return b >= 48 and b <= 57
}

fn hexval(b: int) -> int {
    if b >= 48 and b <= 57 { return b - 48 }
    if b >= 97 and b <= 102 { return b - 87 }
    if b >= 65 and b <= 70 { return b - 55 }
    return -1
}

# Reads 4 hex digits starting at q; fails at the first bad position.
fn hex4(p: P, q: int) -> int {
    let val = 0
    for k in range(4) {
        let r = q + k
        if r >= p.n { fail_at(r) }
        let h = hexval(p.bs[r])
        if h < 0 { fail_at(r) }
        val = val * 16 + h
    }
    return val
}

# Reads 4 hex digits at q without failing; -1 if not possible.
fn peek_hex4(p: P, q: int) -> int {
    if q + 4 > p.n { return -1 }
    let val = 0
    for k in range(4) {
        let h = hexval(p.bs[q + k])
        if h < 0 { return -1 }
        val = val * 16 + h
    }
    return val
}

# At p.pos (just after an escape): is there a \uDC00..\uDFFF escape here?
fn peek_low(p: P) -> int {
    if p.pos + 1 >= p.n { return -1 }
    if p.bs[p.pos] != 92 or p.bs[p.pos + 1] != 117 { return -1 }
    let w = peek_hex4(p, p.pos + 2)
    if w >= 0xDC00 and w <= 0xDFFF { return w }
    return -1
}

fn mark_surr(p: P, bpos: int) {
    if p.surr < 0 { p.surr = bpos }
}

fn ws(p: P) {
    while p.pos < p.n {
        let c = p.bs[p.pos]
        if c == 32 or c == 9 or c == 10 {
            p.pos += 1
        } else {
            break
        }
    }
}

fn keyword(p: P, w: str) {
    let wb = w.bytes()
    for k in range(len(wb)) {
        if p.pos >= p.n or p.bs[p.pos] != wb[k] { fail_at(p.pos) }
        p.pos += 1
    }
}

fn parse_number(p: P) -> str {
    let start = p.pos
    if p.bs[p.pos] == 45 { p.pos += 1 }
    if p.pos >= p.n { fail_at(p.pos) }
    let c = p.bs[p.pos]
    if c == 48 {
        p.pos += 1
    } elif c >= 49 and c <= 57 {
        while p.pos < p.n and is_digit(p.bs[p.pos]) { p.pos += 1 }
    } else {
        fail_at(p.pos)
    }
    if p.pos < p.n and p.bs[p.pos] == 46 {
        p.pos += 1
        if p.pos >= p.n or not is_digit(p.bs[p.pos]) { fail_at(p.pos) }
        while p.pos < p.n and is_digit(p.bs[p.pos]) { p.pos += 1 }
    }
    if p.pos < p.n and (p.bs[p.pos] == 101 or p.bs[p.pos] == 69) {
        p.pos += 1
        if p.pos < p.n and (p.bs[p.pos] == 43 or p.bs[p.pos] == 45) { p.pos += 1 }
        if p.pos >= p.n or not is_digit(p.bs[p.pos]) { fail_at(p.pos) }
        while p.pos < p.n and is_digit(p.bs[p.pos]) { p.pos += 1 }
    }
    return p.s[start:p.pos]
}

fn parse_string(p: P) -> str {
    # p.pos is at the opening quote
    p.pos += 1
    let parts: [str] = []
    let run = p.pos
    while true {
        if p.pos >= p.n { fail_at(p.pos) }
        let c = p.bs[p.pos]
        if c == 34 {
            if p.pos > run { parts.append(p.s[run:p.pos]) }
            p.pos += 1
            break
        }
        if c < 32 { fail_at(p.pos) }
        if c != 92 {
            p.pos += 1
            continue
        }
        if p.pos > run { parts.append(p.s[run:p.pos]) }
        let bpos = p.pos
        p.pos += 1
        if p.pos >= p.n { fail_at(p.pos) }
        let e = p.bs[p.pos]
        if e == 117 {
            # \uXXXX ; p.pos is at 'u'
            let v = hex4(p, p.pos + 1)
            p.pos += 5
            if v >= 0xD800 and v <= 0xDBFF {
                let w = peek_low(p)
                if w >= 0 {
                    p.pos += 6
                    parts.append(chr(0x10000 + (v - 0xD800) * 0x400 + (w - 0xDC00)))
                } else {
                    mark_surr(p, bpos)
                    parts.append("?")
                }
            } elif v >= 0xDC00 and v <= 0xDFFF {
                mark_surr(p, bpos)
                parts.append("?")
            } else {
                parts.append(chr(v))
            }
        } else {
            if e == 34 {
                parts.append("\"")
            } elif e == 92 {
                parts.append("\\")
            } elif e == 47 {
                parts.append("/")
            } elif e == 98 {
                parts.append(chr(8))
            } elif e == 102 {
                parts.append(chr(12))
            } elif e == 110 {
                parts.append(chr(10))
            } elif e == 114 {
                parts.append(chr(13))
            } elif e == 116 {
                parts.append(chr(9))
            } else {
                fail_at(p.pos)
            }
            p.pos += 1
        }
        run = p.pos
    }
    return "".join(parts)
}

fn parse_object(p: P) -> Node {
    p.pos += 1
    let node = Node(kind=6)
    ws(p)
    if p.pos < p.n and p.bs[p.pos] == 125 {
        p.pos += 1
        return node
    }
    let seen: {str} = set()
    while true {
        if p.pos >= p.n or p.bs[p.pos] != 34 { fail_at(p.pos) }
        let key = parse_string(p)
        if key in seen {
            if not p.dupflag {
                p.dupflag = true
                p.dup = key
            }
        }
        seen.add(key)
        node.keys.append(key)
        ws(p)
        if p.pos >= p.n or p.bs[p.pos] != 58 { fail_at(p.pos) }
        p.pos += 1
        ws(p)
        node.items.append(parse_value(p))
        ws(p)
        if p.pos < p.n and p.bs[p.pos] == 44 {
            p.pos += 1
            ws(p)
            continue
        }
        if p.pos < p.n and p.bs[p.pos] == 125 {
            p.pos += 1
            break
        }
        fail_at(p.pos)
    }
    return node
}

fn parse_array(p: P) -> Node {
    p.pos += 1
    let node = Node(kind=5)
    ws(p)
    if p.pos < p.n and p.bs[p.pos] == 93 {
        p.pos += 1
        return node
    }
    while true {
        node.items.append(parse_value(p))
        ws(p)
        if p.pos < p.n and p.bs[p.pos] == 44 {
            p.pos += 1
            ws(p)
            continue
        }
        if p.pos < p.n and p.bs[p.pos] == 93 {
            p.pos += 1
            break
        }
        fail_at(p.pos)
    }
    return node
}

fn parse_value(p: P) -> Node {
    if p.pos >= p.n { fail_at(p.pos) }
    let c = p.bs[p.pos]
    if c == 123 { return parse_object(p) }
    if c == 91 { return parse_array(p) }
    if c == 34 {
        let t = parse_string(p)
        return Node(kind=4, text=t)
    }
    if c == 116 {
        keyword(p, "true")
        return Node(kind=1)
    }
    if c == 102 {
        keyword(p, "false")
        return Node(kind=2)
    }
    if c == 110 {
        keyword(p, "null")
        return Node(kind=0)
    }
    if c == 45 or (c >= 48 and c <= 57) {
        let t = parse_number(p)
        return Node(kind=3, text=t)
    }
    fail_at(p.pos)
    return Node(kind=0)
}

fn parse_text(p: P) -> Node {
    ws(p)
    let v = parse_value(p)
    ws(p)
    if p.pos != p.n { fail_at(p.pos) }
    return v
}

# Canonical JSON string literal for a decoded string.
fn enc(s: str) -> str {
    let out: [str] = ["\""]
    for c in s {
        let k = ord(c)
        if k == 34 {
            out.append("\\\"")
        } elif k == 92 {
            out.append("\\\\")
        } elif k == 8 {
            out.append("\\b")
        } elif k == 12 {
            out.append("\\f")
        } elif k == 10 {
            out.append("\\n")
        } elif k == 13 {
            out.append("\\r")
        } elif k == 9 {
            out.append("\\t")
        } elif k < 32 {
            out.append("\\u00" + f"{k:02x}")
        } else {
            out.append(c)
        }
    }
    out.append("\"")
    return "".join(out)
}

fn emit(node: Node, out: [str]) {
    if node.kind == 0 {
        out.append("null")
    } elif node.kind == 1 {
        out.append("true")
    } elif node.kind == 2 {
        out.append("false")
    } elif node.kind == 3 {
        out.append(node.text)
    } elif node.kind == 4 {
        out.append(enc(node.text))
    } elif node.kind == 5 {
        out.append("[")
        for i in range(len(node.items)) {
            if i > 0 { out.append(",") }
            emit(node.items[i], out)
        }
        out.append("]")
    } else {
        out.append("{")
        let where: {str: int} = {}
        for i in range(len(node.keys)) {
            where[node.keys[i]] = i
        }
        let ks = sorted(node.keys)
        for j in range(len(ks)) {
            if j > 0 { out.append(",") }
            let k = ks[j]
            out.append(enc(k))
            out.append(":")
            emit(node.items[where[k]], out)
        }
        out.append("}")
    }
}

fn main() {
    let s = read_all()
    let bs = s.bytes()
    let p = P(s=s, bs=bs, n=len(bs))
    let root = Node(kind=0)
    let bad = -1
    try {
        root = parse_text(p)
    } catch e {
        bad = int(e[1:])
    }
    if bad >= 0 {
        print("ERROR " + str(bad))
        return
    }
    if p.surr >= 0 {
        print("SURROGATE " + str(p.surr))
        return
    }
    if p.dupflag {
        print("DUPLICATE " + enc(p.dup))
        return
    }
    let out: [str] = []
    emit(root, out)
    print("".join(out))
}
```