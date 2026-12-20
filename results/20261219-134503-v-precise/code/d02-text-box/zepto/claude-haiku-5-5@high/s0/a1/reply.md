```zepto
# Text in a box: wrap text to width W, align it, and draw a box around it.

fn clen(s: str) -> int {
    return len(list(s))
}

fn wrap_para(words: [str], w: int, out: [str]) {
    let cur = ""
    let curlen = 0
    for word in words {
        let wc = list(word)
        let n = len(wc)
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
            let pos = 0
            while n - pos > w {
                out.append("".join(wc[pos:pos + w]))
                pos += w
            }
            cur = "".join(wc[pos:])
            curlen = n - pos
        }
    }
    if curlen > 0 {
        out.append(cur)
    }
}

fn main() {
    let data = read_all()
    let p = data.find("\n")
    let header = data
    let text = ""
    if p >= 0 {
        header = data[:p]
        text = data[p + 1:]
    }
    let hp = header.split()
    let w = int(hp[0])
    let a = hp[1]

    let paras: [[str]] = []
    let cur: [str] = []
    for line in text.split("\n") {
        let ws: [str] = []
        for x in line.split(" ") {
            if x != "" {
                ws.append(x)
            }
        }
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

    let nwords = 0
    let nchars = 0
    let nbytes = 0
    for para in paras {
        for word in para {
            nwords += 1
            nchars += clen(word)
            nbytes += len(word)
        }
    }

    let out: [str] = []
    out.append("┌" + "─" * (w + 2) + "┐")
    for i, para in enumerate(paras) {
        if i > 0 {
            out.append("│ " + " " * w + " │")
        }
        let wl: [str] = []
        wrap_para(para, w, wl)
        for ln in wl {
            let pad = w - clen(ln)
            let left = 0
            if a == "R" {
                left = pad
            } elif a == "C" {
                left = pad // 2
            }
            let right = pad - left
            out.append("│ " + " " * left + ln + " " * right + " │")
        }
    }
    out.append("└" + "─" * (w + 2) + "┘")
    out.append(f"words={nwords} chars={nchars} bytes={nbytes}")
    print("\n".join(out))
}
```