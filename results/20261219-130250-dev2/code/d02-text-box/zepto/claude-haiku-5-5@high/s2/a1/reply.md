```zepto
# Text in a box: wrap text to width W and draw a box around it.

fn words_of(line: str) -> [str] {
    let res: [str] = []
    for p in line.split(" ") {
        if p != "" {
            res.append(p)
        }
    }
    return res
}

fn pad_line(s: str, w: int, a: str) -> str {
    let pad = w - len(list(s))
    let left = 0
    if a == "L" {
        left = 0
    } elif a == "R" {
        left = pad
    } else {
        left = pad // 2
    }
    let right = pad - left
    return "│ " + " " * left + s + " " * right + " │"
}

fn wrap(words: [str], w: int) -> [str] {
    let lines: [str] = []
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
                lines.append(cur)
                cur = word
                curlen = n
            }
        } else {
            if curlen > 0 {
                lines.append(cur)
                cur = ""
                curlen = 0
            }
            let start = 0
            while n - start > w {
                lines.append("".join(cs[start:start + w]))
                start = start + w
            }
            cur = "".join(cs[start:n])
            curlen = n - start
        }
    }
    if curlen > 0 {
        lines.append(cur)
    }
    return lines
}

fn main() {
    let data = read_all()
    let lines = data.split("\n")
    let head = words_of(lines[0])
    let w = int(head[0])
    let a = head[1]
    let out: [str] = []
    let border = "─" * (w + 2)
    out.append("┌" + border + "┐")
    let cur_words: [str] = []
    let emitted = false
    let nwords = 0
    let nchars = 0
    let nbytes = 0
    let n = len(lines)
    for i in range(1, n + 1) {
        let ws: [str] = []
        if i < n {
            ws = words_of(lines[i])
        }
        if len(ws) == 0 {
            if len(cur_words) > 0 {
                if emitted {
                    out.append(pad_line(" " * w, w, a))
                }
                for ln in wrap(cur_words, w) {
                    out.append(pad_line(ln, w, a))
                }
                emitted = true
                cur_words = []
            }
        } else {
            for x in ws {
                cur_words.append(x)
                nwords += 1
                nchars += len(list(x))
                nbytes += len(x)
            }
        }
    }
    out.append("└" + border + "┘")
    out.append(f"words={nwords} chars={nchars} bytes={nbytes}")
    print("\n".join(out))
}
```