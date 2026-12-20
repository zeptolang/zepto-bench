```zepto
struct Hunk { os: int, oc: int, ns: int, nc: int, kinds: [str], texts: [str] }
struct Section { oldn: str, newn: str, hunks: [Hunk] }

fn is_digit(c: str) -> bool {
    return c >= "0" and c <= "9"
}

# Reads 1..7 digits without leading zeros at p. Returns (value, newpos), value -1 if invalid.
fn read_num(txt: str, p: int) -> (int, int) {
    let k = 0
    while p + k < len(txt) and is_digit(txt[p + k]) {
        k += 1
    }
    if k == 0 or k > 7 {
        return (-1, p)
    }
    if k > 1 and txt[p] == "0" {
        return (-1, p)
    }
    let v = 0
    for i in range(k) {
        v = v * 10 + ord(txt[p + i]) - 48
    }
    return (v, p + k)
}

# Reads "N" or "N,M" at p. Returns (N, M, newpos); N is -1 if invalid.
fn read_range(txt: str, p: int) -> (int, int, int) {
    let v, q = read_num(txt, p)
    if v < 0 {
        return (-1, 1, p)
    }
    let cnt = 1
    if q < len(txt) and txt[q] == "," {
        let w, r = read_num(txt, q + 1)
        if w < 0 {
            return (-1, 1, p)
        }
        cnt = w
        q = r
    }
    return (v, cnt, q)
}

fn lit_at(txt: str, p: int, lit: str) -> bool {
    return p + len(lit) <= len(txt) and txt[p:p + len(lit)] == lit
}

fn parse_header(line: str) -> [int] {
    if not line.startswith("@@ -") {
        return []
    }
    let sa, ca, p1 = read_range(line, 4)
    if sa < 0 or not lit_at(line, p1, " +") {
        return []
    }
    let ta, da, p2 = read_range(line, p1 + 2)
    if ta < 0 or not lit_at(line, p2, " @@") {
        return []
    }
    let p3 = p2 + 3
    if p3 < len(line) and line[p3] != " " {
        return []
    }
    if (sa == 0 and ca != 0) or (ta == 0 and da != 0) or (ca == 0 and da == 0) {
        return []
    }
    return [sa, ca, ta, da]
}

fn valid_name(s: str) -> bool {
    if len(s) == 0 {
        return false
    }
    for c in s {
        if c == " " {
            return false
        }
    }
    return true
}

fn strip_prefix(name: str, pre: str) -> str {
    if name.startswith(pre) {
        return name[len(pre):]
    }
    return name
}

# Returns 0 if the patch is well-formed, otherwise the malformed line number.
fn parse_patch(pl: [str], out: [Section]) -> int {
    let np = len(pl)
    let i = 0
    while i < np {
        while i < np and (pl[i].startswith("diff ") or pl[i].startswith("index ")) {
            i += 1
        }
        if i >= np {
            return np + 1
        }
        if not pl[i].startswith("--- ") {
            return i + 1
        }
        let oraw = pl[i][4:]
        if not valid_name(oraw) {
            return i + 1
        }
        i += 1
        if i >= np {
            return np + 1
        }
        if not pl[i].startswith("+++ ") {
            return i + 1
        }
        let nraw = pl[i][4:]
        if not valid_name(nraw) {
            return i + 1
        }
        if oraw == "/dev/null" and nraw == "/dev/null" {
            return i + 1
        }
        let oldn = strip_prefix(oraw, "a/")
        let newn = strip_prefix(nraw, "b/")
        i += 1
        let hunks: [Hunk] = []
        while i < np and pl[i].startswith("@@") {
            let h = parse_header(pl[i])
            if len(h) == 0 {
                return i + 1
            }
            let kinds: [str] = []
            let texts: [str] = []
            let o = 0
            let w = 0
            while o < h[1] or w < h[3] {
                if i >= np {
                    return np + 1
                }
                let ln = pl[i]
                if len(ln) == 0 {
                    return i + 1
                }
                let k = ln[0]
                if k == " " {
                    if o + 1 > h[1] or w + 1 > h[3] {
                        return i + 1
                    }
                    o += 1
                    w += 1
                } elif k == "-" {
                    if o + 1 > h[1] {
                        return i + 1
                    }
                    o += 1
                } elif k == "+" {
                    if w + 1 > h[3] {
                        return i + 1
                    }
                    w += 1
                } else {
                    return i + 1
                }
                kinds.append(k)
                texts.append(ln[1:])
                i += 1
            }
            hunks.append(Hunk(h[0], h[1], h[2], h[3], kinds, texts))
        }
        if len(hunks) == 0 {
            if i >= np {
                return np + 1
            }
            return i + 1
        }
        out.append(Section(oldn, newn, hunks))
    }
    return 0
}

fn swap_section(sec: Section) -> Section {
    let hs: [Hunk] = []
    for h in sec.hunks {
        let ks: [str] = []
        for k in h.kinds {
            if k == "+" {
                ks.append("-")
            } elif k == "-" {
                ks.append("+")
            } else {
                ks.append(k)
            }
        }
        hs.append(Hunk(h.ns, h.nc, h.os, h.oc, ks, h.texts))
    }
    return Section(sec.newn, sec.oldn, hs)
}

# Returns (leading context removed, old lines, new lines) for fuzz level f.
fn trim_hunk(h: Hunk, f: int) -> (int, [str], [str]) {
    let total = len(h.kinds)
    let lead = 0
    while lead < total and h.kinds[lead] == " " {
        lead += 1
    }
    let trail = 0
    while trail < total and h.kinds[total - 1 - trail] == " " {
        trail += 1
    }
    let a = min(f, lead)
    let b = min(f, trail)
    let oldl: [str] = []
    let newl: [str] = []
    for j in range(a, total - b) {
        let k = h.kinds[j]
        if k != "+" {
            oldl.append(h.texts[j])
        }
        if k != "-" {
            newl.append(h.texts[j])
        }
    }
    return (a, oldl, newl)
}

# Finds the match position q closest to e (ties: smaller q). Returns -1 if none.
fn find_q(orig: [str], low: int, oldl: [str], m: int, e: int) -> int {
    let n = len(orig)
    let best = -1
    let bestd = 0
    for q in range(low, n - m + 2) {
        let ok = true
        for j in range(m) {
            if orig[q - 1 + j] != oldl[j] {
                ok = false
                break
            }
        }
        if ok {
            let d = abs(q - e)
            if best < 0 or d < bestd {
                best = q
                bestd = d
            }
        }
    }
    return best
}

fn run_section(sec: Section, files: {str: [str]}) {
    let oldn = sec.oldn
    let newn = sec.newn
    let creating = oldn == "/dev/null"
    let deleting = newn == "/dev/null"
    if creating {
        if newn in files {
            print("error: file exists")
            return
        }
        print(f"create {newn}")
    } elif deleting {
        if oldn not in files {
            print("error: no such file")
            return
        }
        print(f"delete {oldn}")
    } elif oldn != newn {
        if oldn not in files {
            print("error: no such file")
            return
        }
        if newn in files {
            print("error: file exists")
            return
        }
        print(f"rename {oldn} {newn}")
    } else {
        if oldn not in files {
            print("error: no such file")
            return
        }
        print(f"modify {oldn}")
    }
    let orig: [str] = []
    if not creating {
        orig = files[oldn]
    }
    let n = len(orig)
    let out: [str] = []
    let low = 1
    let shift = 0
    let anyfail = false
    let kk = 0
    for h in sec.hunks {
        kk += 1
        let nominal = h.os + 1
        if h.oc > 0 {
            nominal = h.os
        }
        let done = false
        let fz = 0
        while fz <= 2 and not done {
            let a, oldl, newl = trim_hunk(h, fz)
            let e = nominal + shift + a
            let q = find_q(orig, low, oldl, len(oldl), e)
            if q >= 0 {
                done = true
                for j in range(low, q) {
                    out.append(orig[j - 1])
                }
                for t in newl {
                    out.append(t)
                }
                low = q + len(oldl)
                shift = q - a - nominal
                let msg = f"hunk {kk} ok"
                if shift != 0 {
                    msg += f" offset {shift}"
                }
                if fz > 0 {
                    msg += f" fuzz {fz}"
                }
                print(msg)
            } else {
                fz += 1
            }
        }
        if not done {
            anyfail = true
            print(f"hunk {kk} failed")
        }
    }
    for j in range(low, n + 1) {
        out.append(orig[j - 1])
    }
    if creating {
        if len(out) > 0 {
            files[newn] = out
        } else {
            print("not created")
        }
    } elif deleting {
        if not anyfail and len(out) == 0 {
            files.pop(oldn)
        } else {
            print("not deleted")
            files[oldn] = out
        }
    } elif oldn != newn {
        files.pop(oldn)
        files[newn] = out
    } else {
        files[oldn] = out
    }
}

fn main() {
    let lines = read_lines()
    let n = len(lines)
    let files: {str: [str]} = {}
    let idx = 0
    while idx < n and lines[idx].startswith("file ") {
        let parts = lines[idx].split(" ")
        let cnt = int(parts[2])
        files[parts[1]] = lines[idx + 1:idx + 1 + cnt]
        idx += 1 + cnt
    }
    let rev = false
    if idx < n and lines[idx] == "patch reverse" {
        rev = true
    }
    idx += 1
    let pl: [str] = []
    if idx < n {
        pl = lines[idx:]
    }
    let secs: [Section] = []
    let bad = parse_patch(pl, secs)
    if bad > 0 {
        print(f"malformed patch at line {bad}")
        return
    }
    let todo: [Section] = []
    if rev {
        for sec in reversed(secs) {
            todo.append(swap_section(sec))
        }
    } else {
        todo = secs
    }
    for sec in todo {
        run_section(sec, files)
    }
    for name in sorted(files.keys()) {
        let content = files[name]
        print(f"file {name} {len(content)}")
        for t in content {
            print(t)
        }
    }
}
```