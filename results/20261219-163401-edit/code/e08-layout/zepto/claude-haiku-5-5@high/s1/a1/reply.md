# Changes

- **Parsing:** `margin=N` and `hidden` are new attributes. A hidden node is never attached to its parent's child list, so the parent is laid out without it and nothing below it is measured or drawn. A `gone` flag marks hidden nodes and everything below them, and the output prints those as `NAME hidden`.
- **Natural size:** each child adds `2 × margin` in both directions.
- **Main direction:** `avail` is reduced by `2 × margin` of every child. Each child starts `margin` later, and the running position also skips the trailing margin.
- **Cross direction:** the cross size is computed from the inner size minus `2 × margin` (at least 0), and the child is offset by its margin before `align` applies.
- **Root:** a hidden root skips measuring, placing and drawing, so the grid stays all `.`.

```zepto
struct Node {
    kind: int = 0
    ident: str = ""
    wfix: int = -1
    hfix: int = -1
    grow: int = 0
    mn: int = 0
    mx: int = 1000000000
    pad: int = 0
    gap: int = 0
    margin: int = 0
    border: bool = false
    hidden: bool = false
    gone: bool = false
    justify: str = "start"
    align: str = "stretch"
    lines: [str] = []
    kids: [int] = []
    nw: int = 0
    nh: int = 0
    bx: int = 0
    by: int = 0
    bw: int = 0
    bh: int = 0
}

struct Screen { w: int = 0, h: int = 0, nodes: [Node] = [] }

fn set_attr(nd: Node, key: str, val: str) {
    if key == "id" {
        nd.ident = val
    } elif key == "w" {
        nd.wfix = int(val)
    } elif key == "h" {
        nd.hfix = int(val)
    } elif key == "grow" {
        nd.grow = int(val)
    } elif key == "min" {
        nd.mn = int(val)
    } elif key == "max" {
        nd.mx = int(val)
    } elif key == "pad" {
        nd.pad = int(val)
    } elif key == "gap" {
        nd.gap = int(val)
    } elif key == "margin" {
        nd.margin = int(val)
    } elif key == "hidden" {
        nd.hidden = true
    } elif key == "border" {
        nd.border = true
    } elif key == "justify" {
        nd.justify = val
    } elif key == "align" {
        nd.align = val
    }
}

fn edge_of(nd: Node) -> int {
    let e = nd.pad
    if nd.border { e += 1 }
    return e
}

fn measure(nodes: [Node], i: int) {
    let nd = nodes[i]
    if nd.kind == 2 {
        let mw = 0
        for ln in nd.lines {
            if len(ln) > mw { mw = len(ln) }
        }
        nd.nw = mw
        nd.nh = len(nd.lines)
    } else {
        for c in nd.kids {
            measure(nodes, c)
        }
        let e = edge_of(nd)
        let n = len(nd.kids)
        let msum = 0
        let cmax = 0
        for c in nd.kids {
            let cn = nodes[c]
            let mm = if nd.kind == 0 { cn.nw } else { cn.nh }
            let cc = if nd.kind == 0 { cn.nh } else { cn.nw }
            msum += mm + 2 * cn.margin
            if cc + 2 * cn.margin > cmax { cmax = cc + 2 * cn.margin }
        }
        if n > 1 { msum += nd.gap * (n - 1) }
        if nd.kind == 0 {
            nd.nw = msum + 2 * e
            nd.nh = cmax + 2 * e
        } else {
            nd.nh = msum + 2 * e
            nd.nw = cmax + 2 * e
        }
    }
    if nd.wfix >= 0 { nd.nw = nd.wfix }
    if nd.hfix >= 0 { nd.nh = nd.hfix }
}

fn cross_size(cn: Node, horiz: bool, ctot: int, palign: str) -> int {
    let cfix = if horiz { cn.hfix } else { cn.wfix }
    if cfix >= 0 { return cfix }
    if palign == "stretch" { return ctot }
    let nc = if horiz { cn.nh } else { cn.nw }
    return min(ctot, nc)
}

fn place(nodes: [Node], i: int, x: int, y: int, w: int, h: int) {
    let nd = nodes[i]
    nd.bx = x
    nd.by = y
    nd.bw = w
    nd.bh = h
    if nd.kind == 2 { return }
    let n = len(nd.kids)
    if n == 0 { return }
    let e = edge_of(nd)
    let ix = x + e
    let iy = y + e
    let iw = max(0, w - 2 * e)
    let ih = max(0, h - 2 * e)
    let horiz = nd.kind == 0
    let mtot = if horiz { iw } else { ih }
    let ctot = if horiz { ih } else { iw }
    let avail = mtot - nd.gap * (n - 1)

    let sizes: [int] = []
    let fixed: [bool] = []
    let grows: [int] = []
    let maxs: [int] = []
    let mins: [int] = []
    let active: [bool] = []
    let total = 0
    for c in nd.kids {
        let cn = nodes[c]
        let s = if horiz { cn.nw } else { cn.nh }
        let isfix = if horiz { cn.wfix >= 0 } else { cn.hfix >= 0 }
        sizes.append(s)
        fixed.append(isfix)
        grows.append(cn.grow)
        maxs.append(cn.mx)
        mins.append(cn.mn)
        total += s
        avail = avail - 2 * cn.margin
    }

    let rest = avail - total
    if rest > 0 {
        for k in range(n) {
            active.append(grows[k] > 0 and sizes[k] < maxs[k])
        }
        while rest > 0 {
            let gsum = 0
            let anyact = false
            for k in range(n) {
                if active[k] {
                    gsum += grows[k]
                    anyact = true
                }
            }
            if not anyact { break }
            let capped: [bool] = []
            let anycap = false
            for k in range(n) {
                let f = false
                if active[k] {
                    let share = rest * grows[k] // gsum
                    if sizes[k] + share >= maxs[k] {
                        f = true
                        anycap = true
                    }
                }
                capped.append(f)
            }
            if anycap {
                for k in range(n) {
                    if capped[k] {
                        rest = rest - (maxs[k] - sizes[k])
                        sizes[k] = maxs[k]
                        active[k] = false
                    }
                }
            } else {
                let given = 0
                for k in range(n) {
                    if active[k] {
                        let share = rest * grows[k] // gsum
                        sizes[k] = sizes[k] + share
                        given += share
                    }
                }
                let left = rest - given
                for k in range(n) {
                    if left > 0 and active[k] {
                        sizes[k] = sizes[k] + 1
                        left -= 1
                    }
                }
                rest = 0
            }
        }
    }

    if rest < 0 {
        let tot = 0
        for s in sizes {
            tot += s
        }
        while tot > avail {
            let best = -1
            for k in range(n) {
                if not fixed[k] and sizes[k] > 0 and sizes[k] > mins[k] {
                    if best < 0 or sizes[k] >= sizes[best] { best = k }
                }
            }
            if best < 0 { break }
            sizes[best] = sizes[best] - 1
            tot -= 1
        }
    }

    let used = 0
    for s in sizes {
        used += s
    }
    let free = avail - used
    let shift = 0
    let extra: [int] = []
    for k in range(n) {
        extra.append(0)
    }
    if free > 0 {
        if nd.justify == "center" {
            shift = free // 2
        } elif nd.justify == "end" {
            shift = free
        } elif nd.justify == "between" and n >= 2 {
            let gcount = n - 1
            let each = free // gcount
            let r = free % gcount
            for k in range(gcount) {
                extra[k] = each
                if k < r { extra[k] = extra[k] + 1 }
            }
        }
    }

    let pos = 0
    if horiz {
        pos = ix + shift
    } else {
        pos = iy + shift
    }
    for k in range(n) {
        let c = nd.kids[k]
        let cn = nodes[c]
        let mg = cn.margin
        let cavail = max(0, ctot - 2 * mg)
        let cs = cross_size(cn, horiz, cavail, nd.align)
        let d = cavail - cs
        let off = 0
        if d > 0 {
            if nd.align == "center" {
                off = d // 2
            } elif nd.align == "end" {
                off = d
            }
        }
        let start = pos + mg
        if horiz {
            place(nodes, c, start, iy + mg + off, sizes[k], cs)
        } else {
            place(nodes, c, ix + mg + off, start, cs, sizes[k])
        }
        pos = start + sizes[k] + mg + nd.gap + extra[k]
    }
}

fn put(grid: [[str]], x0: int, y0: int, x1: int, y1: int, x: int, y: int, ch: str) {
    if x >= x0 and x < x1 and y >= y0 and y < y1 {
        let row = grid[y]
        row[x] = ch
    }
}

fn draw(nodes: [Node], i: int, grid: [[str]], x0: int, y0: int, x1: int, y1: int) {
    let nd = nodes[i]
    if nd.kind == 2 {
        if nd.bw > 0 {
            let r = 0
            while r < nd.bh and r < len(nd.lines) {
                let ln = nd.lines[r]
                let text = ln
                if len(ln) > nd.bw { text = ln[0:nd.bw - 1] + "~" }
                let off = 0
                if nd.align == "end" {
                    off = nd.bw - len(text)
                } elif nd.align == "center" {
                    off = (nd.bw - len(text)) // 2
                }
                for j in range(len(text)) {
                    put(grid, x0, y0, x1, y1, nd.bx + off + j, nd.by + r, text[j])
                }
                r += 1
            }
        }
        return
    }
    let e = edge_of(nd)
    if nd.border {
        if nd.bw >= 2 and nd.bh >= 2 {
            for xx in range(nd.bw) {
                put(grid, x0, y0, x1, y1, nd.bx + xx, nd.by, "-")
                put(grid, x0, y0, x1, y1, nd.bx + xx, nd.by + nd.bh - 1, "-")
            }
            for yy in range(nd.bh) {
                put(grid, x0, y0, x1, y1, nd.bx, nd.by + yy, "|")
                put(grid, x0, y0, x1, y1, nd.bx + nd.bw - 1, nd.by + yy, "|")
            }
            put(grid, x0, y0, x1, y1, nd.bx, nd.by, "+")
            put(grid, x0, y0, x1, y1, nd.bx + nd.bw - 1, nd.by, "+")
            put(grid, x0, y0, x1, y1, nd.bx, nd.by + nd.bh - 1, "+")
            put(grid, x0, y0, x1, y1, nd.bx + nd.bw - 1, nd.by + nd.bh - 1, "+")
        } else {
            for yy in range(nd.bh) {
                for xx in range(nd.bw) {
                    put(grid, x0, y0, x1, y1, nd.bx + xx, nd.by + yy, "#")
                }
            }
            return
        }
    }
    let ix = nd.bx + e
    let iy = nd.by + e
    let iw = max(0, nd.bw - 2 * e)
    let ih = max(0, nd.bh - 2 * e)
    let cx0 = max(x0, ix)
    let cy0 = max(y0, iy)
    let cx1 = min(x1, ix + iw)
    let cy1 = min(y1, iy + ih)
    for c in nd.kids {
        draw(nodes, c, grid, cx0, cy0, cx1, cy1)
    }
}

fn main() {
    let lines = read_lines()
    let screens: [Screen] = []
    let stk: [int] = []
    for line in lines {
        let k = 0
        while k < len(line) and line[k] == " " {
            k += 1
        }
        let body = line[k:len(line)].strip()
        if len(body) == 0 { continue }
        if body.startswith("screen ") {
            let parts = body.split()
            screens.append(Screen(w=int(parts[1]), h=int(parts[2])))
            stk.clear()
            continue
        }
        let sc = screens[len(screens) - 1]
        let level = k // 2
        let nd = Node()
        let q = body.find("\"")
        let attrs = body
        let content = ""
        if q >= 0 {
            attrs = body[0:q]
            content = body[q + 1:len(body) - 1]
        }
        let toks = attrs.split()
        let kw = toks[0]
        if kw == "row" {
            nd.kind = 0
        } elif kw == "col" {
            nd.kind = 1
        } else {
            nd.kind = 2
        }
        nd.align = if nd.kind < 2 { "stretch" } else { "start" }
        for j in range(1, len(toks)) {
            let t = toks[j]
            let eq = t.find("=")
            if eq < 0 {
                set_attr(nd, t, "")
            } else {
                set_attr(nd, t[0:eq], t[eq + 1:len(t)])
            }
        }
        if nd.kind == 2 { nd.lines = content.split("\\n") }
        nd.gone = nd.hidden
        let idx = len(sc.nodes)
        sc.nodes.append(nd)
        while len(stk) > level {
            stk.pop()
        }
        if level > 0 {
            let par = sc.nodes[stk[level - 1]]
            if par.gone { nd.gone = true }
            if not nd.gone { par.kids.append(idx) }
        }
        stk.append(idx)
    }

    for sc in screens {
        let grid: [[str]] = []
        for _ in range(sc.h) {
            grid.append(["."] * sc.w)
        }
        if len(sc.nodes) > 0 and not sc.nodes[0].hidden {
            measure(sc.nodes, 0)
            place(sc.nodes, 0, 0, 0, sc.w, sc.h)
            draw(sc.nodes, 0, grid, 0, 0, sc.w, sc.h)
        }
        print("screen", sc.w, sc.h)
        for row in grid {
            print("".join(row))
        }
        for nd in sc.nodes {
            if len(nd.ident) > 0 {
                if nd.gone {
                    print(nd.ident, "hidden")
                } else {
                    print(nd.ident, nd.bx, nd.by, nd.bw, nd.bh)
                }
            }
        }
    }
}
```