This change adds per-column tab stops (`ESC H`, `g`) and the alternate screen (`?1049h`/`?1049l`). Alternate-screen scrolling never adds to the history. `ESC c` resets the tab stops and leaves the alternate screen without restoring anything. The output appends ` alt` to the cursor line while the alternate screen is active. I traced the example by hand and it matches the expected output.

```zepto
# Terminal screen simulator.
#
# Screen cells are stored in flat lists (index = row * sw + col).
# A style is an int: bit 0 bold, bit 1 underline, bit 2 reverse,
# bits 3..11 foreground (colour + 1, 0 = default),
# bits 12..20 background (colour + 1, 0 = default). Style 0 is the default style.

let sw = 1
let sh = 1
let chs: [int] = []
let sts: [int] = []
let cx = 0
let cy = 0
let wrapf = false
let cur = 0
let top = 0
let bot = 0
let svx = 0
let svy = 0
let svwrap = false
let svst = 0
let autowrap = true
let vis = true
let hist: [str] = []
let bells = 0
let tabs: [bool] = []
let altf = false
let alt_chs: [int] = []
let alt_sts: [int] = []
let alt_cx = 0
let alt_cy = 0
let alt_wrap = false
let alt_cur = 0

fn mk(fl: int, fg: int, bg: int) -> int {
    return fl | ((fg + 1) << 3) | ((bg + 1) << 12)
}

fn fg_of(st: int) -> int {
    return ((st >> 3) & 511) - 1
}

fn bg_of(st: int) -> int {
    return ((st >> 12) & 511) - 1
}

fn bstyle() -> int {
    return mk(0, -1, bg_of(cur))
}

fn row_str(r: int) -> str {
    let parts: [str] = []
    for c in range(sw) {
        parts.append(chr(chs[r * sw + c]))
    }
    return "".join(parts)
}

fn blank_range(a: int, b: int) {
    let bs = bstyle()
    for i in range(a, b) {
        chs[i] = 32
        sts[i] = bs
    }
}

fn scroll_up(t: int, b: int, k0: int, keep: bool) {
    let size = b - t + 1
    let k = min(k0, size)
    if k <= 0 { return }
    if keep and not altf {
        for r in range(t, t + k) {
            hist.append(row_str(r))
        }
    }
    for r in range(t, b - k + 1) {
        for c in range(sw) {
            chs[r * sw + c] = chs[(r + k) * sw + c]
            sts[r * sw + c] = sts[(r + k) * sw + c]
        }
    }
    blank_range((b - k + 1) * sw, (b + 1) * sw)
}

fn scroll_down(t: int, b: int, k0: int) {
    let size = b - t + 1
    let k = min(k0, size)
    if k <= 0 { return }
    let r = b
    while r >= t + k {
        for c in range(sw) {
            chs[r * sw + c] = chs[(r - k) * sw + c]
            sts[r * sw + c] = sts[(r - k) * sw + c]
        }
        r -= 1
    }
    blank_range(t * sw, (t + k) * sw)
}

fn line_down() {
    if cy == bot {
        scroll_up(top, bot, 1, top == 0)
    } elif cy < sh - 1 {
        cy += 1
    }
}

fn line_up() {
    if cy == top {
        scroll_down(top, bot, 1)
    } elif cy > 0 {
        cy -= 1
    }
}

fn printable(c: int) {
    if wrapf {
        cx = 0
        line_down()
        wrapf = false
    }
    chs[cy * sw + cx] = c
    sts[cy * sw + cx] = cur
    if cx < sw - 1 {
        cx += 1
    } elif autowrap {
        wrapf = true
    }
}

fn control(c: int) {
    if c == 13 {
        cx = 0
        wrapf = false
    } elif c == 10 {
        line_down()
        wrapf = false
    } elif c == 8 {
        if cx > 0 { cx -= 1 }
        wrapf = false
    } elif c == 9 {
        let nx = sw - 1
        for k in range(cx + 1, sw) {
            if tabs[k] {
                nx = k
                break
            }
        }
        cx = nx
        wrapf = false
    } elif c == 7 {
        bells += 1
    }
}

fn reset_term() {
    chs = [32] * (sw * sh)
    sts = [0] * (sw * sh)
    cx = 0
    cy = 0
    wrapf = false
    cur = 0
    top = 0
    bot = sh - 1
    svx = 0
    svy = 0
    svwrap = false
    svst = 0
    autowrap = true
    vis = true
    tabs = [false] * sw
    for k in range(sw) {
        if k % 8 == 0 { tabs[k] = true }
    }
    altf = false
}

fn enter_alt() {
    if altf { return }
    alt_chs = chs
    alt_sts = sts
    alt_cx = cx
    alt_cy = cy
    alt_wrap = wrapf
    alt_cur = cur
    chs = [32] * (sw * sh)
    sts = [0] * (sw * sh)
    blank_range(0, sw * sh)
    altf = true
}

fn leave_alt() {
    if not altf { return }
    chs = alt_chs
    sts = alt_sts
    cx = alt_cx
    cy = alt_cy
    wrapf = alt_wrap
    cur = alt_cur
    altf = false
}

fn esc2(d: str) {
    if d == "7" {
        svx = cx
        svy = cy
        svwrap = wrapf
        svst = cur
    } elif d == "8" {
        cx = svx
        cy = svy
        wrapf = svwrap
        cur = svst
    } elif d == "D" {
        line_down()
        wrapf = false
    } elif d == "M" {
        line_up()
        wrapf = false
    } elif d == "E" {
        cx = 0
        line_down()
        wrapf = false
    } elif d == "H" {
        tabs[cx] = true
    } elif d == "c" {
        reset_term()
    }
}

fn parse_nums(body: [int]) -> [int] {
    let out: [int] = []
    let acc = 0
    for v in body {
        if v == 59 {
            out.append(acc)
            acc = 0
        } else {
            acc = acc * 10 + (v - 48)
        }
    }
    out.append(acc)
    return out
}

fn nth(ns: [int], i: int) -> int {
    if i < len(ns) { return ns[i] }
    return 0
}

fn nth1(ns: [int], i: int) -> int {
    let v = nth(ns, i)
    if v == 0 { return 1 }
    return v
}

fn private_mode(ns: [int], on: bool) {
    for v in ns {
        if v == 7 {
            autowrap = on
            if not on { wrapf = false }
        }
        if v == 25 { vis = on }
        if v == 1049 {
            if on {
                enter_alt()
            } else {
                leave_alt()
            }
        }
    }
}

fn csi(ps: [int], f: int) {
    let q = false
    let st = 0
    if len(ps) > 0 and ps[0] == 63 {
        q = true
        st = 1
    }
    let body: [int] = []
    for i in range(st, len(ps)) {
        let v = ps[i]
        if v != 59 and (v < 48 or v > 57) { return }
        body.append(v)
    }
    let ns = parse_nums(body)
    let cmd = chr(f)
    if q {
        if cmd == "h" {
            private_mode(ns, true)
        } elif cmd == "l" {
            private_mode(ns, false)
        }
        return
    }
    let n1 = nth1(ns, 0)
    if cmd == "A" {
        let lim = 0
        if cy >= top { lim = top }
        cy = max(cy - n1, lim)
        wrapf = false
    } elif cmd == "B" {
        let lim = sh - 1
        if cy <= bot { lim = bot }
        cy = min(cy + n1, lim)
        wrapf = false
    } elif cmd == "C" {
        cx = min(cx + n1, sw - 1)
        wrapf = false
    } elif cmd == "D" {
        cx = max(cx - n1, 0)
        wrapf = false
    } elif cmd == "E" {
        let lim = sh - 1
        if cy <= bot { lim = bot }
        cy = min(cy + n1, lim)
        cx = 0
        wrapf = false
    } elif cmd == "F" {
        let lim = 0
        if cy >= top { lim = top }
        cy = max(cy - n1, lim)
        cx = 0
        wrapf = false
    } elif cmd == "G" {
        cx = min(n1 - 1, sw - 1)
        wrapf = false
    } elif cmd == "d" {
        cy = min(n1 - 1, sh - 1)
        wrapf = false
    } elif cmd == "H" or cmd == "f" {
        cy = min(n1 - 1, sh - 1)
        cx = min(nth1(ns, 1) - 1, sw - 1)
        wrapf = false
    } elif cmd == "@" {
        let row = cy * sw
        let c = sw - 1
        while c >= cx + n1 {
            chs[row + c] = chs[row + c - n1]
            sts[row + c] = sts[row + c - n1]
            c -= 1
        }
        blank_range(row + cx, row + min(cx + n1, sw))
    } elif cmd == "P" {
        let row = cy * sw
        for c in range(cx, sw) {
            if c + n1 <= sw - 1 {
                chs[row + c] = chs[row + c + n1]
                sts[row + c] = sts[row + c + n1]
            } else {
                chs[row + c] = 32
                sts[row + c] = bstyle()
            }
        }
    } elif cmd == "X" {
        let row = cy * sw
        blank_range(row + cx, row + min(cx + n1, sw))
    } elif cmd == "L" {
        if cy >= top and cy <= bot {
            scroll_down(cy, bot, n1)
            cx = 0
            wrapf = false
        }
    } elif cmd == "M" {
        if cy >= top and cy <= bot {
            scroll_up(cy, bot, n1, false)
            cx = 0
            wrapf = false
        }
    } elif cmd == "S" {
        scroll_up(top, bot, n1, top == 0)
    } elif cmd == "T" {
        scroll_down(top, bot, n1)
    } elif cmd == "J" {
        let n0 = nth(ns, 0)
        let here = cy * sw + cx
        if n0 == 0 {
            blank_range(here, sw * sh)
        } elif n0 == 1 {
            blank_range(0, here + 1)
        } elif n0 == 2 {
            blank_range(0, sw * sh)
        }
    } elif cmd == "K" {
        let n0 = nth(ns, 0)
        let row = cy * sw
        if n0 == 0 {
            blank_range(row + cx, row + sw)
        } elif n0 == 1 {
            blank_range(row, row + cx + 1)
        } elif n0 == 2 {
            blank_range(row, row + sw)
        }
    } elif cmd == "g" {
        let n0 = nth(ns, 0)
        if n0 == 0 {
            tabs[cx] = false
        } elif n0 == 3 {
            for k in range(sw) {
                tabs[k] = false
            }
        }
    } elif cmd == "r" {
        let t = nth1(ns, 0)
        let bb = nth(ns, 1)
        if bb == 0 or bb > sh { bb = sh }
        if t - 1 < bb - 1 {
            top = t - 1
            bot = bb - 1
            cx = 0
            cy = 0
            wrapf = false
        }
    } elif cmd == "m" {
        let fl = cur & 7
        let fg = fg_of(cur)
        let bg = bg_of(cur)
        let j = 0
        let na = len(ns)
        while j < na {
            let v = ns[j]
            if v == 0 {
                fl = 0
                fg = -1
                bg = -1
            } elif v == 1 {
                fl = fl | 1
            } elif v == 4 {
                fl = fl | 2
            } elif v == 7 {
                fl = fl | 4
            } elif v == 22 {
                fl = fl & 6
            } elif v == 24 {
                fl = fl & 5
            } elif v == 27 {
                fl = fl & 3
            } elif v >= 30 and v <= 37 {
                fg = v - 30
            } elif v >= 90 and v <= 97 {
                fg = v - 82
            } elif v == 39 {
                fg = -1
            } elif v >= 40 and v <= 47 {
                bg = v - 40
            } elif v >= 100 and v <= 107 {
                bg = v - 92
            } elif v == 49 {
                bg = -1
            } elif v == 38 or v == 48 {
                if j + 2 < na and ns[j + 1] == 5 {
                    let c = ns[j + 2]
                    if c <= 255 {
                        if v == 38 {
                            fg = c
                        } else {
                            bg = c
                        }
                    }
                    j += 2
                } else {
                    break
                }
            }
            j += 1
        }
        cur = mk(fl, fg, bg)
    }
}

fn pair_code(d: str) -> int {
    if d == "e" { return 27 }
    if d == "n" { return 10 }
    if d == "r" { return 13 }
    if d == "b" { return 8 }
    if d == "t" { return 9 }
    if d == "a" { return 7 }
    if d == "\\" { return 92 }
    return -1
}

fn decode(s: str) -> [int] {
    let cs: [int] = []
    let n = len(s)
    let i = 0
    while i < n {
        let ch = s[i]
        let pc = -1
        if ch == "\\" and i + 1 < n { pc = pair_code(s[i + 1]) }
        if pc >= 0 {
            cs.append(pc)
            i += 2
        } else {
            cs.append(ord(ch))
            i += 1
        }
    }
    return cs
}

fn run(cs: [int]) {
    let m = len(cs)
    let i = 0
    while i < m {
        let c = cs[i]
        if c == 27 {
            if i + 1 >= m { break }
            let d = cs[i + 1]
            if d == 91 {
                let k = i + 2
                while k < m and cs[k] >= 32 and cs[k] <= 63 {
                    k += 1
                }
                if k >= m { break }
                let f = cs[k]
                if f >= 64 and f <= 126 {
                    csi(cs[i + 2:k], f)
                    i = k + 1
                } else {
                    i = k
                }
            } elif d < 32 {
                i += 1
            } else {
                esc2(chr(d))
                i += 2
            }
        } elif c < 32 {
            control(c)
            i += 1
        } else {
            printable(c)
            i += 1
        }
    }
}

fn show() {
    let vs = "hidden"
    if vis { vs = "visible" }
    let tail = ""
    if wrapf { tail = " wrap" }
    if altf { tail = tail + " alt" }
    print(f"cursor {cx} {cy} {vs}{tail}")
    print(f"bells {bells}")
    let hn = len(hist)
    print(f"history {hn}")
    for line in hist {
        print("|" + line + "|")
    }
    print("screen")
    for r in range(sh) {
        print("|" + row_str(r) + "|")
    }
    print("styles")
    for r in range(sh) {
        let c = 0
        while c < sw {
            let st = sts[r * sw + c]
            let e = c
            while e + 1 < sw and sts[r * sw + e + 1] == st {
                e += 1
            }
            if st != 0 {
                let line = f"{r} {c}-{e}:"
                if (st & 1) != 0 { line = line + " bold" }
                if (st & 2) != 0 { line = line + " underline" }
                if (st & 4) != 0 { line = line + " reverse" }
                let fg = fg_of(st)
                if fg >= 0 { line = line + " fg=" + str(fg) }
                let bg = bg_of(st)
                if bg >= 0 { line = line + " bg=" + str(bg) }
                print(line)
            }
            c = e + 1
        }
    }
}

fn main() {
    let lines = read_lines()
    let hdr = lines[0].split()
    sw = int(hdr[0])
    sh = int(hdr[1])
    let s = "".join(lines[1:])
    reset_term()
    let cs = decode(s)
    run(cs)
    show()
}
```