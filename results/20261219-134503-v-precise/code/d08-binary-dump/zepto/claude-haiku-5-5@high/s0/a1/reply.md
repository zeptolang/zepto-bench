```zepto
enum Val {
    VInt(n: big)
    VBytes(h: str)
    VText(s: str)
    VDec(d: big, sc: int)
    VList(items: [Val])
    VMap(ints: [(big, Val)], texts: [(str, Val)])
    VBool(b: bool)
    VNull
}

let bs: [int] = []
let pos = 0
let strs: [Val] = []
let nvals = 0
let vsum = big(0)
let maxdepth = 0
let errpos = 0

fn take() -> int {
    if pos >= len(bs) {
        errpos = len(bs)
        fail("truncated")
    }
    let b = bs[pos]
    pos += 1
    return b
}

fn read_varint() -> big {
    let start = pos
    let result = big(0)
    let mult = big(1)
    let count = 0
    let done = false
    while not done {
        let b = take()
        count += 1
        result = result + big(b % 128) * mult
        if b < 128 {
            done = true
            if count > 1 and b == 0 {
                errpos = start
                fail("overlong varint")
            }
        } else {
            mult = mult * 128
        }
    }
    return result
}

fn read_arg(info: int) -> big {
    if info < 28 {
        return big(info)
    }
    if info == 28 {
        return big(take())
    }
    if info == 29 {
        let a = take()
        let b = take()
        return big(a * 256 + b)
    }
    if info == 30 {
        let v = big(0)
        for i in range(8) {
            v = v * big(256) + big(take())
        }
        return v
    }
    return read_varint()
}

fn take_n(a: big) -> int {
    let rem = len(bs) - pos
    if a > big(rem) {
        errpos = len(bs)
        fail("truncated")
    }
    return int(a)
}

fn clampcount(a: big) -> int {
    if a > big(100000000) {
        return 100000000
    }
    return int(a)
}

fn keystring(k: Val) -> str {
    return match k {
        VInt(n) => "i" + str(n)
        VText(s) => "t" + s
        _ => "?"
    }
}

fn decode(parent: int, is_key: bool) -> Val {
    let tp = pos
    let tag = take()
    let typ = tag >> 5
    let info = tag & 31
    if is_key and typ != 0 and typ != 1 and typ != 3 {
        errpos = tp
        fail("bad key")
    }
    nvals += 1
    if typ == 7 {
        if info == 0 {
            return VBool(false)
        }
        if info == 1 {
            return VBool(true)
        }
        if info == 2 {
            return VNull
        }
        if info != 3 {
            errpos = tp
            fail("bad simple value")
        }
        let r = read_varint()
        if r >= big(len(strs)) {
            errpos = tp
            fail("bad reference")
        }
        return strs[int(r)]
    }
    if typ == 4 or typ == 5 {
        let depth = parent + 1
        if depth > 64 {
            errpos = tp
            fail("too deep")
        }
        if depth > maxdepth {
            maxdepth = depth
        }
        let cnt = clampcount(read_arg(info))
        if typ == 4 {
            let items: [Val] = []
            for i in range(cnt) {
                items.append(decode(depth, false))
            }
            return VList(items)
        }
        let ints: [(big, Val)] = []
        let texts: [(str, Val)] = []
        let seen: {str} = set()
        for i in range(cnt) {
            let kp = pos
            let k = decode(depth, true)
            let ks = keystring(k)
            if ks in seen {
                errpos = kp
                fail("duplicate key")
            }
            seen.add(ks)
            let v = decode(depth, false)
            match k {
                VInt(n) => ints.append((n, v))
                VText(s) => texts.append((s, v))
                _ => fail("bad key")
            }
        }
        return VMap(ints, texts)
    }
    let a = read_arg(info)
    if typ == 0 {
        vsum = vsum + a
        return VInt(a)
    }
    if typ == 1 {
        let nv = big(0) - a - big(1)
        vsum = vsum + nv
        return VInt(nv)
    }
    if typ == 2 {
        let n = take_n(a)
        let parts: [str] = []
        for i in range(n) {
            let b = bs[pos + i]
            parts.append(f"{b:02x}")
        }
        pos += n
        let bv = VBytes("".join(parts))
        strs.append(bv)
        return bv
    }
    if typ == 3 {
        let n = take_n(a)
        let parts: [str] = []
        for i in range(n) {
            let c = bs[pos + i]
            if c < 32 or c > 126 {
                errpos = pos + i
                fail("bad text")
            }
            parts.append(chr(c))
        }
        pos += n
        let tv = VText("".join(parts))
        strs.append(tv)
        return tv
    }
    if typ == 6 {
        if a > big(1000) {
            errpos = tp
            fail("bad scale")
        }
        let sc = int(a)
        let dp = pos
        let dtag = take()
        let dtyp = dtag >> 5
        if dtyp != 0 and dtyp != 1 {
            errpos = dp
            fail("bad digits")
        }
        let da = read_arg(dtag & 31)
        let dd = da
        if dtyp == 1 {
            dd = big(0) - da - big(1)
        }
        return VDec(dd, sc)
    }
    return VNull
}

fn decode_message() -> Val {
    let v = decode(0, false)
    if pos < len(bs) {
        errpos = pos
        fail("trailing bytes")
    }
    return v
}

fn esc(s: str) -> str {
    return s.replace("\\", "\\\\").replace("\"", "\\\"")
}

fn boolstr(b: bool) -> str {
    if b {
        return "true"
    }
    return "false"
}

fn decstr(d: big, sc: int) -> str {
    if sc == 0 {
        return str(d)
    }
    let neg = d < big(0)
    let a = d
    if neg {
        a = big(0) - d
    }
    let s = str(a)
    if len(s) < sc + 1 {
        s = "0" * (sc + 1 - len(s)) + s
    }
    let ip = s[0:len(s) - sc]
    let fp = s[len(s) - sc:]
    if neg {
        return "-" + ip + "." + fp
    }
    return ip + "." + fp
}

fn renderlist(items: [Val], ind: int) -> str {
    if len(items) == 0 {
        return "[]"
    }
    let pad = " " * (ind + 2)
    let parts: [str] = []
    for it in items {
        parts.append(pad + render(it, ind + 2))
    }
    return "[\n" + "\n".join(parts) + "\n" + " " * ind + "]"
}

fn rendermap(ints: [(big, Val)], texts: [(str, Val)], ind: int) -> str {
    if len(ints) == 0 and len(texts) == 0 {
        return "{}"
    }
    let pad = " " * (ind + 2)
    let parts: [str] = []
    for k, v in sorted(ints, key=q => q.0) {
        parts.append(pad + str(k) + ": " + render(v, ind + 2))
    }
    for k, v in sorted(texts, key=q => q.0) {
        parts.append(pad + "\"" + esc(k) + "\": " + render(v, ind + 2))
    }
    return "{\n" + "\n".join(parts) + "\n" + " " * ind + "}"
}

fn render(v: Val, ind: int) -> str {
    return match v {
        VInt(n) => str(n)
        VBytes(h) => "<" + h + ">"
        VText(s) => "\"" + esc(s) + "\""
        VDec(d, sc) => decstr(d, sc)
        VBool(b) => boolstr(b)
        VNull => "null"
        VList(items) => renderlist(items, ind)
        VMap(ints, texts) => rendermap(ints, texts, ind)
    }
}

fn hexbytes(line: str) -> [int] {
    let out: [int] = []
    let i = 0
    while i + 1 < len(line) {
        out.append(int(line[i:i + 2], 16))
        i += 2
    }
    return out
}

fn reset(b: [int]) {
    bs = b
    pos = 0
    strs = []
    nvals = 0
    vsum = big(0)
    maxdepth = 0
    errpos = 0
}

fn main() {
    let lines = read_lines()
    let n = int(lines[0].strip())
    for k in range(1, n + 1) {
        let line = ""
        if k < len(lines) {
            line = lines[k].strip()
        }
        print(f"message {k}:")
        reset(hexbytes(line))
        try {
            let v = decode_message()
            print(render(v, 0))
            print(f"ok values={nvals} depth={maxdepth} sum={vsum}")
        } catch e {
            print(f"error at byte {errpos}: {e}")
        }
    }
}
```