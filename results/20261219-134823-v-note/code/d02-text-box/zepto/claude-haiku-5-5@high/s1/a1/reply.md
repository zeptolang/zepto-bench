The program reads the width and alignment from the first line, then splits the remaining lines into paragraphs of words, splitting on spaces only. Each paragraph is wrapped by character count (using `list(word)`), and the box is printed with the requested alignment. Word, character and byte totals are accumulated while reading the words. I have not compiled or run it.

```zepto
fn clen(s: str) -> int {
    let n = 0
    for c in s {
        n += 1
    }
    return n
}

fn row(content: str, w: int, a: str) -> str {
    let total = w - clen(content)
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
            let rest = chars
            while len(rest) > w {
                out.append("".join(rest[0:w]))
                rest = rest[w:]
            }
            cur = "".join(rest)
            curlen = len(rest)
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

    let nwords = 0
    let total_chars = 0
    let total_bytes = 0

    let paras: [[str]] = []
    let cur_para: [str] = []

    for i in range(1, len(lines)) {
        let line = lines[i]
        let ws: [str] = []
        for w2 in line.split(" ") {
            if w2 != "" {
                ws.append(w2)
            }
        }
        if len(ws) == 0 {
            if len(cur_para) > 0 {
                paras.append(cur_para)
                cur_para = []
            }
        } else {
            for word in ws {
                nwords += 1
                total_chars += clen(word)
                total_bytes += len(word)
                cur_para.append(word)
            }
        }
    }
    if len(cur_para) > 0 {
        paras.append(cur_para)
    }

    let top = "┌" + "─" * (w + 2) + "┐"
    print(top)
    for p in range(len(paras)) {
        if p > 0 {
            print("│ " + " " * w + " │")
        }
        for ln in wrap(paras[p], w) {
            print(row(ln, w, a))
        }
    }
    print("└" + "─" * (w + 2) + "┘")
    print(f"words={nwords} chars={total_chars} bytes={total_bytes}")
}
```