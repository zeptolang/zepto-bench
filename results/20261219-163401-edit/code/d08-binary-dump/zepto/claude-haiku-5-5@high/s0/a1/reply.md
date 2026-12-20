The change adds three `info` meanings to type 7 (open list, open map, labelled value) and a `bad label` error. The rest of the decoder and renderer is unchanged apart from a new render case for labelled values. I haven't compiled or run it; I traced the example messages by hand against the expected output.

```zepto
struct Node {
    kind: int
    num: big
    data: [int]
    text: str
    items: [Node]
    entries: [Entry]
    scale: int
}

struct Entry { key: Node, val: Node }

fn mknode(kind: int) -> Node {
    return Node(kind, big(0), [], "", [], [], 0)
}

fn perr(p: int, msg: str) {
    fail(f"E{p}:{msg}")
}

fn key_id(k: Node) -> str {
    if k.kind == 0 { return "i" + str(k.num) }
    return "t" + k.text
}

struct Dec {
    buf: [int]
    pos: int
    strs: [Node]
    nvals: int
    maxd: int
    sum: big

    fn u8(self) -> int {
        if self.pos >= len(self.buf) { perr(len(self.buf), "truncated") }
        let b = self.buf[self.pos]
        self.pos += 1
        return b
    }

    fn peek(self) -> int {
        if self.pos >= len(self.buf) { perr(len(self.buf), "truncated") }
        return self.buf[self.pos]
    }

    fn avail(self) -> int {
        return len(self.buf) - self.pos
    }

    fn varint(self) -> big {
        let start = self.pos
        let v = big(0)
        let mul = big(1)
        let count = 0
        let more = true
        while more {
            let b = self.u8()
            v = v + big(b & 127) * mul
            mul = mul * big(128)
            count += 1
            if (b & 128) == 0 {
                more = false
                if count > 1 and b == 0 { perr(start, "overlong varint") }
            }
        }
        return v
    }

    fn arg(self, info: int) -> big {
        if info < 28 { return big(info) }
        if info == 28 { return big(self.u8()) }
        if info == 29 {
            let hi = self.u8()
            let lo = self.u8()
            return big(hi * 256 + lo)
        }
        if info == 30 {
            let v = big(0)
            for i in range(8) {
                v = v * big(256) + big(self.u8())
            }
            return v
        }
        return self.varint()
    }

    fn value(self, d: int, is_key: bool) -> Node {
        let tp = self.pos
        let tag = self.u8()
        let t = tag >> 5
        let info = tag & 31
        self.nvals += 1
        if is_key and t != 0 and t != 1 and t != 3 { perr(tp, "bad key") }
        if t == 0 {
            let a = self.arg(info)
            self.sum = self.sum + a
            let node = mknode(0)
            node.num = a
            return node
        }
        if t == 1 {
            let a = self.arg(info)
            let v = big(-1) - a
            self.sum = self.sum + v
            let node = mknode(0)
            node.num = v
            return node
        }
        if t == 2 or t == 3 {
            let a = self.arg(info)
            if a > big(self.avail()) { perr(len(self.buf), "truncated") }
            let n = int(a)
            let start = self.pos
            let node = mknode(1)
            if t == 2 {
                node.data = self.buf[start:start + n]
            } else {
                let chars: [str] = []
                for i in range(n) {
                    let c = self.buf[start + i]
                    if c < 32 or c > 126 { perr(start + i, "bad text") }
                    chars.append(chr(c))
                }
                node.kind = 2
                node.text = "".join(chars)
            }
            self.pos = start + n
            self.strs.append(node)
            return node
        }
        if t == 4 {
            let nd = d + 1
            if nd > 64 { perr(tp, "too deep") }
            if nd > self.maxd { self.maxd = nd }
            let a = self.arg(info)
            let node = mknode(3)
            let i = big(0)
            while i < a {
                node.items.append(self.value(nd, false))
                i = i + big(1)
            }
            return node
        }
        if t == 5 {
            let nd = d + 1
            if nd > 64 { perr(tp, "too deep") }
            if nd > self.maxd { self.maxd = nd }
            let a = self.arg(info)
            let node = mknode(4)
            let seen: {str} = set()
            let i = big(0)
            while i < a {
                let kp = self.pos
                let key = self.value(nd, true)
                let kid = key_id(key)
                if kid in seen { perr(kp, "duplicate key") }
                seen.add(kid)
                let v = self.value(nd, false)
                node.entries.append(Entry(key, v))
                i = i + big(1)
            }
            return node
        }
        if t == 6 {
            let a = self.arg(info)
            if a > big(1000) { perr(tp, "bad scale") }
            let sc = int(a)
            let dtp = self.pos
            let dt = self.u8()
            let dty = dt >> 5
            if dty != 0 and dty != 1 { perr(dtp, "bad digits") }
            let da = self.arg(dt & 31)
            let dv = da
            if dty == 1 { dv = big(-1) - da }
            let node = mknode(5)
            node.num = dv
            node.scale = sc
            return node
        }
        # type 7
        if info == 0 {
            let node = mknode(6)
            node.text = "false"
            return node
        }
        if info == 1 {
            let node = mknode(6)
            node.text = "true"
            return node
        }
        if info == 2 {
            let node = mknode(6)
            node.text = "null"
            return node
        }
        if info == 3 {
            let r = self.varint()
            if r >= big(len(self.strs)) { perr(tp, "bad reference") }
            return self.strs[int(r)]
        }
        if info == 4 or info == 5 {
            let nd = d + 1
            if nd > 64 { perr(tp, "too deep") }
            if nd > self.maxd { self.maxd = nd }
            if info == 4 {
                let lnode = mknode(3)
                while self.peek() != 255 {
                    lnode.items.append(self.value(nd, false))
                }
                self.pos += 1
                return lnode
            }
            let mnode = mknode(4)
            let oseen: {str} = set()
            while self.peek() != 255 {
                let kp = self.pos
                let key = self.value(nd, true)
                let kid = key_id(key)
                if kid in oseen { perr(kp, "duplicate key") }
                oseen.add(kid)
                let v = self.value(nd, false)
                mnode.entries.append(Entry(key, v))
            }
            self.pos += 1
            return mnode
        }
        if info == 6 {
            let lp = self.pos
            if (self.peek() >> 5) != 3 { perr(lp, "bad label") }
            let label = self.value(d, false)
            self.nvals -= 1
            let inner = self.value(d, false)
            let wnode = mknode(7)
            wnode.items.append(label)
            wnode.items.append(inner)
            return wnode
        }
        perr(tp, "bad simple value")
        return mknode(6)
    }
}

fn render_dec(d: big, sc: int) -> str {
    if sc == 0 { return str(d) }
    let neg = d < big(0)
    let m = abs(d)
    let s = str(m).zfill(sc + 1)
    let k = len(s) - sc
    let sign = ""
    if neg { sign = "-" }
    return sign + s[:k] + "." + s[k:]
}

fn render(n: Node, ind: int) -> str {
    if n.kind == 0 { return str(n.num) }
    if n.kind == 1 {
        let hparts: [str] = []
        for b in n.data {
            hparts.append(f"{b:02x}")
        }
        return "<" + "".join(hparts) + ">"
    }
    if n.kind == 2 {
        let t = n.text.replace("\\", "\\\\").replace("\"", "\\\"")
        return "\"" + t + "\""
    }
    if n.kind == 6 { return n.text }
    if n.kind == 5 { return render_dec(n.num, n.scale) }
    if n.kind == 7 {
        return render(n.items[0], ind) + "@" + render(n.items[1], ind)
    }
    let pad = " " * (ind + 2)
    let closing = " " * ind
    if n.kind == 3 {
        if len(n.items) == 0 { return "[]" }
        let lparts: [str] = []
        for it in n.items {
            lparts.append(pad + render(it, ind + 2))
        }
        return "[\n" + "\n".join(lparts) + "\n" + closing + "]"
    }
    if len(n.entries) == 0 { return "{}" }
    let ints: [Entry] = []
    let texts: [Entry] = []
    for e in n.entries {
        if e.key.kind == 0 {
            ints.append(e)
        } else {
            texts.append(e)
        }
    }
    ints.sort(key=e => e.key.num)
    texts.sort(key=e => e.key.text)
    let mparts: [str] = []
    for e in ints + texts {
        mparts.append(pad + render(e.key, ind + 2) + ": " + render(e.val, ind + 2))
    }
    return "{\n" + "\n".join(mparts) + "\n" + closing + "}"
}

fn to_bytes(hx: str) -> [int] {
    let buf: [int] = []
    let i = 0
    while i + 1 < len(hx) {
        buf.append(int(hx[i:i + 2], 16))
        i += 2
    }
    return buf
}

fn main() {
    let lines = read_lines()
    let n = int(lines[0].strip())
    let out: [str] = []
    for k in range(1, n + 1) {
        let hx = ""
        if k < len(lines) { hx = lines[k].strip() }
        out.append(f"message {k}:")
        try {
            let buf = to_bytes(hx)
            let dec = Dec(buf, 0, [], 0, 0, big(0))
            let root = dec.value(0, false)
            if dec.pos < len(buf) { perr(dec.pos, "trailing bytes") }
            out.append(render(root, 0))
            out.append(f"ok values={dec.nvals} depth={dec.maxd} sum={dec.sum}")
        } catch e {
            let parts = e.split(":")
            let p = int(parts[0][1:])
            out.append(f"error at byte {p}: {parts[1]}")
        }
    }
    for line in out {
        print(line)
    }
}
```