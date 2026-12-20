This wraps each paragraph by code-point length, pads each line per the alignment, and prints the box and the stats line. I have not compiled it, so it is untested against the Zepto toolchain.

```zepto
fn words_of(line: str) -> [str] {
    let res: [str] = []
    for w in line.split(" ") {
        if w != "" {
            res.append(w)
        }
    }
    return res
}

fn clen(s: str) -> int {
    return len(list(s))
}

fn pad_line(s: str, w: int, align: str) -> str {
    let total = w - clen(s)
    if align == "R" {
        return " " * total + s
    }
    if align == "C" {
        let left = total // 2
        let right = total - left
        return " " * left + s + " " * right
    }
    return s + " " * total
}

fn wrap(ws: [str], w: int) -> [str] {
    let out: [str] = []
    let cur = ""
    let curlen = 0
    for word in ws {
        let chs = list(word)
        let n = len(chs)
        if n <= w {
            if curlen == 0 {
                cur = word
                curlen = n
            } elif curlen + 1 + n <= w {
                cur = cur + " " + word
                curlen = curlen + 1 + n
            } else {
                out.append(cur)
                cur = word
                curlen = n
            }
        } else {
            if curlen > 0 {
                out.append(cur)
                cur = ""
                curlen = 0
            }
            let start = 0
            while n - start > w {
                out.append("".join(chs[start:start + w]))
                start += w
            }
            cur = "".join(chs[start:n])
            curlen = n - start
        }
    }
    if curlen > 0 {
        out.append(cur)
    }
    return out
}

fn main() {
    let lines = read_lines()
    let head = words_of(lines[0])
    let w = int(head[0])
    let align = head[1]

    let paras: [[str]] = []
    let cur: [str] = []
    for line in lines[1:] {
        let ws = words_of(line)
        if len(ws) == 0 {
            if len(cur) > 0 {
                paras.append(cur)
                cur = []
            }
        } else {
            for x in ws {
                cur.append(x)
            }
        }
    }
    if len(cur) > 0 {
        paras.append(cur)
    }

    let nw = 0
    let nc = 0
    let nb = 0
    for p in paras {
        for word in p {
            nw += 1
            nc += clen(word)
            nb += len(word)
        }
    }

    print("┌" + "─" * (w + 2) + "┐")
    let blank_row = "│ " + " " * w + " │"
    let first = true
    for p in paras {
        if not first {
            print(blank_row)
        }
        first = false
        for ln in wrap(p, w) {
            print("│ " + pad_line(ln, w, align) + " │")
        }
    }
    print("└" + "─" * (w + 2) + "┘")
    print("words=" + str(nw) + " chars=" + str(nc) + " bytes=" + str(nb))
}
```