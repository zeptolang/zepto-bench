This change adds tab stops (a per-column `[bool]` list, `ESC H`, and `g`), and the alternate screen (`?1049h`/`?1049l`). Scrolling into the history is suppressed while the alternate screen is active, and `ESC c` resets the tab stops and leaves the alternate screen. The output line gets ` alt` when it is active. I traced the example by hand and it produces the expected output.

```zepto
struct Term {
    w: int
    h: int
    chars: [[str]]
    styles: [[int]]
    cx: int
    cy: int
    wrap: bool
    cur: int
    top: int
    bottom: int
    scx: int
    scy: int
    swrap: bool
    sstyle: int
    autowrap: bool
    visible: bool
    history: [str]
    bells: int
    tabs: [bool]
    alt: bool
    alt_chars: [[str]]
    alt_styles: [[int]]
    alt_cx: int
    alt_cy: int
    alt_wrap: bool
    alt_cur: int
}

fn mkst(fl: int, fg: int, bg: int) -> int {
    return fl + 8 * (fg + 257 * bg)
}

fn defstyle() -> int {
    return mkst(0, 256, 256)
}

fn sfl(s: int) -> int {
    return s % 8
}

fn sfg(s: int) -> int {
    return (s // 8) % 257
}

fn sbg(s: int) -> int {
    return (s // 8) // 257
}

fn blank_st(t: Term) -> int {
    return mkst(0, 256, sbg(t.cur))
}

fn new_term(w: int, h: int) -> Term {
    let chars: [[str]] = []
    let styles: [[int]] = []
    for r in range(h) {
        let row: [str] = []
        let srow: [int] = []
        for c in range(w) {
            row.append(" ")
            srow.append(defstyle())
        }
        chars.append(row)
        styles.append(srow)
    }
    let hist: [str] = []
    let tabs: [bool] = []
    for c in range(w) {
        tabs.append(c % 8 == 0)
    }
    let ac: [[str]] = []
    let as2: [[int]] = []
    return Term(w, h, chars, styles, 0, 0, false, defstyle(), 0, h - 1, 0, 0, false, defstyle(), true, true, hist, 0, tabs, false, ac, as2, 0, 0, false, defstyle())
}

fn blank_row(t: Term, r: int) {
    let st = blank_st(t)
    let crow = t.chars[r]
    let srow = t.styles[r]
    for c in range(t.w) {
        crow[c] = " "
        srow[c] = st
    }
}

fn erase_flat(t: Term, a: int, b: int) {
    let w = t.w
    let st = blank_st(t)
    for idx in range(a, b) {
        let r = idx // w
        let c = idx % w
        let crow = t.chars[r]
        let srow = t.styles[r]
        crow[c] = " "
        srow[c] = st
    }
}

fn scroll_up(t: Term, top: int, bottom: int, k0: int, hist: bool) {
    let rows = bottom - top + 1
    let k = min(k0, rows)
    if k <= 0 { return }
    let sc: [[str]] = t.chars[top:top + k]
    let ss: [[int]] = t.styles[top:top + k]
    if hist and not t.alt {
        for row in sc {
            t.history.append("".join(row))
        }
    }
    for r in range(top, bottom - k + 1) {
        t.chars[r] = t.chars[r + k]
        t.styles[r] = t.styles[r + k]
    }
    for j in range(k) {
        let r = bottom - k + 1 + j
        t.chars[r] = sc[j]
        t.styles[r] = ss[j]
        blank_row(t, r)
    }
}

fn scroll_down(t: Term, top: int, bottom: int, k0: int) {
    let rows = bottom - top + 1
    let k = min(k0, rows)
    if k <= 0 { return }
    let sc: [[str]] = t.chars[bottom - k + 1:bottom + 1]
    let ss: [[int]] = t.styles[bottom - k + 1:bottom + 1]
    let r = bottom
    while r >= top + k {
        t.chars[r] = t.chars[r - k]
        t.styles[r] = t.styles[r - k]
        r -= 1
    }
    for j in range(k) {
        let q = top + j
        t.chars[q] = sc[j]
        t.styles[q] = ss[j]
        blank_row(t, q)
    }
}

fn line_down(t: Term) {
    if t.cy == t.bottom {
        scroll_up(t, t.top, t.bottom, 1, t.top == 0)
    } elif t.cy < t.h - 1 {
        t.cy += 1
    }
}

fn line_up(t: Term) {
    if t.cy == t.top {
        scroll_down(t, t.top, t.bottom, 1)
    } elif t.cy > 0 {
        t.cy -= 1
    }
}

fn cur_up(t: Term, n: int) {
    let lim = 0
    if t.cy >= t.top { lim = t.top }
    t.cy = max(t.cy - n, lim)
    t.wrap = false
}

fn cur_down(t: Term, n: int) {
    let lim = t.h - 1
    if t.cy <= t.bottom { lim = t.bottom }
    t.cy = min(t.cy + n, lim)
    t.wrap = false
}

fn put(t: Term, ch: str) {
    if t.wrap {
        t.cx = 0
        line_down(t)
        t.wrap = false
    }
    let crow = t.chars[t.cy]
    let srow = t.styles[t.cy]
    crow[t.cx] = ch
    srow[t.cx] = t.cur
    if t.cx < t.w - 1 {
        t.cx += 1
    } elif t.autowrap {
        t.wrap = true
    }
}

fn next_tab(t: Term) -> int {
    for c in range(t.cx + 1, t.w) {
        if t.tabs[c] { return c }
    }
    return t.w - 1
}

fn control(t: Term, o: int) {
    if o == 13 {
        t.cx = 0
        t.wrap = false
    } elif o == 10 {
        line_down(t)
        t.wrap = false
    } elif o == 8 {
        if t.cx > 0 { t.cx -= 1 }
        t.wrap = false
    } elif o == 9 {
        t.cx = next_tab(t)
        t.wrap = false
    } elif o == 7 {
        t.bells += 1
    }
}

fn enter_alt(t: Term) {
    if t.alt { return }
    t.alt = true
    t.alt_chars = t.chars
    t.alt_styles = t.styles
    t.alt_cx = t.cx
    t.alt_cy = t.cy
    t.alt_wrap = t.wrap
    t.alt_cur = t.cur
    let st = blank_st(t)
    let gc: [[str]] = []
    let gs: [[int]] = []
    for r in range(t.h) {
        let row: [str] = []
        let srow: [int] = []
        for c in range(t.w) {
            row.append(" ")
            srow.append(st)
        }
        gc.append(row)
        gs.append(srow)
    }
    t.chars = gc
    t.styles = gs
}

fn leave_alt(t: Term) {
    if not t.alt { return }
    t.chars = t.alt_chars
    t.styles = t.alt_styles
    t.cx = t.alt_cx
    t.cy = t.alt_cy
    t.wrap = t.alt_wrap
    t.cur = t.alt_cur
    t.alt = false
}

fn term_reset(t: Term) {
    t.cur = defstyle()
    for r in range(t.h) {
        blank_row(t, r)
    }
    t.cx = 0
    t.cy = 0
    t.wrap = false
    t.top = 0
    t.bottom = t.h - 1
    t.scx = 0
    t.scy = 0
    t.swrap = false
    t.sstyle = defstyle()
    t.autowrap = true
    t.visible = true
    for c in range(t.w) {
        t.tabs[c] = c % 8 == 0
    }
    t.alt = false
}

fn esc2(t: Term, nx: str) {
    if nx == "7" {
        t.scx = t.cx
        t.scy = t.cy
        t.swrap = t.wrap
        t.sstyle = t.cur
    } elif nx == "8" {
        t.cx = t.scx
        t.cy = t.scy
        t.wrap = t.swrap
        t.cur = t.sstyle
    } elif nx == "D" {
        line_down(t)
        t.wrap = false
    } elif nx == "M" {
        line_up(t)
        t.wrap = false
    } elif nx == "E" {
        t.cx = 0
        line_down(t)
        t.wrap = false
    } elif nx == "H" {
        t.tabs[t.cx] = true
    } elif nx == "c" {
        term_reset(t)
    }
}

fn def1(x: int) -> int {
    if x == 0 { return 1 }
    return x
}

fn nth(p: [int], i: int) -> int {
    if i < len(p) { return p[i] }
    return 0
}

fn valid_params(s: str) -> bool {
    for ch in s {
        if ch != ";" and (ch < "0" or ch > "9") { return false }
    }
    return true
}

fn nums_of(s: str) -> [int] {
    let res: [int] = []
    if s == "" {
        res.append(0)
        return res
    }
    for part in s.split(";") {
        if part == "" {
            res.append(0)
        } else {
            res.append(int(part))
        }
    }
    return res
}

fn setbit(fl: int, bit: int, on: bool) -> int {
    let has = (fl // bit) % 2 == 1
    if on and not has { return fl + bit }
    if not on and has { return fl - bit }
    return fl
}

fn sgr(t: Term, p: [int]) {
    let fl = sfl(t.cur)
    let fg = sfg(t.cur)
    let bg = sbg(t.cur)
    let L = len(p)
    let i = 0
    while i < L {
        let v = p[i]
        if v == 38 or v == 48 {
            if i + 2 < L and p[i + 1] == 5 {
                let c = p[i + 2]
                if c <= 255 {
                    if v == 38 {
                        fg = c
                    } else {
                        bg = c
                    }
                }
                i += 3
                continue
            }
            break
        }
        if v == 0 {
            fl = 0
            fg = 256
            bg = 256
        } elif v == 1 {
            fl = setbit(fl, 1, true)
        } elif v == 4 {
            fl = setbit(fl, 2, true)
        } elif v == 7 {
            fl = setbit(fl, 4, true)
        } elif v == 22 {
            fl = setbit(fl, 1, false)
        } elif v == 24 {
            fl = setbit(fl, 2, false)
        } elif v == 27 {
            fl = setbit(fl, 4, false)
        } elif v >= 30 and v <= 37 {
            fg = v - 30
        } elif v >= 90 and v <= 97 {
            fg = v - 82
        } elif v == 39 {
            fg = 256
        } elif v >= 40 and v <= 47 {
            bg = v - 40
        } elif v >= 100 and v <= 107 {
            bg = v - 92
        } elif v == 49 {
            bg = 256
        }
        i += 1
    }
    t.cur = mkst(fl, fg, bg)
}

fn csi(t: Term, pp: str, cmd: str) {
    let is_priv = len(pp) > 0 and pp[0] == "?"
    let body = pp
    if is_priv { body = pp[1:] }
    if not valid_params(body) { return }
    let p = nums_of(body)
    if is_priv {
        if cmd == "h" or cmd == "l" {
            let on = cmd == "h"
            for v in p {
                if v == 7 {
                    t.autowrap = on
                    if not on { t.wrap = false }
                }
                if v == 25 { t.visible = on }
                if v == 1049 {
                    if on {
                        enter_alt(t)
                    } else {
                        leave_alt(t)
                    }
                }
            }
        }
        return
    }
    let n = def1(nth(p, 0))
    let w = t.w
    let h = t.h
    let total = h * w
    let base = t.cy * w
    let pos = base + t.cx
    if cmd == "A" {
        cur_up(t, n)
    } elif cmd == "B" {
        cur_down(t, n)
    } elif cmd == "C" {
        t.cx = min(t.cx + n, w - 1)
        t.wrap = false
    } elif cmd == "D" {
        t.cx = max(t.cx - n, 0)
        t.wrap = false
    } elif cmd == "E" {
        cur_down(t, n)
        t.cx = 0
    } elif cmd == "F" {
        cur_up(t, n)
        t.cx = 0
    } elif cmd == "G" {
        t.cx = min(n - 1, w - 1)
        t.wrap = false
    } elif cmd == "d" {
        t.cy = min(n - 1, h - 1)
        t.wrap = false
    } elif cmd == "H" or cmd == "f" {
        let c = def1(nth(p, 1))
        t.cy = min(n - 1, h - 1)
        t.cx = min(c - 1, w - 1)
        t.wrap = false
    } elif cmd == "@" {
        let crow = t.chars[t.cy]
        let srow = t.styles[t.cy]
        let nn = min(n, w - t.cx)
        let c = w - 1
        while c >= t.cx + nn {
            crow[c] = crow[c - nn]
            srow[c] = srow[c - nn]
            c -= 1
        }
        let st = blank_st(t)
        for q in range(t.cx, t.cx + nn) {
            crow[q] = " "
            srow[q] = st
        }
    } elif cmd == "P" {
        let crow = t.chars[t.cy]
        let srow = t.styles[t.cy]
        let nn = min(n, w - t.cx)
        let c = t.cx
        while c < w - nn {
            crow[c] = crow[c + nn]
            srow[c] = srow[c + nn]
            c += 1
        }
        let st = blank_st(t)
        for q in range(w - nn, w) {
            crow[q] = " "
            srow[q] = st
        }
    } elif cmd == "X" {
        let crow = t.chars[t.cy]
        let srow = t.styles[t.cy]
        let st = blank_st(t)
        let end = min(t.cx + n, w)
        for q in range(t.cx, end) {
            crow[q] = " "
            srow[q] = st
        }
    } elif cmd == "L" or cmd == "M" {
        if t.cy >= t.top and t.cy <= t.bottom {
            if cmd == "L" {
                scroll_down(t, t.cy, t.bottom, n)
            } else {
                scroll_up(t, t.cy, t.bottom, n, false)
            }
            t.cx = 0
            t.wrap = false
        }
    } elif cmd == "S" {
        scroll_up(t, t.top, t.bottom, n, t.top == 0)
    } elif cmd == "T" {
        scroll_down(t, t.top, t.bottom, n)
    } elif cmd == "J" {
        let mode = nth(p, 0)
        if mode == 0 {
            erase_flat(t, pos, total)
        } elif mode == 1 {
            erase_flat(t, 0, pos + 1)
        } elif mode == 2 {
            erase_flat(t, 0, total)
        }
    } elif cmd == "K" {
        let mode = nth(p, 0)
        if mode == 0 {
            erase_flat(t, pos, base + w)
        } elif mode == 1 {
            erase_flat(t, base, pos + 1)
        } elif mode == 2 {
            erase_flat(t, base, base + w)
        }
    } elif cmd == "r" {
        let top = def1(nth(p, 0)) - 1
        let bot = nth(p, 1)
        if bot == 0 or bot > h { bot = h }
        let bottom = bot - 1
        if top < bottom {
            t.top = top
            t.bottom = bottom
            t.cx = 0
            t.cy = 0
            t.wrap = false
        }
    } elif cmd == "g" {
        let mode = nth(p, 0)
        if mode == 0 {
            t.tabs[t.cx] = false
        } elif mode == 3 {
            for c in range(w) {
                t.tabs[c] = false
            }
        }
    } elif cmd == "m" {
        sgr(t, p)
    }
}

fn is_pbyte(s: str) -> bool {
    let o = ord(s)
    return o >= 32 and o <= 63
}

fn unesc(c: str) -> str {
    if c == "e" { return "\x1b" }
    if c == "n" { return "\n" }
    if c == "r" { return "\r" }
    if c == "b" { return "\x08" }
    if c == "t" { return "\t" }
    if c == "a" { return "\x07" }
    return c
}

fn main() {
    let lines = read_lines()
    let hd = lines[0].split()
    let w = int(hd[0])
    let h = int(hd[1])
    let raw = "".join(lines[1:])

    let toks: [str] = []
    let n = len(raw)
    let i = 0
    while i < n {
        let ro = ord(raw[i])
        if raw[i] == "\\" and i + 1 < n {
            toks.append(unesc(raw[i + 1]))
            i += 2
        } else {
            if ro >= 32 and ro <= 126 { toks.append(raw[i]) }
            i += 1
        }
    }

    let t = new_term(w, h)
    let m = len(toks)
    let k = 0
    while k < m {
        let tok = toks[k]
        let o = ord(tok)
        if o == 27 {
            if k + 1 >= m {
                k += 1
            } elif toks[k + 1] == "[" {
                let j = k + 2
                while j < m and is_pbyte(toks[j]) {
                    j += 1
                }
                if j >= m {
                    k = m
                } else {
                    let oc = ord(toks[j])
                    if oc >= 64 and oc <= 126 {
                        csi(t, "".join(toks[k + 2:j]), toks[j])
                        k = j + 1
                    } else {
                        k = j
                    }
                }
            } else {
                let oc2 = ord(toks[k + 1])
                if oc2 < 32 {
                    k += 1
                } else {
                    esc2(t, toks[k + 1])
                    k += 2
                }
            }
        } elif o < 32 {
            control(t, o)
            k += 1
        } else {
            put(t, tok)
            k += 1
        }
    }

    let vis = "hidden"
    if t.visible { vis = "visible" }
    let head = f"cursor {t.cx} {t.cy} {vis}"
    if t.wrap { head += " wrap" }
    if t.alt { head += " alt" }
    print(head)
    print(f"bells {t.bells}")
    print(f"history {len(t.history)}")
    for hl in t.history {
        print("|" + hl + "|")
    }
    print("screen")
    for r in range(h) {
        print("|" + "".join(t.chars[r]) + "|")
    }
    print("styles")
    let ds = defstyle()
    for r in range(h) {
        let srow = t.styles[r]
        let c = 0
        while c < w {
            let st = srow[c]
            let e = c
            while e + 1 < w and srow[e + 1] == st {
                e += 1
            }
            if st != ds {
                let desc = f"{r} {c}-{e}:"
                let fl = sfl(st)
                if fl % 2 == 1 { desc += " bold" }
                if (fl // 2) % 2 == 1 { desc += " underline" }
                if (fl // 4) % 2 == 1 { desc += " reverse" }
                let fg = sfg(st)
                if fg != 256 { desc += f" fg={fg}" }
                let bg = sbg(st)
                if bg != 256 { desc += f" bg={bg}" }
                print(desc)
            }
            c = e + 1
        }
    }
}
```