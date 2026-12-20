```zepto
# Text in a box: wrap text to width W and draw a box around it.

fn clen(s: str) -> int {
    # number of Unicode characters in s
    let n = 0
    for c in s {
        n += 1
    }
    return n
}

fn wrap(words: [str], w: int) -> [str] {
    let res: [str] = []
    let cur = ""
    let curlen = 0
    for word in words {
        let chars = list(word)
        let n = len(chars)
        if n <= w {
            if curlen == 0 {
                cur = word
                curlen = n
            } elif curlen + 1 + n <= w {
                cur = cur + " " + word
                curlen = curlen + 1 + n
            } else {
                res.append(cur)
                cur = word
                curlen = n
            }
        } else {
            if curlen > 0 {
                res.append(cur)
                cur = ""
                curlen = 0
            }
            let i = 0
            let rest = n
            while rest > w {
                res.append("".join(chars[i:i + w]))
                i += w
                rest -= w
            }
            cur = "".join(chars[i:])
            curlen = rest
        }
    }
    if curlen > 0 {
        res.append(cur)
    }
    return res
}

fn main() {
    let lines = read_lines()
    let parts = lines[0].split()
    let w = int(parts[0])
    let a = parts[1]

    # group lines into paragraphs of words
    let paras: [[str]] = []
    let cur: [str] = []
    for line in lines[1:] {
        let ws = [t for t in line.split(" ") if t != ""]
        if len(ws) == 0 {
            if len(cur) > 0 {
                paras.append(cur)
                cur = []
            }
        } else {
            for t in ws {
                cur.append(t)
            }
        }
    }
    if len(cur) > 0 {
        paras.append(cur)
    }

    # statistics
    let nw = 0
    let nc = 0
    let nb = 0
    for para in paras {
        nw += len(para)
        for word in para {
            nc += clen(word)
            nb += len(word)
        }
    }

    let out: [str] = []
    let border = "─" * (w + 2)
    out.append("┌" + border + "┐")
    let blank = "│ " + " " * w + " │"

    for i in range(len(paras)) {
        if i > 0 {
            out.append(blank)
        }
        for ln in wrap(paras[i], w) {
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

    out.append("└" + border + "┘")
    out.append(f"words={nw} chars={nc} bytes={nb}")

    for l in out {
        print(l)
    }
}
```