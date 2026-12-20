```zepto
# JSON validator and canonicalizer.
# Pass 1: strict recursive-descent parse over code points, building an arena of nodes.
# Syntax errors abort via fail(); the error offset is recorded first.
# Then: surrogate check, duplicate-key check, and canonical output.

struct Node {
    kind: int = 0
    text: str = ""
    keys: [str] = []
    ckeys: [str] = []
    kids: [int] = []
}

struct P {
    cps: [int]
    offs: [int]
    n: int
    total: int
    i: int = 0
    nodes: [Node] = []
    surr: int = -1
    dup_off: int = -1
    dup_key: str = ""
    errpos: int = 0
}

fn fail_at(p: P) {
    if p.i < p.n {
        p.errpos = p.offs[p.i]
    } else {
        p.errpos = p.total
    }
    fail("syntax")
}

fn hexval(c: int) -> int {
    if c >= 48 and c <= 57 { return c - 48 }
    if c >= 97 and c <= 102 { return c - 87 }
    if c >= 65 and c <= 70 { return c - 55 }
    return -1
}

fn is_digit(c: int) -> bool {
    return c >= 48 and c <= 57
}

fn digit_at(p: P) -> bool {
    if p.i >= p.n { return false }
    return is_digit(p.cps[p.i])
}

fn peek_is(p: P, c: int) -> bool {
    if p.i >= p.n { return false }
    return p.cps[p.i] == c
}

fn skip_ws(p: P) {
    while p.i < p.n {
        let c = p.cps[p.i]
        if c == 32 or c == 9 or c == 10 {
            p.i = p.i + 1
        } else {
            break
        }
    }
}

fn cps_to_str(cps: [int]) -> str {
    let parts: [str] = []
    for c in cps {
        parts.append(chr(c))
    }
    return "".join(parts)
}

fn canon_str(cps: [int]) -> str {
    let parts: [str] = ["\""]
    let hx = "0123456789abcdef"
    for c in cps {
        if c == 34 {
            parts.append("\\\"")
        } elif c == 92 {
            parts.append("\\\\")
        } elif c == 8 {
            parts.append("\\b")
        } elif c == 12 {
            parts.append("\\f")
        } elif c == 10 {
            parts.append("\\n")
        } elif c == 13 {
            parts.append("\\r")
        } elif c == 9 {
            parts.append("\\t")
        } elif c < 32 {
            parts.append("\\u00" + hx[c // 16] + hx[c % 16])
        } else {
            parts.append(chr(c))
        }
    }
    parts.append("\"")
    return "".join(parts)
}

fn parse_string(p: P) -> [int] {
    p.i = p.i + 1
    let vals: [int] = []
    let esc: [bool] = []
    let eoff: [int] = []
    while true {
        if p.i >= p.n { fail_at(p) }
        let c = p.cps[p.i]
        if c == 34 {
            p.i = p.i + 1
            break
        }
        if c < 32 { fail_at(p) }
        if c != 92 {
            vals.append(c)
            esc.append(false)
            eoff.append(0)
            p.i = p.i + 1
        } else {
            let bs = p.offs[p.i]
            p.i = p.i + 1
            if p.i >= p.n { fail_at(p) }
            let e = p.cps[p.i]
            let v = 0
            if e == 34 {
                v = 34
            } elif e == 92 {
                v = 92
            } elif e == 47 {
                v = 47
            } elif e == 98 {
                v = 8
            } elif e == 102 {
                v = 12
            } elif e == 110 {
                v = 10
            } elif e == 114 {
                v = 13
            } elif e == 116 {
                v = 9
            } elif e == 117 {
                v = 0
                for k in range(4) {
                    p.i = p.i + 1
                    if p.i >= p.n { fail_at(p) }
                    let h = hexval(p.cps[p.i])
                    if h < 0 { fail_at(p) }
                    v = v * 16 + h
                }
            } else {
                fail_at(p)
            }
            vals.append(v)
            esc.append(true)
            eoff.append(bs)
            p.i = p.i + 1
        }
    }
    # pair surrogates left to right
    let out: [int] = []
    let m = len(vals)
    let i = 0
    while i < m {
        let v = vals[i]
        let paired = false
        if esc[i] and v >= 55296 and v <= 56319 and i + 1 < m {
            if esc[i + 1] and vals[i + 1] >= 56320 and vals[i + 1] <= 57343 {
                out.append(65536 + (v - 55296) * 1024 + (vals[i + 1] - 56320))
                i = i + 2
                paired = true
            }
        }
        if not paired {
            if esc[i] and v >= 55296 and v <= 57343 {
                if p.surr < 0 or eoff[i] < p.surr {
                    p.surr = eoff[i]
                }
                out.append(65533)
            } else {
                out.append(v)
            }
            i = i + 1
        }
    }
    return out
}

fn add_scalar(p: P, text: str) -> int {
    p.nodes.append(Node(kind=2, text=text))
    return len(p.nodes) - 1
}

fn parse_kw(p: P, word: str) -> int {
    let w = word.bytes()
    for k in range(len(w)) {
        if p.i >= p.n { fail_at(p) }
        if p.cps[p.i] != w[k] { fail_at(p) }
        p.i = p.i + 1
    }
    return add_scalar(p, word)
}

fn parse_number(p: P) -> int {
    let start = p.i
    if peek_is(p, 45) { p.i = p.i + 1 }
    if p.i >= p.n { fail_at(p) }
    if p.cps[p.i] == 48 {
        p.i = p.i + 1
    } elif is_digit(p.cps[p.i]) {
        while digit_at(p) { p.i = p.i + 1 }
    } else {
        fail_at(p)
    }
    if peek_is(p, 46) {
        p.i = p.i + 1
        if not digit_at(p) { fail_at(p) }
        while digit_at(p) { p.i = p.i + 1 }
    }
    if peek_is(p, 101) or peek_is(p, 69) {
        p.i = p.i + 1
        if peek_is(p, 43) or peek_is(p, 45) { p.i = p.i + 1 }
        if not digit_at(p) { fail_at(p) }
        while digit_at(p) { p.i = p.i + 1 }
    }
    return add_scalar(p, cps_to_str(p.cps[start:p.i]))
}

fn parse_value(p: P) -> int {
    if p.i >= p.n { fail_at(p) }
    let c = p.cps[p.i]
    if c == 123 { return parse_object(p) }
    if c == 91 { return parse_array(p) }
    if c == 34 {
        let cs = parse_string(p)
        return add_scalar(p, canon_str(cs))
    }
    if c == 45 or is_digit(c) { return parse_number(p) }
    if c == 116 { return parse_kw(p, "true") }
    if c == 102 { return parse_kw(p, "false") }
    if c == 110 { return parse_kw(p, "null") }
    fail_at(p)
    return 0
}

fn parse_object(p: P) -> int {
    p.i = p.i + 1
    p.nodes.append(Node(kind=0))
    let id = len(p.nodes) - 1
    let nd = p.nodes[id]
    skip_ws(p)
    if peek_is(p, 125) {
        p.i = p.i + 1
        return id
    }
    let seen: {str} = set()
    while true {
        if not peek_is(p, 34) { fail_at(p) }
        let kstart = p.offs[p.i]
        let kc = parse_string(p)
        let k = cps_to_str(kc)
        if k in seen {
            if p.dup_off < 0 or kstart < p.dup_off {
                p.dup_off = kstart
                p.dup_key = canon_str(kc)
            }
        } else {
            seen.add(k)
        }
        skip_ws(p)
        if not peek_is(p, 58) { fail_at(p) }
        p.i = p.i + 1
        skip_ws(p)
        let v = parse_value(p)
        skip_ws(p)
        nd.keys.append(k)
        nd.ckeys.append(canon_str(kc))
        nd.kids.append(v)
        if peek_is(p, 44) {
            p.i = p.i + 1
            skip_ws(p)
        } elif peek_is(p, 125) {
            p.i = p.i + 1
            break
        } else {
            fail_at(p)
        }
    }
    return id
}

fn parse_array(p: P) -> int {
    p.i = p.i + 1
    p.nodes.append(Node(kind=1))
    let id = len(p.nodes) - 1
    let nd = p.nodes[id]
    skip_ws(p)
    if peek_is(p, 93) {
        p.i = p.i + 1
        return id
    }
    while true {
        let v = parse_value(p)
        nd.kids.append(v)
        skip_ws(p)
        if peek_is(p, 44) {
            p.i = p.i + 1
            skip_ws(p)
        } elif peek_is(p, 93) {
            p.i = p.i + 1
            break
        } else {
            fail_at(p)
        }
    }
    return id
}

fn emit(p: P, id: int, out: [str]) {
    let nd = p.nodes[id]
    if nd.kind == 2 {
        out.append(nd.text)
    } elif nd.kind == 1 {
        out.append("[")
        for j in range(len(nd.kids)) {
            if j > 0 { out.append(",") }
            emit(p, nd.kids[j], out)
        }
        out.append("]")
    } else {
        out.append("{")
        let idx: [int] = []
        for j in range(len(nd.keys)) {
            idx.append(j)
        }
        idx.sort(key=q => nd.keys[q])
        for t in range(len(idx)) {
            let j = idx[t]
            if t > 0 { out.append(",") }
            out.append(nd.ckeys[j])
            out.append(":")
            emit(p, nd.kids[j], out)
        }
        out.append("}")
    }
}

fn main() {
    let s = read_all()
    let cps: [int] = []
    let offs: [int] = []
    let pos = 0
    for c in s {
        cps.append(ord(c))
        offs.append(pos)
        pos = pos + len(c)
    }
    let p = P(cps=cps, offs=offs, n=len(cps), total=pos)
    let root = 0
    let ok = true
    try {
        skip_ws(p)
        root = parse_value(p)
        skip_ws(p)
        if p.i < p.n { fail_at(p) }
    } catch e {
        ok = false
    }
    if not ok {
        print(f"ERROR {p.errpos}")
        return
    }
    if p.surr >= 0 {
        print(f"SURROGATE {p.surr}")
        return
    }
    if p.dup_off >= 0 {
        print("DUPLICATE " + p.dup_key)
        return
    }
    let out: [str] = []
    emit(p, root, out)
    print("".join(out))
}
```