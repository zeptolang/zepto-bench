```zepto
# Text in a box: wrap text to width W and draw a box around it.

fn place(s: str, a: str, width: int) -> str {
    let pad = width - len(list(s))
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
    let lines = data.split("\n")
    let head = lines[0].split()
    let width = int(head[0])
    let a = head[1]

    let paras: [[str]] = []
    let cur: [str] = []
    let nw = 0
    let nc = 0
    let nb = 0

    for i in range(1, len(lines)) {
        let ws = [x for x in lines[i].split(" ") if x != ""]
        if len(ws) == 0 {
            if len(cur) > 0 {
                paras.append(cur)
                cur = []
            }
        } else {
            for x in ws {
                cur.append(x)
                nw += 1
                nc += len(list(x))
                nb += len(x)
            }
        }
    }
    if len(cur) > 0 {
        paras.append(cur)
    }

    let out: [str] = []
    for pi in range(len(paras)) {
        if pi > 0 {
            out.append(" " * width)
        }
        let curs = ""
        let curlen = 0
        for x in paras[pi] {
            let chars = list(x)
            let n = len(chars)
            if n <= width {
                if curlen == 0 {
                    curs = x
                    curlen = n
                } elif curlen + 1 + n <= width {
                    curs = curs + " " + x
                    curlen = curlen + 1 + n
                } else {
                    out.append(curs)
                    curs = x
                    curlen = n
                }
            } else {
                if curlen > 0 {
                    out.append(curs)
                    curs = ""
                    curlen = 0
                }
                let rest = chars
                while len(rest) > width {
                    out.append("".join(rest[0:width]))
                    rest = rest[width:]
                }
                curs = "".join(rest)
                curlen = len(rest)
            }
        }
        if curlen > 0 {
            out.append(curs)
        }
    }

    print("┌" + "─" * (width + 2) + "┐")
    for line in out {
        print(place(line, a, width))
    }
    print("└" + "─" * (width + 2) + "┘")
    print(f"words={nw} chars={nc} bytes={nb}")
}
```