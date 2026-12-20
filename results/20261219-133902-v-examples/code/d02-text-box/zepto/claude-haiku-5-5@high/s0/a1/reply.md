```zepto
# Text in a box: wrap text to a width (in code points), align it, and draw a box.

fn words_of(line: str) -> [str] {
    let out: [str] = []
    for w in line.split(" ") {
        if w != "" {
            out.append(w)
        }
    }
    return out
}

fn clen(s: str) -> int {
    let n = 0
    for c in s {
        n += 1
    }
    return n
}

fn wrap(words: [str], width: int) -> [str] {
    let lines: [str] = []
    let cur = ""
    let cur_len = 0
    for w in words {
        let cs = list(w)
        let wl = len(cs)
        if wl <= width {
            if cur_len == 0 {
                cur = w
                cur_len = wl
            } else if cur_len + 1 + wl <= width {
                cur = cur + " " + w
                cur_len = cur_len + 1 + wl
            } else {
                lines.append(cur)
                cur = w
                cur_len = wl
            }
        } else {
            if cur_len > 0 {
                lines.append(cur)
                cur = ""
                cur_len = 0
            }
            let chunk = ""
            let k = 0
            for c in cs {
                if k == width {
                    lines.append(chunk)
                    chunk = ""
                    k = 0
                }
                chunk += c
                k += 1
            }
            cur = chunk
            cur_len = k
        }
    }
    if cur_len > 0 {
        lines.append(cur)
    }
    return lines
}

fn render(line: str, width: int, align: str) -> str {
    let pad = width - clen(line)
    if align == "L" {
        return "│ " + line + " " * pad + " │"
    }
    if align == "R" {
        return "│ " + " " * pad + line + " │"
    }
    let left = pad // 2
    let right = pad - left
    return "│ " + " " * left + line + " " * right + " │"
}

fn main() {
    let lines = read_lines()
    let head = lines[0].split()
    let width = int(head[0])
    let align = head[1]

    let paras: [[str]] = []
    let cur_words: [str] = []
    let words_total = 0
    let chars_total = 0
    let bytes_total = 0

    for idx in range(1, len(lines)) {
        let ws = words_of(lines[idx])
        if len(ws) == 0 {
            if len(cur_words) > 0 {
                paras.append(cur_words)
                cur_words = []
            }
        } else {
            for w in ws {
                cur_words.append(w)
                words_total += 1
                chars_total += clen(w)
                bytes_total += len(w)
            }
        }
    }
    if len(cur_words) > 0 {
        paras.append(cur_words)
    }

    print("┌" + "─" * (width + 2) + "┐")
    for k, p in enumerate(paras) {
        if k > 0 {
            print("│ " + " " * width + " │")
        }
        for ln in wrap(p, width) {
            print(render(ln, width, align))
        }
    }
    print("└" + "─" * (width + 2) + "┘")
    print(f"words={words_total} chars={chars_total} bytes={bytes_total}")
}
```