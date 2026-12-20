```zepto
# Text in a box: wrap text to width W and draw a box around it.

fn is_blank(s: str) -> bool {
    return s.replace(" ", "") == ""
}

fn wrap(ws: [str], width: int) -> [[str]] {
    let outl: [[str]] = []
    let cur: [str] = []
    for w in ws {
        let wc = list(w)
        let n = len(wc)
        if n <= width {
            if len(cur) == 0 {
                cur = wc
            } elif len(cur) + 1 + n <= width {
                cur.append(" ")
                cur.extend(wc)
            } else {
                outl.append(cur)
                cur = wc
            }
        } else {
            if len(cur) > 0 {
                outl.append(cur)
                cur = []
            }
            let rest = wc
            while len(rest) > width {
                outl.append(rest[0:width])
                rest = rest[width:]
            }
            cur = rest
        }
    }
    if len(cur) > 0 {
        outl.append(cur)
    }
    return outl
}

fn row(cs: [str], width: int, al: str) -> str {
    let s = "".join(cs)
    let pad = width - len(cs)
    let left = 0
    if al == "R" {
        left = pad
    } elif al == "C" {
        left = pad // 2
    }
    let right = pad - left
    return "│ " + " " * left + s + " " * right + " │"
}

fn main() {
    let lines = read_lines()
    let hp = lines[0].split()
    let width = int(hp[0])
    let al = hp[1]

    let paras: [[str]] = []
    let cur: [str] = []
    for line in lines[1:] {
        if is_blank(line) {
            if len(cur) > 0 {
                paras.append(cur)
                cur = []
            }
        } else {
            for w in line.split(" ") {
                if w != "" {
                    cur.append(w)
                }
            }
        }
    }
    if len(cur) > 0 {
        paras.append(cur)
    }

    let nw = 0
    let nc = 0
    let nb = 0
    for para in paras {
        for w in para {
            nw += 1
            nb += len(w)
            nc += len(list(w))
        }
    }

    print("┌" + "─" * (width + 2) + "┐")
    let first = true
    for para in paras {
        if not first {
            print("│ " + " " * width + " │")
        }
        first = false
        for ln in wrap(para, width) {
            print(row(ln, width, al))
        }
    }
    print("└" + "─" * (width + 2) + "┘")
    print(f"words={nw} chars={nc} bytes={nb}")
}
```