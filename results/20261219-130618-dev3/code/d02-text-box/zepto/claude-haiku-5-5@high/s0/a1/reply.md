The program reads the width and alignment from the first line, groups the remaining lines into paragraphs, wraps each paragraph by code-point length, pads and draws the box, and prints the word, character and byte counts. I have not compiled or run it.

```zepto
fn words_of(line: str) -> [str] {
    let out: [str] = []
    for p in line.split(" ") {
        if p != "" {
            out.append(p)
        }
    }
    return out
}

fn fmt_line(s: str, w: int, a: str) -> str {
    let pad = w - len(list(s))
    let left = pad // 2
    if a == "L" {
        left = 0
    } elif a == "R" {
        left = pad
    }
    let right = pad - left
    return "\u{2502} " + " " * left + s + " " * right + " \u{2502}"
}

fn wrap_para(words: [str], w: int) -> [str] {
    let out: [str] = []
    let cur = ""
    let curlen = 0
    for word in words {
        let cs = list(word)
        let n = len(cs)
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
            let i = 0
            while n - i > w {
                out.append("".join(cs[i:i + w]))
                i += w
            }
            cur = "".join(cs[i:])
            curlen = n - i
        }
    }
    if curlen > 0 {
        out.append(cur)
    }
    return out
}

fn main() {
    let lines = read_all().split("\n")
    let hdr = words_of(lines[0])
    let w = int(hdr[0])
    let a = hdr[1]

    let paras: [[str]] = []
    let cur: [str] = []
    for i in range(1, len(lines)) {
        let ws = words_of(lines[i])
        if len(ws) == 0 {
            if len(cur) > 0 {
                paras.append(cur)
                cur = []
            }
        } else {
            cur.extend(ws)
        }
    }
    if len(cur) > 0 {
        paras.append(cur)
    }

    let out: [str] = []
    let border = "\u{2500}" * (w + 2)
    out.append("\u{250C}" + border + "\u{2510}")
    let nwords = 0
    let nchars = 0
    let nbytes = 0
    let first = true
    for para in paras {
        if not first {
            out.append(fmt_line("", w, a))
        }
        first = false
        for word in para {
            nwords += 1
            nchars += len(list(word))
            nbytes += len(word)
        }
        for wl in wrap_para(para, w) {
            out.append(fmt_line(wl, w, a))
        }
    }
    out.append("\u{2514}" + border + "\u{2518}")
    for line in out {
        print(line)
    }
    print(f"words={nwords} chars={nchars} bytes={nbytes}")
}
```