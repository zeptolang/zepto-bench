```zepto
# Text in a box: wrap text to a width and draw a box around it.

fn clen(s: str) -> int {
    # number of code points: count bytes that are not UTF-8 continuation bytes
    let n = 0
    for b in s.bytes() {
        if (b & 192) != 128 {
            n += 1
        }
    }
    return n
}

fn words_of(line: str) -> [str] {
    let res: [str] = []
    for w in line.split(" ") {
        if w != "" {
            res.append(w)
        }
    }
    return res
}

fn wrap_para(words: [str], width: int) -> [str] {
    let out: [str] = []
    let cur = ""
    let curlen = 0
    for w in words {
        let wl = clen(w)
        if wl <= width {
            if curlen == 0 {
                cur = w
                curlen = wl
            } elif curlen + 1 + wl <= width {
                cur = cur + " " + w
                curlen = curlen + 1 + wl
            } else {
                out.append(cur)
                cur = w
                curlen = wl
            }
        } else {
            if curlen > 0 {
                out.append(cur)
                cur = ""
                curlen = 0
            }
            let chars = list(w)
            let pos = 0
            let rem = wl
            while rem > width {
                out.append("".join(chars[pos:pos + width]))
                pos += width
                rem -= width
            }
            cur = "".join(chars[pos:])
            curlen = rem
        }
    }
    if curlen > 0 {
        out.append(cur)
    }
    return out
}

fn frame_line(content: str, cl: int, width: int, align: str) -> str {
    let pad = width - cl
    let left = 0
    if align == "R" {
        left = pad
    } elif align == "C" {
        left = pad // 2
    }
    let right = pad - left
    return "│ " + " " * left + content + " " * right + " │"
}

fn main() {
    let lines = read_lines()
    if len(lines) == 0 {
        return
    }
    let hdr = lines[0].split()
    let width = int(hdr[0])
    let align = hdr[1]

    let paras: [[str]] = []
    let para: [str] = []
    let total_words = 0
    let total_chars = 0
    let total_bytes = 0

    for line in lines[1:] {
        let ws = words_of(line)
        if len(ws) == 0 {
            if len(para) > 0 {
                paras.append(para)
                para = []
            }
        } else {
            for w in ws {
                para.append(w)
                total_words += 1
                total_chars += clen(w)
                total_bytes += len(w)
            }
        }
    }
    if len(para) > 0 {
        paras.append(para)
    }

    let border = "─" * (width + 2)
    print("┌" + border + "┐")
    for pi, p in enumerate(paras) {
        if pi > 0 {
            print(frame_line("", 0, width, align))
        }
        for ln in wrap_para(p, width) {
            print(frame_line(ln, clen(ln), width, align))
        }
    }
    print("└" + border + "┘")
    print(f"words={total_words} chars={total_chars} bytes={total_bytes}")
}
```