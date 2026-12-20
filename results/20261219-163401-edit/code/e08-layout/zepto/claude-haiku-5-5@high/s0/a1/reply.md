## Changes

- **Parsing:** adds `margin=N` and a bare `hidden` flag to nodes. A hidden node is never attached to its parent, so measuring, layout and drawing never see it. Its subtree is flagged hidden too, so every `id` in it prints as `NAME hidden`.
- **Measuring:** each visible child adds `2 × margin` to the main and cross sizes of its parent.
- **Layout:** the main size `M` is reduced by `2 × margin` per child. Each child starts `margin` cells after the previous one ends, and the cross size is reduced by `2 × margin` (at least 0), with the child offset by `margin`.
- **Output:** if the root is hidden, the screen is all `.`. Hidden nodes print as `NAME hidden`.

I checked the example by hand: `bar` at `2 2 16 3`, `c` at `8 3 4 1`, and `e` at `2 7 16 1` all match.

```zepto
struct Node {
    kind: int = 0
    name: str = ""
    w: int = -1
    h: int = -1
    grow: int = 0
    minv: int = 0
    maxv: int = -1
    pad: int = 0
    gap: int = 0
    margin: int = 0
    border: bool = false
    hidden: bool = false
    justify: str = "start"
    align: str = "stretch"
    lines: [str] = []
    children: [Node] = []
    nw: int = 0
    nh: int = 0
    x: int = 0
    y: int = 0
    bw: int = 0
    bh: int = 0
}

struct Screen { sw: int = 0, sh: int = 0, roots: [Node] = [], nodes: [Node] = [] }

fn imin(a: int, b: int) -> int {
    if a < b { return a }
    return b
}

fn imax(a: int, b: int) -> int {
    if a > b { return a }
    return b
}

fn measure(n: Node) {
    for c in n.children {
        measure(c)
    }
    if n.kind == 2 {
        let mw = 0
        for s in n.lines {
            if len(s) > mw { mw = len(s) }
        }
        n.nw = mw
        n.nh = len(n.lines)
    } else {
        let edge = n.pad
        if n.border { edge += 1 }
        let k = len(n.children)
        let along = 0
        let across = 0
        for c in n.children {
            if n.kind == 0 {
                along += c.nw + 2 * c.margin
                across = imax(across, c.nh + 2 * c.margin)
            } else {
                along += c.nh + 2 * c.margin
                across = imax(across, c.nw + 2 * c.margin)
            }
        }
        if k > 0 { along += n.gap * (k - 1) }
        if n.kind == 0 {
            n.nw = along + 2 * edge
            n.nh = across + 2 * edge
        } else {
            n.nh = along + 2 * edge
            n.nw = across + 2 * edge
        }
    }
    if n.w >= 0 { n.nw = n.w }
    if n.h >= 0 { n.nh = n.h }
}

fn layout(n: Node, x: int, y: int, bw: int, bh: int) {
    n.x = x
    n.y = y
    n.bw = bw
    n.bh = bh
    let k = len(n.children)
    if n.kind == 2 or k == 0 { return }
    let edge = n.pad
    if n.border { edge += 1 }
    let row = n.kind == 0
    let ix = x + edge
    let iy = y + edge
    let iw = imax(0, bw - 2 * edge)
    let ih = imax(0, bh - 2 * edge)
    let mainM = iw
    let crossC = ih
    if not row {
        mainM = ih
        crossC = iw
    }
    let sizes: [int] = []
    let total = 0
    for c in n.children {
        let s = if row { c.nw } else { c.nh }
        sizes.append(s)
        total += s
    }
    let M = mainM - n.gap * (k - 1)
    for c in n.children {
        M -= 2 * c.margin
    }
    let rest = M - total
    if rest > 0 {
        let active: [bool] = []
        for i in range(k) {
            let c = n.children[i]
            active.append(c.grow > 0 and (c.maxv < 0 or sizes[i] < c.maxv))
        }
        while rest > 0 {
            let G = 0
            for i in range(k) {
                if active[i] { G += n.children[i].grow }
            }
            if G == 0 { break }
            let shares: [int] = []
            for i in range(k) {
                if active[i] {
                    shares.append(rest * n.children[i].grow // G)
                } else {
                    shares.append(0)
                }
            }
            let capped = false
            for i in range(k) {
                let c = n.children[i]
                if active[i] and c.maxv >= 0 and sizes[i] + shares[i] >= c.maxv { capped = true }
            }
            if capped {
                for i in range(k) {
                    let c = n.children[i]
                    if active[i] and c.maxv >= 0 and sizes[i] + shares[i] >= c.maxv {
                        rest = rest - (c.maxv - sizes[i])
                        sizes[i] = c.maxv
                        active[i] = false
                    }
                }
            } else {
                for i in range(k) {
                    if active[i] {
                        sizes[i] = sizes[i] + shares[i]
                        rest = rest - shares[i]
                    }
                }
                for i in range(k) {
                    if active[i] and rest > 0 {
                        sizes[i] = sizes[i] + 1
                        rest = rest - 1
                    }
                }
                break
            }
        }
    }
    let cur = 0
    for s in sizes {
        cur += s
    }
    if cur > M {
        while cur > M {
            let best = -1
            for i in range(k) {
                let c = n.children[i]
                let fixedMain = if row { c.w >= 0 } else { c.h >= 0 }
                if not fixedMain and sizes[i] > 0 and sizes[i] > c.minv {
                    if best < 0 {
                        best = i
                    } elif sizes[i] >= sizes[best] {
                        best = i
                    }
                }
            }
            if best < 0 { break }
            sizes[best] = sizes[best] - 1
            cur -= 1
        }
    }
    let spare = M - cur
    let offset = 0
    let btw = false
    let q = 0
    let rr = 0
    if spare > 0 {
        if n.justify == "center" {
            offset = spare // 2
        } elif n.justify == "end" {
            offset = spare
        } elif n.justify == "between" and k >= 2 {
            btw = true
            q = spare // (k - 1)
            rr = spare % (k - 1)
        }
    }
    let pos = offset
    for i in range(k) {
        let c = n.children[i]
        if i > 0 {
            pos += n.gap
            if btw {
                pos += q
                if i - 1 < rr { pos += 1 }
            }
        }
        pos += c.margin
        let natCross = if row { c.nh } else { c.nw }
        let fixedCross = if row { c.h >= 0 } else { c.w >= 0 }
        let cc = imax(0, crossC - 2 * c.margin)
        let cs = 0
        if fixedCross {
            cs = natCross
        } elif n.align == "stretch" {
            cs = cc
        } else {
            cs = imin(cc, natCross)
        }
        let d = cc - cs
        let coff = 0
        if d > 0 {
            if n.align == "center" {
                coff = d // 2
            } elif n.align == "end" {
                coff = d
            }
        }
        if row {
            layout(c, ix + pos, iy + c.margin + coff, sizes[i], cs)
        } else {
            layout(c, ix + c.margin + coff, iy + pos, cs, sizes[i])
        }
        pos += sizes[i] + c.margin
    }
}

fn put(g: [str], W: int, x: int, y: int, ch: str, c: [int]) {
    if x >= c[0] and x < c[2] and y >= c[1] and y < c[3] { g[y * W + x] = ch }
}

fn draw_text(n: Node, g: [str], W: int, c: [int]) {
    for li in range(len(n.lines)) {
        if li >= n.bh { break }
        if n.bw == 0 { break }
        let s = n.lines[li]
        let out = s
        let off = 0
        if len(s) > n.bw {
            out = s[:n.bw - 1] + "~"
        } elif n.align == "end" {
            off = n.bw - len(s)
        } elif n.align == "center" {
            off = (n.bw - len(s)) // 2
        }
        let yy = n.y + li
        for j in range(len(out)) {
            put(g, W, n.x + off + j, yy, out[j], c)
        }
    }
}

fn draw(n: Node, g: [str], W: int, c: [int]) {
    if n.kind == 2 {
        draw_text(n, g, W, c)
        return
    }
    let edge = n.pad
    if n.border {
        edge += 1
        if n.bw < 2 or n.bh < 2 {
            let xa = imax(n.x, c[0])
            let xb = imin(n.x + n.bw, c[2])
            let ya = imax(n.y, c[1])
            let yb = imin(n.y + n.bh, c[3])
            for yy in range(ya, yb) {
                for xx in range(xa, xb) {
                    g[yy * W + xx] = "#"
                }
            }
            return
        }
        let x1 = n.x + n.bw - 1
        let y1 = n.y + n.bh - 1
        for xx in range(n.x, x1 + 1) {
            put(g, W, xx, n.y, "-", c)
            put(g, W, xx, y1, "-", c)
        }
        for yy in range(n.y, y1 + 1) {
            put(g, W, n.x, yy, "|", c)
            put(g, W, x1, yy, "|", c)
        }
        put(g, W, n.x, n.y, "+", c)
        put(g, W, x1, n.y, "+", c)
        put(g, W, n.x, y1, "+", c)
        put(g, W, x1, y1, "+", c)
    }
    let ix = n.x + edge
    let iy = n.y + edge
    let iw = imax(0, n.bw - 2 * edge)
    let ih = imax(0, n.bh - 2 * edge)
    let c2 = [imax(c[0], ix), imax(c[1], iy), imin(c[2], ix + iw), imin(c[3], iy + ih)]
    for ch in n.children {
        draw(ch, g, W, c2)
    }
}

fn main() {
    let screens: [Screen] = []
    let stack: [Node] = []
    let cur = Screen()
    for raw in read_lines() {
        if len(raw.strip()) == 0 { continue }
        if raw.startswith("screen ") {
            let parts = raw.strip().split(" ")
            let sc = Screen()
            sc.sw = int(parts[1])
            sc.sh = int(parts[2])
            screens.append(sc)
            cur = sc
            stack = []
            continue
        }
        let indent = 0
        while indent < len(raw) and raw[indent] == " " {
            indent += 1
        }
        let level = indent // 2
        let body = raw[indent:]
        let qpos = body.find("\"")
        let attrs = body
        let content = ""
        if qpos >= 0 {
            let qend = body.rfind("\"")
            content = body[qpos + 1:qend]
            attrs = body[:qpos]
        }
        let words: [str] = []
        for t in attrs.split(" ") {
            if t != "" { words.append(t) }
        }
        let nd = Node()
        let kname = words[0]
        if kname == "row" {
            nd.kind = 0
        } elif kname == "col" {
            nd.kind = 1
        } else {
            nd.kind = 2
        }
        if nd.kind == 2 { nd.align = "start" }
        for wi in range(1, len(words)) {
            let tok = words[wi]
            let eq = tok.find("=")
            if eq < 0 {
                if tok == "border" {
                    nd.border = true
                } elif tok == "hidden" {
                    nd.hidden = true
                }
            } else {
                let key = tok[:eq]
                let val = tok[eq + 1:]
                if key == "id" {
                    nd.name = val
                } elif key == "w" {
                    nd.w = int(val)
                } elif key == "h" {
                    nd.h = int(val)
                } elif key == "grow" {
                    nd.grow = int(val)
                } elif key == "min" {
                    nd.minv = int(val)
                } elif key == "max" {
                    nd.maxv = int(val)
                } elif key == "pad" {
                    nd.pad = int(val)
                } elif key == "gap" {
                    nd.gap = int(val)
                } elif key == "margin" {
                    nd.margin = int(val)
                } elif key == "justify" {
                    nd.justify = val
                } elif key == "align" {
                    nd.align = val
                }
            }
        }
        if nd.kind == 2 {
            let fixed = content.replace("\\n", "\n")
            nd.lines = fixed.split("\n")
        }
        while len(stack) > level {
            stack.pop()
        }
        if level > 0 and stack[level - 1].hidden {
            nd.hidden = true
        }
        if not nd.hidden {
            if level == 0 {
                cur.roots.append(nd)
            } else {
                stack[level - 1].children.append(nd)
            }
        }
        stack.append(nd)
        cur.nodes.append(nd)
    }
    for sc in screens {
        let g = ["."] * (sc.sw * sc.sh)
        if len(sc.roots) > 0 {
            let root = sc.roots[0]
            measure(root)
            layout(root, 0, 0, sc.sw, sc.sh)
            draw(root, g, sc.sw, [0, 0, sc.sw, sc.sh])
        }
        print("screen", sc.sw, sc.sh)
        for y in range(sc.sh) {
            print("".join(g[y * sc.sw:(y + 1) * sc.sw]))
        }
        for nd in sc.nodes {
            if nd.name != "" {
                if nd.hidden {
                    print(nd.name, "hidden")
                } else {
                    print(nd.name, nd.x, nd.y, nd.bw, nd.bh)
                }
            }
        }
    }
}
```