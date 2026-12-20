```zepto
# Text in a box: wrap text to width W and draw a box around it.

fn clen(s: str) -> int {
    return len(list(s))
}

fn words_of(line: str) -> [str] {
    let res: [str] = []
    for p in line.split(" ") {
        if p != "" {
            res.append(p)
        }
    }
    return res
}

fn wrap(words: [str], w: int) -> [str] {
    let out: [str] = []
    let cur = ""
    let curn = 0
    for word in words {
        let cs = list(word)
        let n = len(cs)
        if n <= w {
            if curn == 0 {
                cur = word
                curn = n
            } else if curn + 1 + n <= w {
                cur = cur + " " + word
                curn = curn + 1 + n
            } else {
                out.append(cur)
                cur = word
                curn = n
            }
        } else {
            if curn > 0 {
                out.append(cur)
                cur = ""
                curn = 0
            }
            let i = 0
            while n - i > w {
                let piece = ""
                let j = 0
                while j < w {
                    piece += cs[i + j]
                    j += 1
                }
                out.append(piece)
                i += w
            }
            cur = ""
            curn = n - i
            while i < n {
                cur += cs[i]
                i += 1
            }
        }
    }
    if curn > 0 {
        out.append(cur)
    }
    return out
}

fn boxline(s: str, w: int, align: str) -> str {
    let pad = w - clen(s)
    let left = 0
    let right = 0
    if align == "L" {
        right = pad
    } else if align == "R" {
        left = pad
    } else {
        left = pad // 2
        right = pad - left
    }
    return "│ " + (" " * left) + s + (" " * right) + " │"
}

fn main() {
    let lines = read_lines()
    if len(lines) == 0 {
        return
    }
    let head = words_of(lines[0])
    let w = int(head[0])
    let align = head[1]

    let paras: [[str]] = []
    let cur_words: [str] = []
    let nw = 0
    let nc = 0
    let nb = 0
    for idx, line in enumerate(lines) {
        if idx > 0 {
            let ws = words_of(line)
            if len(ws) == 0 {
                if len(cur_words) > 0 {
                    paras.append(cur_words)
                    cur_words = []
                }
            } else {
                for word in ws {
                    cur_words.append(word)
                    nw += 1
                    nc += clen(word)
                    nb += len(word)
                }
            }
        }
    }
    if len(cur_words) > 0 {
        paras.append(cur_words)
    }

    let out: [str] = []
    out.append("┌" + ("─" * (w + 2)) + "┐")
    for pi, para in enumerate(paras) {
        if pi > 0 {
            out.append(boxline("", w, align))
        }
        for ln in wrap(para, w) {
            out.append(boxline(ln, w, align))
        }
    }
    out.append("└" + ("─" * (w + 2)) + "┘")
    out.append(f"words={nw} chars={nc} bytes={nb}")
    for s in out {
        print(s)
    }
}
```