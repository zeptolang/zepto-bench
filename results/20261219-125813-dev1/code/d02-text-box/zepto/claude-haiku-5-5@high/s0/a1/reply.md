```zepto
# Text in a box: wrap text to a width and draw a box around it.

fn clen(s: str) -> int {
    let n = 0
    for c in s {
        n += 1
    }
    return n
}

fn split_words(s: str) -> [str] {
    let out: [str] = []
    for p in s.split(" ") {
        if p != "" {
            out.append(p)
        }
    }
    return out
}

fn wrap(words: [str], w: int) -> [str] {
    let out: [str] = []
    let cur = ""
    let cur_len = 0
    for word in words {
        let n = clen(word)
        if n <= w {
            if cur_len == 0 {
                cur = word
                cur_len = n
            } elif cur_len + 1 + n <= w {
                cur = cur + " " + word
                cur_len = cur_len + 1 + n
            } else {
                out.append(cur)
                cur = word
                cur_len = n
            }
        } else {
            if cur_len > 0 {
                out.append(cur)
                cur = ""
                cur_len = 0
            }
            let cs = list(word)
            let start = 0
            let rest = n
            while rest > w {
                out.append("".join(cs[start:start + w]))
                start += w
                rest -= w
            }
            cur = "".join(cs[start:])
            cur_len = rest
        }
    }
    if cur_len > 0 {
        out.append(cur)
    }
    return out
}

fn pad_line(s: str, n: int, w: int, align: str) -> str {
    let total = w - n
    let left = 0
    if align == "R" {
        left = total
    } elif align == "C" {
        left = total // 2
    }
    let right = total - left
    return "│ " + " " * left + s + " " * right + " │"
}

fn main() {
    let lines = read_lines()
    let header = split_words(lines[0])
    let w = int(header[0])
    let align = header[1]

    let paras: [[str]] = []
    let cur_words: [str] = []
    for i in range(1, len(lines)) {
        let ws = split_words(lines[i])
        if len(ws) == 0 {
            if len(cur_words) > 0 {
                paras.append(cur_words)
                cur_words = []
            }
        } else {
            for x in ws {
                cur_words.append(x)
            }
        }
    }
    if len(cur_words) > 0 {
        paras.append(cur_words)
    }

    let nw = 0
    let nc = 0
    let nb = 0
    for para in paras {
        for word in para {
            nw += 1
            nc += clen(word)
            nb += len(word)
        }
    }

    print("┌" + "─" * (w + 2) + "┐")
    let blank = "│ " + " " * w + " │"
    for pidx in range(len(paras)) {
        if pidx > 0 {
            print(blank)
        }
        for ln in wrap(paras[pidx], w) {
            print(pad_line(ln, clen(ln), w, align))
        }
    }
    print("└" + "─" * (w + 2) + "┘")
    print(f"words={nw} chars={nc} bytes={nb}")
}
```