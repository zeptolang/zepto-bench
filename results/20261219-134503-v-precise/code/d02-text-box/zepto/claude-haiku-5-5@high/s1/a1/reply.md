```zepto
fn wrap_para(words: [str], w: int) -> [str] {
    let lines: [str] = []
    let cur = ""
    let cl = 0
    for word in words {
        let cs = list(word)
        let n = len(cs)
        if n <= w {
            if cl == 0 {
                cur = word
                cl = n
            } elif cl + 1 + n <= w {
                cur = cur + " " + word
                cl = cl + 1 + n
            } else {
                lines.append(cur)
                cur = word
                cl = n
            }
        } else {
            if cl > 0 {
                lines.append(cur)
                cur = ""
                cl = 0
            }
            let i = 0
            let r = n
            while r > w {
                lines.append("".join(cs[i:i + w]))
                i += w
                r -= w
            }
            cur = "".join(cs[i:])
            cl = r
        }
    }
    if cl > 0 {
        lines.append(cur)
    }
    return lines
}

fn boxline(s: str, width: int, align: str) -> str {
    let cl = len(list(s))
    let total = width - cl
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
    let hp = [p for p in lines[0].split(" ") if p != ""]
    let width = int(hp[0])
    let align = hp[1]

    let paras: [[str]] = []
    let para: [str] = []
    for line in lines[1:] {
        let ws = [p for p in line.split(" ") if p != ""]
        if len(ws) == 0 {
            if len(para) > 0 {
                paras.append(para)
                para = []
            }
        } else {
            para.extend(ws)
        }
    }
    if len(para) > 0 {
        paras.append(para)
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

    let border = "─" * (width + 2)
    print("┌" + border + "┐")
    for pi, p in enumerate(paras) {
        if pi > 0 {
            print(boxline("", width, align))
        }
        let wrapped = wrap_para(p, width)
        for l in wrapped {
            print(boxline(l, width, align))
        }
    }
    print("└" + border + "┘")
    print(f"words={nw} chars={nc} bytes={nb}")
}
```