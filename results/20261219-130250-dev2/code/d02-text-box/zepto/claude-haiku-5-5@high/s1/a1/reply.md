```zepto
# Text in a box: wrap a text to width W and draw a box around it.

fn wrap_para(ws: [str], w: int) -> [str] {
    let lines: [str] = []
    let cur = ""
    let curlen = 0
    for word in ws {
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
            let pos = 0
            while n - pos > w {
                lines.append("".join(chars[pos:pos + w]))
                pos += w
            }
            cur = "".join(chars[pos:])
            curlen = n - pos
        }
    }
    if curlen > 0 {
        lines.append(cur)
    }
    return lines
}

fn make_row(s: str, w: int, a: str) -> str {
    let k = len(list(s))
    let pad = w - k
    let left = 0
    if a == "R" {
        left = pad
    } elif a == "C" {
        left = pad // 2
    }
    let right = pad - left
    return "│ " + " " * left + s + " " * right + " │"
}

fn main() {
    let data = read_all()
    let parts = data.split("\n")
    let hdr = [p for p in parts[0].strip().split(" ") if p != ""]
    let w = int(hdr[0])
    let align = hdr[1]

    let paras: [[str]] = []
    let cur: [str] = []
    for i in range(1, len(parts)) {
        let ws = [x for x in parts[i].split(" ") if x != ""]
        if len(ws) == 0 {
            if len(cur) > 0 {
                paras.append(cur)
                cur = []
            }
        } else {
            for x in ws {
                cur.append(x)
            }
        }
    }
    if len(cur) > 0 {
        paras.append(cur)
    }

    let total_words = 0
    let total_chars = 0
    let total_bytes = 0
    for para in paras {
        for x in para {
            total_words += 1
            total_chars += len(list(x))
            total_bytes += len(x)
        }
    }

    let border = "─" * (w + 2)
    print("┌" + border + "┐")
    for i, para in enumerate(paras) {
        if i > 0 {
            print("│ " + " " * w + " │")
        }
        for line in wrap_para(para, w) {
            print(make_row(line, w, align))
        }
    }
    print("└" + border + "┘")
    print(f"words={total_words} chars={total_chars} bytes={total_bytes}")
}
```