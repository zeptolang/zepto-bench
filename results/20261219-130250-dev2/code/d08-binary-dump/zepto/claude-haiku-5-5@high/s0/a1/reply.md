```zepto
struct State {
    bs: [int]
    blen: int
    pos: int
    values: int
    maxd: int
    sum: big
    strs: [str]
    lastbig: big
    lastraw: str
    errp: int
    errm: str
}

struct Key {
    isint: bool
    iv: big
    tv: str
    rend: str
    tp: int
}

fn perr(st: State, p: int, m: str) {
    st.errp = p
    st.errm = m
    fail(m)
}

fn byte_at(st: State) -> int {
    if st.pos >= st.blen {
        perr(st, st.blen, "truncated")
    }
    let b = st.bs[st.pos]
    st.pos += 1
    return b
}

fn read_varint(st: State) -> big {
    let start = st.pos
    let v = big(0)
    let mul = big(1)
    let nb = 0
    let last = 0
    let more = true
    while more {
        let b = byte_at(st)
        nb += 1
        v += big(b % 128) * mul
        mul = mul * 128
        last = b
        if b < 128 {
            more = false
        }
    }
    if nb > 1 and last == 0 {
        perr(st, start, "overlong varint")
    }
    return v
}

fn read_be(st: State, k: int) -> big {
    let v = big(0)
    for _ in range(k) {
        v = v * 256 + big(byte_at(st))
    }
    return v
}

fn read_arg(st: State, info: int) -> big {
    if info <= 27 {
        return big(info)
    }
    if info == 28 {
        return read_be(st, 1)
    }
    if info == 29 {
        return read_be(st, 2)
    }
    if info == 30 {
        return read_be(st, 8)
    }
    return read_varint(st)
}

fn take(st: State, a: big) -> int {
    let rem = st.blen - st.pos
    if a > big(rem) {
        perr(st, st.blen, "truncated")
    }
    return int(a)
}

fn capn(a: big) -> int {
    if a > big(1000000000) {
        return 1000000000
    }
    return int(a)
}

fn fmt_dec(dv: big, sc: int) -> str {
    let neg = dv < big(0)
    let s = str(abs(dv))
    let sign = if neg { "-" } else { "" }
    if sc == 0 {
        return sign + s
    }
    while len(s) < sc + 1 {
        s = "0" + s
    }
    let k = len(s) - sc
    return sign + s[0:k] + "." + s[k:]
}

fn parse(st: State, ind: int, cdepth: int) -> str {
    let tp = st.pos
    let tag = byte_at(st)
    return parse_tag(st, tp, tag, ind, cdepth)
}

fn parse_key(st: State) -> Key {
    let tp = st.pos
    let tag = byte_at(st)
    let t = tag // 32
    if t != 0 and t != 1 and t != 3 {
        perr(st, tp, "bad key")
    }
    let rend = parse_tag(st, tp, tag, 0, 0)
    if t == 3 {
        return Key(false, big(0), st.lastraw, rend, tp)
    }
    return Key(true, st.lastbig, "", rend, tp)
}

fn parse_tag(st: State, tp: int, tag: int, ind: int, cdepth: int) -> str {
    let t = tag // 32
    let info = tag % 32
    st.values += 1
    if t == 4 or t == 5 {
        let dd = cdepth + 1
        if dd > 64 {
            perr(st, tp, "too deep")
        }
        if dd > st.maxd {
            st.maxd = dd
        }
    }
    if t == 0 {
        let a = read_arg(st, info)
        st.sum += a
        st.lastbig = a
        return str(a)
    }
    if t == 1 {
        let a = read_arg(st, info)
        let v = big(-1) - a
        st.sum += v
        st.lastbig = v
        return str(v)
    }
    if t == 2 {
        let a = read_arg(st, info)
        let k = take(st, a)
        let hp: [str] = []
        for i in range(k) {
            let c = st.bs[st.pos + i]
            hp.append(f"{c:02x}")
        }
        st.pos += k
        let r = "<" + "".join(hp) + ">"
        st.strs.append(r)
        return r
    }
    if t == 3 {
        let a = read_arg(st, info)
        let k = take(st, a)
        let raw: [str] = []
        let esc: [str] = []
        for i in range(k) {
            let c = st.bs[st.pos + i]
            if c < 32 or c > 126 {
                perr(st, st.pos + i, "bad text")
            }
            raw.append(chr(c))
            if c == 34 or c == 92 {
                esc.append("\\")
            }
            esc.append(chr(c))
        }
        st.pos += k
        let rawS = "".join(raw)
        let r = "\"" + "".join(esc) + "\""
        st.strs.append(r)
        st.lastraw = rawS
        return r
    }
    if t == 4 {
        let d = cdepth + 1
        let a = read_arg(st, info)
        let cnt = capn(a)
        if cnt == 0 {
            return "[]"
        }
        let parts: [str] = ["[\n"]
        let sp = " " * (ind + 2)
        for _ in range(cnt) {
            let e = parse(st, ind + 2, d)
            parts.append(sp + e + "\n")
        }
        parts.append(" " * ind + "]")
        return "".join(parts)
    }
    if t == 5 {
        let d = cdepth + 1
        let a = read_arg(st, info)
        let cnt = capn(a)
        if cnt == 0 {
            return "{}"
        }
        let ints: [(big, str)] = []
        let texts: [(str, str)] = []
        let seen: {str} = set()
        for _ in range(cnt) {
            let kk = parse_key(st)
            let norm = ""
            if kk.isint {
                norm = "i" + str(kk.iv)
            } else {
                norm = "t" + kk.tv
            }
            if norm in seen {
                perr(st, kk.tp, "duplicate key")
            }
            seen.add(norm)
            let v = parse(st, ind + 2, d)
            if kk.isint {
                ints.append((kk.iv, kk.rend + ": " + v))
            } else {
                texts.append((kk.tv, kk.rend + ": " + v))
            }
        }
        let si = sorted(ints, key=q => q.0)
        let stx = sorted(texts, key=q => q.0)
        let sp = " " * (ind + 2)
        let parts: [str] = ["{\n"]
        for en in si {
            parts.append(sp + en.1 + "\n")
        }
        for en in stx {
            parts.append(sp + en.1 + "\n")
        }
        parts.append(" " * ind + "}")
        return "".join(parts)
    }
    if t == 6 {
        let a = read_arg(st, info)
        if a > big(1000) {
            perr(st, tp, "bad scale")
        }
        let sc = int(a)
        let dtp = st.pos
        let dtag = byte_at(st)
        let dt = dtag // 32
        if dt != 0 and dt != 1 {
            perr(st, dtp, "bad digits")
        }
        let da = read_arg(st, dtag % 32)
        let dv = if dt == 0 { da } else { big(-1) - da }
        return fmt_dec(dv, sc)
    }
    # t == 7
    if info == 0 {
        return "false"
    }
    if info == 1 {
        return "true"
    }
    if info == 2 {
        return "null"
    }
    if info == 3 {
        let r = read_varint(st)
        if r >= big(len(st.strs)) {
            perr(st, tp, "bad reference")
        }
        return st.strs[int(r)]
    }
    perr(st, tp, "bad simple value")
    return ""
}

fn decode_hex(h: str) -> [int] {
    let bs: [int] = []
    for i in range(len(h) // 2) {
        bs.append(int(h[2 * i:2 * i + 2], 16))
    }
    return bs
}

fn main() {
    let lines = read_lines()
    let n = int(lines[0].strip())
    for k in range(n) {
        let h = ""
        if k + 1 < len(lines) {
            h = lines[k + 1].strip()
        }
        print(f"message {k + 1}:")
        let bs = decode_hex(h)
        let st = State(bs=bs, blen=len(bs), pos=0, values=0, maxd=0, sum=big(0), strs=[], lastbig=big(0), lastraw="", errp=0, errm="")
        try {
            let body = parse(st, 0, 0)
            if st.pos < st.blen {
                perr(st, st.pos, "trailing bytes")
            }
            print(body)
            print("ok values=" + str(st.values) + " depth=" + str(st.maxd) + " sum=" + str(st.sum))
        } catch e {
            print("error at byte " + str(st.errp) + ": " + st.errm)
        }
    }
}
```