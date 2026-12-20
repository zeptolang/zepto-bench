```zepto
# Text in a box: wrap text to a width (in code points) and draw a box around it.

fn clen(s: str) -> int {
    return len(list(s))
}

fn wrap_para(words: [str], width: int) -> [str] {
    let out: [str] = []
    let cur = ""
    let curlen = 0
    for word in words {
        let chars = list(word)
        let n = len(chars)
        if n <= width {
            if curlen == 0 {
                cur = word
                curlen = n
            } else if curlen + 1 + n <= width {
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
            while n - start > width {
                let piece = ""
                for j in range(start, start + width) {
                    piece = piece + chars[j]
                }
                out.append(piece)
                start += width
            }
            cur = ""
            for j in range(start, n) {
                cur = cur + chars[j]
            }
            curlen = n - start
        }
    }
    if curlen > 0 {
        out.append(cur)
    }
    return out
}

fn boxline(s: str, width: int, align: str) -> str {
    let pad = width - clen(s)
    let left = 0
    if align == "R" { left = pad }
    if align == "C" { left = pad // 2 }
    let right = pad - left
    return "│ " + " " * left + s + " " * right + " │"
}

fn main() {
    let lines = read_lines()
    let head = [p for p in lines[0].split(" ") if p != ""]
    let width = int(head[0])
    let align = head[1]

    # Collect paragraphs: maximal groups of non-blank lines.
    let paras: [[str]] = []
    let cur: [str] = []
    for i in range(1, len(lines)) {
        let ws = [p for p in lines[i].split(" ") if p != ""]
        if len(ws) == 0 {
            if len(cur) > 0 {
                paras.append(cur)
                cur = []
            }
        } else {
            for p in ws {
                cur.append(p)
            }
        }
    }
    if len(cur) > 0 {
        paras.append(cur)
    }

    # Statistics over all words.
    let nwords = 0
    let nchars = 0
    let nbytes = 0
    for para in paras {
        for w in para {
            nwords += 1
            nchars += clen(w)
            nbytes += len(w)
        }
    }

    let out: [str] = []
    out.append("┌" + "─" * (width + 2) + "┐")
    for pi in range(len(paras)) {
        if pi > 0 {
            out.append("│ " + " " * width + " │")
        }
        for line in wrap_para(paras[pi], width) {
            out.append(boxline(line, width, align))
        }
    }
    out.append("└" + "─" * (width + 2) + "┘")
    print("\n".join(out))
    print(f"words={nwords} chars={nchars} bytes={nbytes}")
}
```