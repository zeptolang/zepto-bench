```zepto
# Text in a box: wrap text to a width (in code points) and draw a box around it.

fn tokens(line: str) -> [str] {
    let out: [str] = []
    for p in line.split(" ") {
        if p != "" {
            out.append(p)
        }
    }
    return out
}

fn take(cs: [str], a: int, b: int) -> str {
    let s = ""
    for i in range(a, b) {
        s = s + cs[i]
    }
    return s
}

fn wrap(words: [str], width: int) -> [str] {
    let out: [str] = []
    let cur = ""
    let curn = 0
    for w in words {
        let cs = list(w)
        let n = len(cs)
        if n <= width {
            if curn == 0 {
                cur = w
                curn = n
            } else if curn + 1 + n <= width {
                cur = cur + " " + w
                curn = curn + 1 + n
            } else {
                out.append(cur)
                cur = w
                curn = n
            }
        } else {
            if curn > 0 {
                out.append(cur)
                cur = ""
                curn = 0
            }
            let start = 0
            while n - start > width {
                out.append(take(cs, start, start + width))
                start += width
            }
            cur = take(cs, start, n)
            curn = n - start
        }
    }
    if curn > 0 {
        out.append(cur)
    }
    return out
}

fn emit_line(content: str, width: int, align: str) {
    let n = len(list(content))
    let pad = width - n
    let l = 0
    if align == "L" {
        l = 0
    } else if align == "R" {
        l = pad
    } else {
        l = pad // 2
    }
    let r = pad - l
    print("│ " + " " * l + content + " " * r + " │")
}

fn main() {
    let lines = read_lines()
    if len(lines) == 0 {
        return
    }
    let head = tokens(lines[0])
    let width = int(head[0])
    let align = head[1]

    let paras: [[str]] = []
    let cur_words: [str] = []
    let wc = 0
    let chc = 0
    let byc = 0

    for i in range(1, len(lines)) {
        let toks = tokens(lines[i])
        if len(toks) == 0 {
            if len(cur_words) > 0 {
                paras.append(cur_words)
                cur_words = []
            }
        } else {
            for t in toks {
                cur_words.append(t)
                wc += 1
                chc += len(list(t))
                byc += len(t)
            }
        }
    }
    if len(cur_words) > 0 {
        paras.append(cur_words)
    }

    print("┌" + "─" * (width + 2) + "┐")
    for p in range(len(paras)) {
        if p > 0 {
            print("│ " + " " * width + " │")
        }
        for line in wrap(paras[p], width) {
            emit_line(line, width, align)
        }
    }
    print("└" + "─" * (width + 2) + "┘")
    print(f"words={wc} chars={chc} bytes={byc}")
}
```