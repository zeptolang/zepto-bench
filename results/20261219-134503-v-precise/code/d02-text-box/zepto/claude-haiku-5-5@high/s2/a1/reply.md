The program reads the width and alignment from the first line, groups the remaining lines into paragraphs, and wraps each paragraph by Unicode character count. It pads and centers each line inside the box, then prints the word, character and byte totals. I have not compiled or run it.

```zepto
# Text in a box: wrap text to width W, align it, and draw a box around it.

fn words_of(s: str) -> [str] {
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
            let start = 0
            while n - start > w {
                out.append("".join(cs[start:start + w]))
                start += w
            }
            cur = "".join(cs[start:n])
            curlen = n - start
        }
    }
    if curlen > 0 {
        out.append(cur)
    }
    return out
}

fn pad_line(s: str, w: int, align: str) -> str {
    let n = len(list(s))
    let p = w - n
    let left = 0
    if align == "R" {
        left = p
    } elif align == "C" {
        left = p // 2
    }
    let right = p - left
    return "│ " + " " * left + s + " " * right + " │"
}

fn main() {
    let lines = read_lines()
    if len(lines) == 0 {
        return
    }
    let head = words_of(lines[0])
    let w = int(head[0])
    let align = head[1]

    let all_words: [str] = []
    let paras: [[str]] = []
    let cur: [str] = []
    for line in lines[1:] {
        let ws = words_of(line)
        if len(ws) == 0 {
            if len(cur) > 0 {
                paras.append(cur)
                cur = []
            }
        } else {
            for x in ws {
                cur.append(x)
                all_words.append(x)
            }
        }
    }
    if len(cur) > 0 {
        paras.append(cur)
    }

    let nchars = 0
    let nbytes = 0
    for x in all_words {
        nchars += len(list(x))
        nbytes += len(x)
    }

    print("┌" + "─" * (w + 2) + "┐")
    let first = true
    for para in paras {
        if not first {
            print("│ " + " " * w + " │")
        }
        first = false
        for s in wrap(para, w) {
            print(pad_line(s, w, align))
        }
    }
    print("└" + "─" * (w + 2) + "┘")
    print(f"words={len(all_words)} chars={nchars} bytes={nbytes}")
}
```