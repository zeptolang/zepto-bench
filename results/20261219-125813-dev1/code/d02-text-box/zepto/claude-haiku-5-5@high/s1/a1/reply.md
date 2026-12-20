```zepto
fn split_words(line: str) -> [str] {
    let ws: [str] = []
    for w in line.split(" ") {
        if w != "" {
            ws.append(w)
        }
    }
    return ws
}

fn pad_line(content: str, clen: int, w: int, a: str) -> str {
    let total = w - clen
    let left = 0
    if a == "R" {
        left = total
    } elif a == "C" {
        left = total // 2
    }
    let right = total - left
    return "│ " + " " * left + content + " " * right + " │"
}

fn wrap(words: [str], w: int) -> [str] {
    let out: [str] = []
    let cur = ""
    let curlen = 0
    for word in words {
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
            let i = 0
            while n - i > w {
                out.append("".join(chars[i:i + w]))
                i += w
            }
            cur = "".join(chars[i:])
            curlen = n - i
        }
    }
    if curlen > 0 {
        out.append(cur)
    }
    return out
}

fn main() {
    let lines = read_lines()
    let head = lines[0].split()
    let w = int(head[0])
    let a = head[1]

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
    for p in paras {
        for word in p {
            nw += 1
            nc += len(list(word))
            nb += len(word)
        }
    }

    print("┌" + "─" * (w + 2) + "┐")
    let first = true
    for p in paras {
        if not first {
            print("│ " + " " * w + " │")
        }
        first = false
        for ln in wrap(p, w) {
            print(pad_line(ln, len(list(ln)), w, a))
        }
    }
    print("└" + "─" * (w + 2) + "┘")
    print(f"words={nw} chars={nc} bytes={nb}")
}
```