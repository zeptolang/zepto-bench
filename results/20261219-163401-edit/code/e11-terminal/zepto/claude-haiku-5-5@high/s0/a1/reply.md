# Terminal screen with tab stops and alternate screen

The changes are in `Term`. Tab stops are a `[bool]` list that `reset` fills with every eighth column. `TAB` moves to the first stop to the right of the cursor, or to the last column. `ESC H` and `g` edit the list. The alternate screen saves the cells, cursor, wrap flag and style, then restores them on `?1049l`. History is not recorded while it is active, and `ESC c` clears it without restoring. The output line gets ` alt` when it is active. I have not compiled or run this.

```zepto
fn mk(bo: bool, ul: bool, rv: bool, fg: int, bg: int) -> int {
    let f = 0
    if bo { f += 1 }
    if ul { f += 2 }
    if rv { f += 4 }
    return f + ((fg + 1) << 3) + ((bg + 1) << 12)
}

fn bold_of(s: int) -> bool {
    return (s & 1) != 0
}

fn ul_of(s: int) -> bool {
    return (s & 2) != 0
}

fn rv_of(s: int) -> bool {
    return (s & 4) != 0
}

fn fg_of(s: int) -> int {
    return ((s >> 3) & 511) - 1
}

fn bg_of(s: int) -> int {
    return ((s >> 12) & 511) - 1
}

fn argn(nums: [int], k: int) -> int {
    if k < len(nums) { return nums[k] }
    return 0
}

fn parse_nums(body: [int]) -> [int] {
    let out: [int] = []
    let cur = 0
    for ch in body {
        if ch == 59 {
            out.append(cur)
            cur = 0
        } else {
            cur = cur * 10 + (ch - 48)
        }
    }
    out.append(cur)
    return out
}

fn decode(bs: [int]) -> [int] {
    let out: [int] = []
    let i = 0
    let n = len(bs)
    while i < n {
        let c = bs[i]
        if c == 92 and i + 1 < n {
            let d = bs[i + 1]
            i += 2
            if d == 101 {
                out.append(27)
            } elif d == 110 {
                out.append(10)
            } elif d == 114 {
                out.append(13)
            } elif d == 98 {
                out.append(8)
            } elif d == 116 {
                out.append(9)
            } elif d == 97 {
                out.append(7)
            } else {
                out.append(d)
            }
        } else {
            out.append(c)
            i += 1
        }
    }
    return out
}

struct Term {
    w: int
    h: int
    chs: [[int]] = []
    sts: [[int]] = []
    cx: int = 0
    cy: int = 0
    wrapf: bool = false
    cur: int = 0
    top: int = 0
    bot: int = 0
    scx: int = 0
    scy: int = 0
    swrap: bool = false
    sst: int = 0
    autowrap: bool = true
    visible: bool = true
    hist: [str] = []
    bells: int = 0
    tabs: [bool] = []
    alt: bool = false
    acx: int = 0
    acy: int = 0
    awrap: bool = false
    acur: int = 0
    achs: [[int]] = []
    asts: [[int]] = []

    fn reset(self) {
        self.chs = []
        self.sts = []
        for r in range(0, self.h) {
            self.chs.append([32] * self.w)
            self.sts.append([0] * self.w)
        }
        self.tabs = []
        for c in range(0, self.w) {
            self.tabs.append(c % 8 == 0)
        }
        self.cx = 0
        self.cy = 0
        self.wrapf = false
        self.cur = 0
        self.top = 0
        self.bot = self.h - 1
        self.scx = 0
        self.scy = 0
        self.swrap = false
        self.sst = 0
        self.autowrap = true
        self.visible = true
        self.alt = false
        self.achs = []
        self.asts = []
    }

    fn enter_alt(self) {
        if self.alt { return }
        self.alt = true
        self.acx = self.cx
        self.acy = self.cy
        self.awrap = self.wrapf
        self.acur = self.cur
        self.achs = self.chs
        self.asts = self.sts
        self.chs = []
        self.sts = []
        let bl = self.blank()
        for r in range(0, self.h) {
            self.chs.append([32] * self.w)
            self.sts.append([bl] * self.w)
        }
    }

    fn leave_alt(self) {
        if not self.alt { return }
        self.alt = false
        self.chs = self.achs
        self.sts = self.asts
        self.cx = self.acx
        self.cy = self.acy
        self.wrapf = self.awrap
        self.cur = self.acur
        self.achs = []
        self.asts = []
    }

    fn blank(self) -> int {
        return mk(false, false, false, -1, bg_of(self.cur))
    }

    fn row_str(self, r: int) -> str {
        let parts: [str] = []
        let row = self.chs[r]
        for c in range(0, self.w) {
            parts.append(chr(row[c]))
        }
        return "".join(parts)
    }

    fn blank_cells(self, r: int, c0: int, c1: int) {
        let row = self.chs[r]
        let srow = self.sts[r]
        let bl = self.blank()
        for c in range(c0, c1) {
            row[c] = 32
            srow[c] = bl
        }
    }

    fn scroll_up(self, t: int, b: int, k0: int, save: bool) {
        let k = min(k0, b - t + 1)
        if k <= 0 { return }
        let tc: [[int]] = []
        let ts: [[int]] = []
        for r in range(t, t + k) {
            if save and not self.alt { self.hist.append(self.row_str(r)) }
            tc.append(self.chs[r])
            ts.append(self.sts[r])
        }
        for r in range(t, b - k + 1) {
            self.chs[r] = self.chs[r + k]
            self.sts[r] = self.sts[r + k]
        }
        let bl = self.blank()
        for j in range(0, k) {
            let dst = b - k + 1 + j
            let rc = tc[j]
            let rs = ts[j]
            for c in range(0, self.w) {
                rc[c] = 32
                rs[c] = bl
            }
            self.chs[dst] = rc
            self.sts[dst] = rs
        }
    }

    fn scroll_down(self, t: int, b: int, k0: int) {
        let k = min(k0, b - t + 1)
        if k <= 0 { return }
        let tc: [[int]] = []
        let ts: [[int]] = []
        for r in range(b - k + 1, b + 1) {
            tc.append(self.chs[r])
            ts.append(self.sts[r])
        }
        let q = b
        while q >= t + k {
            self.chs[q] = self.chs[q - k]
            self.sts[q] = self.sts[q - k]
            q -= 1
        }
        let bl = self.blank()
        for j in range(0, k) {
            let rc = tc[j]
            let rs = ts[j]
            for c in range(0, self.w) {
                rc[c] = 32
                rs[c] = bl
            }
            self.chs[t + j] = rc
            self.sts[t + j] = rs
        }
    }

    fn line_down(self) {
        if self.cy == self.bot {
            self.scroll_up(self.top, self.bot, 1, self.top == 0)
        } elif self.cy != self.h - 1 {
            self.cy += 1
        }
    }

    fn line_up(self) {
        if self.cy == self.top {
            self.scroll_down(self.top, self.bot, 1)
        } elif self.cy != 0 {
            self.cy -= 1
        }
    }

    fn up(self, n: int) {
        let lim = 0
        if self.cy >= self.top { lim = self.top }
        self.cy = max(self.cy - n, lim)
        self.wrapf = false
    }

    fn down(self, n: int) {
        let lim = self.h - 1
        if self.cy <= self.bot { lim = self.bot }
        self.cy = min(self.cy + n, lim)
        self.wrapf = false
    }

    fn put(self, c: int) {
        if self.wrapf {
            self.cx = 0
            self.line_down()
            self.wrapf = false
        }
        let row = self.chs[self.cy]
        let srow = self.sts[self.cy]
        row[self.cx] = c
        srow[self.cx] = self.cur
        if self.cx != self.w - 1 {
            self.cx += 1
        } elif self.autowrap {
            self.wrapf = true
        }
    }

    fn sgr(self, nums: [int]) {
        let bo = bold_of(self.cur)
        let ul = ul_of(self.cur)
        let rv = rv_of(self.cur)
        let fg = fg_of(self.cur)
        let bg = bg_of(self.cur)
        let i = 0
        while i < len(nums) {
            let p = nums[i]
            let step = 1
            if p == 0 {
                bo = false
                ul = false
                rv = false
                fg = -1
                bg = -1
            } elif p == 1 {
                bo = true
            } elif p == 4 {
                ul = true
            } elif p == 7 {
                rv = true
            } elif p == 22 {
                bo = false
            } elif p == 24 {
                ul = false
            } elif p == 27 {
                rv = false
            } elif p >= 30 and p <= 37 {
                fg = p - 30
            } elif p >= 90 and p <= 97 {
                fg = p - 82
            } elif p == 39 {
                fg = -1
            } elif p >= 40 and p <= 47 {
                bg = p - 40
            } elif p >= 100 and p <= 107 {
                bg = p - 92
            } elif p == 49 {
                bg = -1
            } elif p == 38 or p == 48 {
                if i + 2 < len(nums) and nums[i + 1] == 5 {
                    let c = nums[i + 2]
                    if c <= 255 {
                        if p == 38 {
                            fg = c
                        } else {
                            bg = c
                        }
                    }
                    step = 3
                } else {
                    break
                }
            }
            i += step
        }
        self.cur = mk(bo, ul, rv, fg, bg)
    }

    fn csi(self, p: [int], cmd: int) {
        let priv = false
        let body = p
        if len(p) > 0 and p[0] == 63 {
            priv = true
            body = p[1:]
        }
        for ch in body {
            if not ((ch >= 48 and ch <= 57) or ch == 59) { return }
        }
        let nums = parse_nums(body)
        if priv {
            if cmd == 104 or cmd == 108 {
                for v in nums {
                    if v == 7 {
                        self.autowrap = cmd == 104
                        if cmd == 108 { self.wrapf = false }
                    } elif v == 25 {
                        self.visible = cmd == 104
                    } elif v == 1049 {
                        if cmd == 104 { self.enter_alt() } else { self.leave_alt() }
                    }
                }
            }
            return
        }
        let n = max(1, argn(nums, 0))
        let m = max(1, argn(nums, 1))
        if cmd == 65 {
            self.up(n)
        } elif cmd == 66 {
            self.down(n)
        } elif cmd == 67 {
            self.cx = min(self.cx + n, self.w - 1)
            self.wrapf = false
        } elif cmd == 68 {
            self.cx = max(self.cx - n, 0)
            self.wrapf = false
        } elif cmd == 69 {
            self.down(n)
            self.cx = 0
        } elif cmd == 70 {
            self.up(n)
            self.cx = 0
        } elif cmd == 71 {
            self.cx = min(n - 1, self.w - 1)
            self.wrapf = false
        } elif cmd == 100 {
            self.cy = min(n - 1, self.h - 1)
            self.wrapf = false
        } elif cmd == 72 or cmd == 102 {
            self.cy = min(n - 1, self.h - 1)
            self.cx = min(m - 1, self.w - 1)
            self.wrapf = false
        } elif cmd == 64 {
            let row = self.chs[self.cy]
            let srow = self.sts[self.cy]
            let c = self.w - 1
            while c >= self.cx + n {
                row[c] = row[c - n]
                srow[c] = srow[c - n]
                c -= 1
            }
            self.blank_cells(self.cy, self.cx, min(self.cx + n, self.w))
        } elif cmd == 80 {
            let row = self.chs[self.cy]
            let srow = self.sts[self.cy]
            for c in range(self.cx, self.w) {
                if c + n <= self.w - 1 {
                    row[c] = row[c + n]
                    srow[c] = srow[c + n]
                } else {
                    row[c] = 32
                    srow[c] = self.blank()
                }
            }
        } elif cmd == 88 {
            self.blank_cells(self.cy, self.cx, min(self.cx + n, self.w))
        } elif cmd == 76 {
            if self.cy >= self.top and self.cy <= self.bot {
                self.scroll_down(self.cy, self.bot, n)
                self.cx = 0
                self.wrapf = false
            }
        } elif cmd == 77 {
            if self.cy >= self.top and self.cy <= self.bot {
                self.scroll_up(self.cy, self.bot, n, false)
                self.cx = 0
                self.wrapf = false
            }
        } elif cmd == 83 {
            self.scroll_up(self.top, self.bot, n, self.top == 0)
        } elif cmd == 84 {
            self.scroll_down(self.top, self.bot, n)
        } elif cmd == 74 {
            let mode = argn(nums, 0)
            if mode == 0 {
                self.blank_cells(self.cy, self.cx, self.w)
                for r in range(self.cy + 1, self.h) {
                    self.blank_cells(r, 0, self.w)
                }
            } elif mode == 1 {
                for r in range(0, self.cy) {
                    self.blank_cells(r, 0, self.w)
                }
                self.blank_cells(self.cy, 0, self.cx + 1)
            } elif mode == 2 {
                for r in range(0, self.h) {
                    self.blank_cells(r, 0, self.w)
                }
            }
        } elif cmd == 75 {
            let mode = argn(nums, 0)
            if mode == 0 {
                self.blank_cells(self.cy, self.cx, self.w)
            } elif mode == 1 {
                self.blank_cells(self.cy, 0, self.cx + 1)
            } elif mode == 2 {
                self.blank_cells(self.cy, 0, self.w)
            }
        } elif cmd == 114 {
            let t = argn(nums, 0)
            if t == 0 { t = 1 }
            let b = argn(nums, 1)
            if b == 0 or b > self.h { b = self.h }
            if t - 1 < b - 1 {
                self.top = t - 1
                self.bot = b - 1
                self.cx = 0
                self.cy = 0
                self.wrapf = false
            }
        } elif cmd == 103 {
            let mode = argn(nums, 0)
            if mode == 0 {
                self.tabs[self.cx] = false
            } elif mode == 3 {
                for c in range(0, self.w) {
                    self.tabs[c] = false
                }
            }
        } elif cmd == 109 {
            self.sgr(nums)
        }
    }

    fn esc(self, cs: [int], i: int) -> int {
        let n = len(cs)
        if i + 1 >= n { return n }
        let d = cs[i + 1]
        if d == 91 {
            let j = i + 2
            while j < n and cs[j] >= 32 and cs[j] <= 63 {
                j += 1
            }
            if j >= n { return n }
            if cs[j] >= 64 and cs[j] <= 126 {
                self.csi(cs[i + 2:j], cs[j])
                return j + 1
            }
            return j
        }
        if d < 32 { return i + 1 }
        if d == 55 {
            self.scx = self.cx
            self.scy = self.cy
            self.swrap = self.wrapf
            self.sst = self.cur
        } elif d == 56 {
            self.cx = self.scx
            self.cy = self.scy
            self.wrapf = self.swrap
            self.cur = self.sst
        } elif d == 68 {
            self.line_down()
            self.wrapf = false
        } elif d == 77 {
            self.line_up()
            self.wrapf = false
        } elif d == 69 {
            self.cx = 0
            self.line_down()
            self.wrapf = false
        } elif d == 72 {
            self.tabs[self.cx] = true
        } elif d == 99 {
            self.reset()
        }
        return i + 2
    }

    fn feed(self, cs: [int]) {
        let i = 0
        let n = len(cs)
        while i < n {
            let c = cs[i]
            if c == 27 {
                i = self.esc(cs, i)
            } else {
                if c == 10 {
                    self.line_down()
                    self.wrapf = false
                } elif c == 13 {
                    self.cx = 0
                    self.wrapf = false
                } elif c == 8 {
                    if self.cx > 0 { self.cx -= 1 }
                    self.wrapf = false
                } elif c == 9 {
                    let nc = self.w - 1
                    for k in range(self.cx + 1, self.w) {
                        if self.tabs[k] {
                            nc = k
                            break
                        }
                    }
                    self.cx = nc
                    self.wrapf = false
                } elif c == 7 {
                    self.bells += 1
                } else {
                    self.put(c)
                }
                i += 1
            }
        }
    }
}

fn main() {
    let lines = read_lines()
    let first = lines[0].split()
    let w = int(first[0])
    let h = int(first[1])
    let body = "".join(lines[1:])
    let cs = decode(body.bytes())
    let t = Term(w=w, h=h)
    t.reset()
    t.feed(cs)

    let vis = "hidden"
    if t.visible { vis = "visible" }
    let line = "cursor " + str(t.cx) + " " + str(t.cy) + " " + vis
    if t.wrapf { line += " wrap" }
    if t.alt { line += " alt" }
    print(line)
    print("bells " + str(t.bells))
    print("history " + str(len(t.hist)))
    for hl in t.hist {
        print("|" + hl + "|")
    }
    print("screen")
    for y in range(0, t.h) {
        print("|" + t.row_str(y) + "|")
    }
    print("styles")
    for y in range(0, t.h) {
        let srow = t.sts[y]
        let x = 0
        while x < t.w {
            let s = srow[x]
            let x2 = x
            while x2 + 1 < t.w and srow[x2 + 1] == s {
                x2 += 1
            }
            if s != 0 {
                let parts = str(y) + " " + str(x) + "-" + str(x2) + ":"
                if bold_of(s) { parts += " bold" }
                if ul_of(s) { parts += " underline" }
                if rv_of(s) { parts += " reverse" }
                if fg_of(s) >= 0 { parts += " fg=" + str(fg_of(s)) }
                if bg_of(s) >= 0 { parts += " bg=" + str(bg_of(s)) }
                print(parts)
            }
            x = x2 + 1
        }
    }
}
```