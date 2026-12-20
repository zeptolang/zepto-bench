The change adds `margin=N` and `hidden` to the existing layout program. Hidden nodes are kept out of the tree, so measuring, layout and drawing skip them, and the id list prints them as `NAME hidden`. I checked the example's `bar`, `a`, `c` and `e` boxes by hand against the rules, and they match.

```zepto
struct Node {
    kind: str
    id: str = ""
    fixw: bool = false
    w: int = 0
    fixh: bool = false
    h: int = 0
    grow: int = 0
    minv: int = 0
    maxv: int = 1000000000000
    pad: int = 0
    gap: int = 0
    margin: int = 0
    border: bool = false
    hidden: bool = false
    gone: bool = false
    justify: str = "start"
    align: str = "stretch"
    lines: [str] = []
    children: [Node] = []
    natw: int = 0
    nath: int = 0
    bx: int = 0
    by: int = 0
    bw: int = 0
    bh: int = 0
}

struct Screen { width: int, height: int, roots: [Node] = [], nodes: [Node] = [] }

struct Rect { x0: int, y0: int, x1: int, y1: int }

fn parse_node(rest: str) -> Node {
    let q = rest.find("\"")
    let head = rest
    let lines: [str] = [""]
    if q >= 0 {
        let rq = rest.rfind("\"")
        head = rest[0:q]
        let body = rest[q + 1:rq]
        lines = body.split("\\n")
    }
    let toks = head.split()
    let nd = Node(kind=toks[0])
    nd.lines = lines
    if nd.kind == "text" { nd.align = "start" }
    for t in toks[1:] {
        if t == "border" {
            nd.border = true
        } elif t == "hidden" {
            nd.hidden = true
        } else {
            let kv = t.split("=")
            let key = kv[0]
            let val = kv[1]
            if key == "id" {
                nd.id = val
            } elif key == "w" {
                nd.fixw = true
                nd.w = int(val)
            } elif key == "h" {
                nd.fixh = true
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
    return nd
}

fn parse_screens(lines: [str]) -> [Screen] {
    let screens: [Screen] = []
    let stack: [Node] = []
    for raw in lines {
        let line = raw.rstrip()
        if line == "" { continue }
        if line.startswith("screen ") {
            let parts = line.split()
            screens.append(Screen(width=int(parts[1]), height=int(parts[2])))
            stack.clear()
        } else {
            let ind = 0
            while ind < len(line) and line[ind] == " " {
                ind += 1
            }
            let level = ind // 2
            let nd = parse_node(line[ind:])
            let cur = screens[len(screens) - 1]
            while len(stack) > level {
                stack.pop()
            }
            let gone = nd.hidden
            if level == 0 {
                cur.roots.append(nd)
            } else {
                let par = stack[level - 1]
                if par.gone { gone = true }
                if not gone { par.children.append(nd) }
            }
            nd.gone = gone
            stack.append(nd)
            cur.nodes.append(nd)
        }
    }
    return screens
}

fn measure(nd: Node) {
    if nd.kind == "text" {
        let mw = 0
        for s in nd.lines {
            if len(s) > mw { mw = len(s) }
        }
        nd.natw = mw
        nd.nath = len(nd.lines)
    } else {
        for c in nd.children {
            measure(c)
        }
        let edge = nd.pad
        if nd.border { edge += 1 }
        let total = 0
        let mx = 0
        for c in nd.children {
            if nd.kind == "row" {
                total += c.natw + 2 * c.margin
                if c.nath + 2 * c.margin > mx { mx = c.nath + 2 * c.margin }
            } else {
                total += c.nath + 2 * c.margin
                if c.natw + 2 * c.margin > mx { mx = c.natw + 2 * c.margin }
            }
        }
        let gaps = len(nd.children) - 1
        if gaps < 0 { gaps = 0 }
        total += gaps * nd.gap
        if nd.kind == "row" {
            nd.natw = total + 2 * edge
            nd.nath = mx + 2 * edge
        } else {
            nd.nath = total + 2 * edge
            nd.natw = mx + 2 * edge
        }
    }
    if nd.fixw { nd.natw = nd.w }
    if nd.fixh { nd.nath = nd.h }
}

fn layout(nd: Node, x: int, y: int, bw: int, bh: int) {
    nd.bx = x
    nd.by = y
    nd.bw = bw
    nd.bh = bh
    if nd.kind == "text" { return }
    let edge = nd.pad
    if nd.border { edge += 1 }
    let ix = x + edge
    let iy = y + edge
    let iw = bw - 2 * edge
    if iw < 0 { iw = 0 }
    let ih = bh - 2 * edge
    if ih < 0 { ih = 0 }
    layout_children(nd, ix, iy, iw, ih)
}

fn layout_children(nd: Node, ix: int, iy: int, iw: int, ih: int) {
    let kids = nd.children
    let k = len(kids)
    if k == 0 { return }
    let isrow = nd.kind == "row"
    let mainlen = ih
    let crosslen = iw
    let mstart = iy
    let cstart = ix
    if isrow {
        mainlen = iw
        crosslen = ih
        mstart = ix
        cstart = iy
    }
    let mtotal = mainlen - nd.gap * (k - 1)
    let sizes: [int] = []
    let used = 0
    for c in kids {
        let s = c.nath
        if isrow { s = c.natw }
        sizes.append(s)
        used += s
        mtotal -= 2 * c.margin
    }
    let rest = mtotal - used

    if rest > 0 {
        let active: [int] = []
        for i in range(k) {
            if kids[i].grow > 0 and sizes[i] < kids[i].maxv { active.append(i) }
        }
        while len(active) > 0 and rest > 0 {
            let g = 0
            for i in active {
                g += kids[i].grow
            }
            let sh: [int] = []
            for i in active {
                sh.append(rest * kids[i].grow // g)
            }
            let anyr = false
            let rf: [bool] = []
            for j in range(len(active)) {
                let i = active[j]
                let r = sizes[i] + sh[j] >= kids[i].maxv
                rf.append(r)
                if r { anyr = true }
            }
            if anyr {
                let nact: [int] = []
                for j in range(len(active)) {
                    let i = active[j]
                    if rf[j] {
                        rest -= kids[i].maxv - sizes[i]
                        sizes[i] = kids[i].maxv
                    } else {
                        nact.append(i)
                    }
                }
                active = nact
            } else {
                for j in range(len(active)) {
                    let i = active[j]
                    sizes[i] += sh[j]
                    rest -= sh[j]
                }
                let t = 0
                while rest > 0 and t < len(active) {
                    sizes[active[t]] += 1
                    rest -= 1
                    t += 1
                }
                active = []
            }
        }
    }

    if rest < 0 {
        while rest < 0 {
            let best = -1
            let bs = -1
            for i in range(k) {
                let fm = kids[i].fixh
                if isrow { fm = kids[i].fixw }
                if not fm and sizes[i] > 0 and sizes[i] > kids[i].minv and sizes[i] >= bs {
                    best = i
                    bs = sizes[i]
                }
            }
            if best < 0 { break }
            sizes[best] -= 1
            rest += 1
        }
    }

    used = 0
    for s in sizes {
        used += s
    }
    let free = mtotal - used
    let extra: [int] = []
    for i in range(k) {
        extra.append(0)
    }
    let startoff = 0
    if free > 0 {
        if nd.justify == "center" {
            startoff = free // 2
        } elif nd.justify == "end" {
            startoff = free
        } elif nd.justify == "between" and k >= 2 {
            let gcount = k - 1
            let each = free // gcount
            let rr = free % gcount
            for g in range(gcount) {
                extra[g] = each
                if g < rr { extra[g] = each + 1 }
            }
        }
    }

    let pos = mstart + startoff
    for i in range(k) {
        let c = kids[i]
        let fc = c.fixh
        let fcs = c.h
        let natc = c.nath
        if not isrow {
            fc = c.fixw
            fcs = c.w
            natc = c.natw
        }
        let cl = crosslen - 2 * c.margin
        if cl < 0 { cl = 0 }
        let cs = 0
        if fc {
            cs = fcs
        } elif nd.align == "stretch" {
            cs = cl
        } else {
            cs = min(cl, natc)
        }
        let d = cl - cs
        let off = 0
        if d > 0 {
            if nd.align == "center" {
                off = d // 2
            } elif nd.align == "end" {
                off = d
            }
        }
        let mainpos = pos + c.margin
        if isrow {
            layout(c, mainpos, cstart + c.margin + off, sizes[i], cs)
        } else {
            layout(c, cstart + c.margin + off, mainpos, cs, sizes[i])
        }
        pos = mainpos + sizes[i] + c.margin
        if i < k - 1 { pos += nd.gap + extra[i] }
    }
}

fn inter(a: Rect, b: Rect) -> Rect {
    return Rect(max(a.x0, b.x0), max(a.y0, b.y0), min(a.x1, b.x1), min(a.y1, b.y1))
}

fn put(grid: [[str]], cl: Rect, x: int, y: int, ch: str) {
    if x >= cl.x0 and x < cl.x1 and y >= cl.y0 and y < cl.y1 { grid[y][x] = ch }
}

fn draw_text(nd: Node, grid: [[str]], cl: Rect) {
    if nd.bw <= 0 { return }
    let n = len(nd.lines)
    if nd.bh < n { n = nd.bh }
    for r in range(n) {
        let s = nd.lines[r]
        let disp = s
        if len(s) > nd.bw { disp = s[0:nd.bw - 1] + "~" }
        let ln = len(disp)
        let off = 0
        if nd.align == "end" {
            off = nd.bw - ln
        } elif nd.align == "center" {
            off = (nd.bw - ln) // 2
        }
        for j in range(ln) {
            put(grid, cl, nd.bx + off + j, nd.by + r, disp[j])
        }
    }
}

fn draw(nd: Node, grid: [[str]], cl: Rect) {
    if nd.kind == "text" {
        draw_text(nd, grid, cl)
        return
    }
    if nd.border {
        if nd.bw >= 2 and nd.bh >= 2 {
            let x0 = nd.bx
            let y0 = nd.by
            let x1 = nd.bx + nd.bw - 1
            let y1 = nd.by + nd.bh - 1
            for x in range(x0, x1 + 1) {
                put(grid, cl, x, y0, "-")
                put(grid, cl, x, y1, "-")
            }
            for y in range(y0, y1 + 1) {
                put(grid, cl, x0, y, "|")
                put(grid, cl, x1, y, "|")
            }
            put(grid, cl, x0, y0, "+")
            put(grid, cl, x1, y0, "+")
            put(grid, cl, x0, y1, "+")
            put(grid, cl, x1, y1, "+")
        } else {
            for y in range(nd.by, nd.by + nd.bh) {
                for x in range(nd.bx, nd.bx + nd.bw) {
                    put(grid, cl, x, y, "#")
                }
            }
            return
        }
    }
    let edge = nd.pad
    if nd.border { edge += 1 }
    let inner = Rect(nd.bx + edge, nd.by + edge, nd.bx + nd.bw - edge, nd.by + nd.bh - edge)
    let ncl = inter(cl, inner)
    for c in nd.children {
        draw(c, grid, ncl)
    }
}

fn main() {
    let screens = parse_screens(read_lines())
    for s in screens {
        let root = s.roots[0]
        let grid: [[str]] = []
        for y in range(s.height) {
            grid.append(["."] * s.width)
        }
        if not root.gone {
            measure(root)
            layout(root, 0, 0, s.width, s.height)
            draw(root, grid, Rect(0, 0, s.width, s.height))
        }
        print(f"screen {s.width} {s.height}")
        for row in grid {
            print("".join(row))
        }
        for nd in s.nodes {
            if nd.id != "" {
                if nd.gone {
                    print(f"{nd.id} hidden")
                } else {
                    print(f"{nd.id} {nd.bx} {nd.by} {nd.bw} {nd.bh}")
                }
            }
        }
    }
}
```