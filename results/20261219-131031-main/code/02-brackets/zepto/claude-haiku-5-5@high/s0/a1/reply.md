```zepto
# Bracket checker: report the first bracket or string problem on each line.

fn matching(o: str, c: str) -> bool {
    return (o == "(" and c == ")") or (o == "[" and c == "]") or (o == "{" and c == "}")
}

fn check(s: str) -> str {
    let n = len(s)
    let i = 0
    let in_str = false
    let str_col = 0
    let ch: [str] = []
    let cols: [int] = []
    while i < n {
        let c = s[i]
        let col = i + 1
        if in_str {
            if c == "\\" and i + 1 < n {
                i += 2
            } else {
                if c == "\"" {
                    in_str = false
                }
                i += 1
            }
            continue
        }
        if c == "\"" {
            in_str = true
            str_col = col
            i += 1
            continue
        }
        if c == "(" or c == "[" or c == "{" {
            ch.append(c)
            cols.append(col)
        } else if c == ")" or c == "]" or c == "}" {
            if len(ch) == 0 {
                return f"ERR {col} unexpected {c}"
            }
            let o = ch[len(ch) - 1]
            if not matching(o, c) {
                return f"ERR {col} unexpected {c}"
            }
            ch.pop()
            cols.pop()
        }
        i += 1
    }
    if in_str {
        return f"ERR {str_col} unterminated string"
    }
    if len(ch) > 0 {
        return f"ERR {cols[0]} unclosed {ch[0]}"
    }
    return "OK"
}

fn main() {
    for line in read_lines() {
        print(check(line))
    }
}
```