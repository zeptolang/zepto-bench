```zepto
# Text in a box: wrap text to a width (in code points) and draw a box around it.

fn clen(s: str) -> int {
    return len(list(s))
}

fn spaces(k: int) -> str {
    let s = ""
    let j = 0
    while j < k {
        s += " "
        j += 1
    }
    return s
}

# Build a string from characters cs[a..b).
fn sub(cs: [str], a: int, b: int) -> str {
    let s = ""
    let j = a
    while j < b {
        s += cs[j]
        j += 1
    }
    return s
}

# Split a line on spaces, dropping empty pieces.
fn words_of(line: str) -> [str] {
    let res: [str] = []
    for p in line.split(" ") {
        if p != "" {
            res.append(p)
        }
    }
    return res
}

# Wrap the words of one paragraph into lines of at most w characters.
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
            } else {
                if curlen + 1 + n <= w {
                    cur = cur + " " + word
                    curlen = curlen + 1 + n
                } else {
                    out.append(cur)
                    cur = word
                    curlen = n
                }
            }
        } else {
            if curlen > 0 {
                out.append(cur)
                cur = ""
                curlen = 0
            }
            let i = 0
            while n - i > w {
                out.append(sub(cs, i, i + w))
                i += w
            }
            cur = sub(cs, i, n)
            curlen = n - i
        }
    }
    if curlen > 0 {
        out.append(cur)
    }
    return out
}

# One boxed content line of width w with alignment a.
fn boxline(s: str, a: str, w: int) -> str {
    let n = clen(s)
    let total = w - n
    let left = 0
    if a == "R" {
        left = total
    } else {
        if a == "C" {
            left = total // 2
        }
    }
    let right = total - left
    return "│ " + spaces(left) + s + spaces(right) + " │"
}

fn main() {
    let lines = read_lines()
    let hp = words_of(lines[0])
    let w = int(hp[0])
    let a = hp[1]

    let paras: [[str]] = []
    let cur_words: [str] = []
    let i = 1
    while i < len(lines) {
        let ws = words_of(lines[i])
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
        i += 1
    }
    if len(cur_words) > 0 {
        paras.append(cur_words)
    }

    let nw = 0
    let nc = 0
    let nb = 0
    for p in paras {
        for x in p {
            nw += 1
            nc += clen(x)
            nb += len(x)
        }
    }

    print("┌" + "─" * (w + 2) + "┐")
    let pi = 0
    while pi < len(paras) {
        if pi > 0 {
            print(boxline("", a, w))
        }
        for ln in wrap(paras[pi], w) {
            print(boxline(ln, a, w))
        }
        pi += 1
    }
    print("└" + "─" * (w + 2) + "┘")
    print(f"words={nw} chars={nc} bytes={nb}")
}
```