This is a recursive-descent validator that works on the input's bytes. Syntax errors abort through `fail` with an `ERROR <offset>` message, which `main` prints. Surrogate and duplicate-key problems are recorded during the parse and reported afterwards, in the required priority order. The canonical text is built bottom-up, with object members sorted by their decoded keys. I have not compiled this, so treat the Zepto details (struct positional construction, tuple returns, `chr(0)`) as the parts most worth checking.

```zepto
struct St {
    src: str
    b: [int]
    n: int
    pos: int
    surr: int
    dup: int
    dupkey: str
}

struct Member {
    dec: str
    canon: str
    vtext: str
}

fn fail_at(p: int) {
    fail(f"ERROR {p}")
}

fn peek(s: St) -> int {
    if s.pos >= s.n {
        return -1
    }
    return s.b[s.pos]
}

fn is_digit(c: int) -> bool {
    return c >= 48 and c <= 57
}

fn hexval(c: int) -> int {
    if c >= 48 and c <= 57 {
        return c - 48
    }
    if c >= 97 and c <= 102 {
        return c - 87
    }
    if c >= 65 and c <= 70 {
        return c - 55
    }
    return -1
}

fn skip_ws(s: St) {
    while s.pos < s.n {
        let c = s.b[s.pos]
        if c == 32 or c == 9 or c == 10 {
            s.pos += 1
        } else {
            break
        }
    }
}

fn mark_surr(s: St, off: int) {
    if s.surr < 0 {
        s.surr = off
    }
}

fn expect_lit(s: St, lit: str) {
    let lb = lit.bytes()
    for i in range(len(lb)) {
        if s.pos >= s.n {
            fail_at(s.n)
        }
        if s.b[s.pos] != lb[i] {
            fail_at(s.pos)
        }
        s.pos += 1
    }
}

fn parse_number(s: St) -> str {
    let start = s.pos
    if peek(s) == 45 {
        s.pos += 1
    }
    let c = peek(s)
    if c == 48 {
        s.pos += 1
    } elif c >= 49 and c <= 57 {
        while is_digit(peek(s)) {
            s.pos += 1
        }
    } else {
        fail_at(s.pos)
    }
    if peek(s) == 46 {
        s.pos += 1
        if not is_digit(peek(s)) {
            fail_at(s.pos)
        }
        while is_digit(peek(s)) {
            s.pos += 1
        }
    }
    if peek(s) == 101 or peek(s) == 69 {
        s.pos += 1
        if peek(s) == 43 or peek(s) == 45 {
            s.pos += 1
        }
        if not is_digit(peek(s)) {
            fail_at(s.pos)
        }
        while is_digit(peek(s)) {
            s.pos += 1
        }
    }
    return s.src[start:s.pos]
}

fn read_hex4(s: St) -> int {
    let v = 0
    for i in range(4) {
        if s.pos >= s.n {
            fail_at(s.n)
        }
        let h = hexval(s.b[s.pos])
        if h < 0 {
            fail_at(s.pos)
        }
        v = v * 16 + h
        s.pos += 1
    }
    return v
}

# If a \uXXXX low-surrogate escape starts at s.pos, return its value, else -1. Does not consume.
fn low_follow(s: St) -> int {
    if s.pos + 5 >= s.n {
        return -1
    }
    if s.b[s.pos] != 92 or s.b[s.pos + 1] != 117 {
        return -1
    }
    let v = 0
    for i in range(4) {
        let h = hexval(s.b[s.pos + 2 + i])
        if h < 0 {
            return -1
        }
        v = v * 16 + h
    }
    if v >= 56320 and v <= 57343 {
        return v
    }
    return -1
}

fn simple_escape(e: int) -> int {
    if e == 34 {
        return 34
    }
    if e == 92 {
        return 92
    }
    if e == 47 {
        return 47
    }
    if e == 98 {
        return 8
    }
    if e == 102 {
        return 12
    }
    if e == 110 {
        return 10
    }
    if e == 114 {
        return 13
    }
    if e == 116 {
        return 9
    }
    return -1
}

fn read_raw(s: St) -> int {
    let c = s.b[s.pos]
    if c < 32 {
        fail_at(s.pos)
    }
    if c < 128 {
        s.pos += 1
        return c
    }
    let extra = 0
    let v = 0
    if c >= 240 {
        extra = 3
        v = c & 7
    } elif c >= 224 {
        extra = 2
        v = c & 15
    } else {
        extra = 1
        v = c & 31
    }
    s.pos += 1
    for i in range(extra) {
        v = (v << 6) | (s.b[s.pos] & 63)
        s.pos += 1
    }
    return v
}

fn emit(cparts: [str], dparts: [str], v: int) {
    dparts.append(chr(v))
    if v == 34 {
        cparts.append("\\\"")
    } elif v == 92 {
        cparts.append("\\\\")
    } elif v == 8 {
        cparts.append("\\b")
    } elif v == 12 {
        cparts.append("\\f")
    } elif v == 10 {
        cparts.append("\\n")
    } elif v == 13 {
        cparts.append("\\r")
    } elif v == 9 {
        cparts.append("\\t")
    } elif v < 32 {
        let hx = "0123456789abcdef"
        cparts.append("\\u00" + hx[v // 16] + hx[v % 16])
    } else {
        cparts.append(chr(v))
    }
}

# s.pos is at the opening quote. Returns (canonical with quotes, decoded).
fn parse_string(s: St) -> (str, str) {
    s.pos += 1
    let cparts: [str] = ["\""]
    let dparts: [str] = []
    while true {
        if s.pos >= s.n {
            fail_at(s.n)
        }
        let c = s.b[s.pos]
        if c == 34 {
            s.pos += 1
            cparts.append("\"")
            break
        }
        if c == 92 {
            let off = s.pos
            if s.pos + 1 >= s.n {
                fail_at(s.n)
            }
            let e = s.b[s.pos + 1]
            if e == 117 {
                s.pos += 2
                let v = read_hex4(s)
                if v >= 55296 and v <= 56319 {
                    let w = low_follow(s)
                    if w >= 0 {
                        s.pos += 6
                        emit(cparts, dparts, 65536 + (v - 55296) * 1024 + (w - 56320))
                    } else {
                        mark_surr(s, off)
                        emit(cparts, dparts, 65533)
                    }
                } elif v >= 56320 and v <= 57343 {
                    mark_surr(s, off)
                    emit(cparts, dparts, 65533)
                } else {
                    emit(cparts, dparts, v)
                }
            } else {
                let m = simple_escape(e)
                if m < 0 {
                    fail_at(s.pos + 1)
                }
                s.pos += 2
                emit(cparts, dparts, m)
            }
        } else {
            let cv = read_raw(s)
            emit(cparts, dparts, cv)
        }
    }
    return ("".join(cparts), "".join(dparts))
}

fn parse_value(s: St, depth: int) -> str {
    let c = peek(s)
    if c == 123 {
        return parse_object(s, depth + 1)
    }
    if c == 91 {
        return parse_array(s, depth + 1)
    }
    if c == 34 {
        let canon, dec = parse_string(s)
        return canon
    }
    if c == 116 {
        expect_lit(s, "true")
        return "true"
    }
    if c == 102 {
        expect_lit(s, "false")
        return "false"
    }
    if c == 110 {
        expect_lit(s, "null")
        return "null"
    }
    if c == 45 or (c >= 48 and c <= 57) {
        return parse_number(s)
    }
    fail_at(s.pos)
    return ""
}

fn parse_array(s: St, depth: int) -> str {
    s.pos += 1
    skip_ws(s)
    if peek(s) == 93 {
        s.pos += 1
        return "[]"
    }
    let parts: [str] = []
    while true {
        let v = parse_value(s, depth)
        parts.append(v)
        skip_ws(s)
        let c = peek(s)
        if c == 44 {
            s.pos += 1
            skip_ws(s)
        } elif c == 93 {
            s.pos += 1
            break
        } else {
            fail_at(s.pos)
        }
    }
    return "[" + ",".join(parts) + "]"
}

fn parse_object(s: St, depth: int) -> str {
    s.pos += 1
    skip_ws(s)
    if peek(s) == 125 {
        s.pos += 1
        return "{}"
    }
    let mems: [Member] = []
    let seen: {str} = set()
    while true {
        if peek(s) != 34 {
            fail_at(s.pos)
        }
        let keypos = s.pos
        let canon, dec = parse_string(s)
        if dec in seen {
            if s.dup < 0 or keypos < s.dup {
                s.dup = keypos
                s.dupkey = canon
            }
        }
        seen.add(dec)
        skip_ws(s)
        if peek(s) != 58 {
            fail_at(s.pos)
        }
        s.pos += 1
        skip_ws(s)
        let vtext = parse_value(s, depth)
        mems.append(Member(dec, canon, vtext))
        skip_ws(s)
        let c = peek(s)
        if c == 44 {
            s.pos += 1
            skip_ws(s)
        } elif c == 125 {
            s.pos += 1
            break
        } else {
            fail_at(s.pos)
        }
    }
    mems.sort(key=m => m.dec)
    let parts = [m.canon + ":" + m.vtext for m in mems]
    return "{" + ",".join(parts) + "}"
}

fn main() {
    let src = read_all()
    let b = src.bytes()
    let s = St(src, b, len(b), 0, -1, -1, "")
    try {
        skip_ws(s)
        let out = parse_value(s, 0)
        skip_ws(s)
        if s.pos != s.n {
            fail_at(s.pos)
        }
        if s.surr >= 0 {
            print(f"SURROGATE {s.surr}")
        } elif s.dup >= 0 {
            print("DUPLICATE " + s.dupkey)
        } else {
            print(out)
        }
    } catch e {
        print(e)
    }
}
```