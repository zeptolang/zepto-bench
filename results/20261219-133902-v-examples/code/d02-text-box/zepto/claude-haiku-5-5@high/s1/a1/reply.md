```zepto
# Text in a box: wrap text to a width, align each line, and draw a border.

fn clen(s: str) -> int {
    return len(list(s))
}

# Wrap the words of one paragraph into lines of at most `width` characters.
fn wrap(words: [str], width: int) -> [str] {
    let out: [str] = []
    let cur = ""
    let curlen = 0
    for w in words {
        let chs = list(w)
        let wl = len(chs)
        if wl <= width {
            if curlen == 0 {
                cur = w
                curlen = wl
            } else {
                if curlen + 1 + wl <= width {
                    cur = cur + " " + w
                    curlen = curlen + 1 + wl
                } else {
                    out.append(cur)
                    cur = w
                    curlen = wl
                }
            }
        } else {
            if curlen > 0 {
                out.append(cur)
                cur = ""
                curlen = 0
            }
            let start = 0
            while wl - start > width {
                out.append("".join(chs[start:start + width]))
                start += width
            }
            cur = "".join(chs[start:])
            curlen = wl - start
        }
    }
    if curlen > 0 {
        out.append(cur)
    }
    return out
}

# Build one boxed line with the content aligned as requested.
fn frame(s: str, width: int, align: str) -> str {
    let pad = width - clen(s)
    let left = pad if align == "R" else (pad // 2 if align == "C" else 0)
    let right = pad - left
    return "│ " + " " * left + s + " " * right + " │"
}

fn main() {
    let lines = read_lines()
    if len(lines) == 0 {
        return
    }
    let parts = [p for p in lines[0].split(" ") if p != ""]
    let width = int(parts[0])
    let align = parts[1]

    # Group the words into paragraphs separated by blank lines.
    let paras: [[str]] = []
    let cur_words: [str] = []
    for i in range(1, len(lines)) {
        let ws = [p for p in lines[i].split(" ") if p != ""]
        if len(ws) == 0 {
            if len(cur_words) > 0 {
                paras.append(cur_words)
                cur_words = []
            }
        } else {
            for w in ws {
                cur_words.append(w)
            }
        }
    }
    if len(cur_words) > 0 {
        paras.append(cur_words)
    }

    # Statistics over all words, counted before any cutting.
    let nwords = 0
    let nchars = 0
    let nbytes = 0
    for pw in paras {
        for w in pw {
            nwords += 1
            nchars += clen(w)
            nbytes += len(w)
        }
    }

    print("┌" + "─" * (width + 2) + "┐")
    for pi, pw in enumerate(paras) {
        if pi > 0 {
            print("│ " + " " * width + " │")
        }
        let wrapped = wrap(pw, width)
        for s in wrapped {
            print(frame(s, width, align))
        }
    }
    print("└" + "─" * (width + 2) + "┘")
    print(f"words={nwords} chars={nchars} bytes={nbytes}")
}
```