This scans each line with a stack of open brackets and a flag for being inside a string. Each line is checked independently, and errors are reported in the order the spec gives: unexpected closer, then unterminated string, then the leftmost unclosed bracket. I have not compiled it, so treat the Zepto syntax as untested against the toolchain.

```zepto
fn match_open(c: str) -> str {
    if c == ")" {
        return "("
    }
    if c == "]" {
        return "["
    }
    return "{"
}

fn check(line: str) -> str {
    let chars: [str] = []
    let cols: [int] = []
    let in_str = false
    let str_start = 0
    let n = len(line)
    let i = 0
    while i < n {
        let c = line[i]
        let col = i + 1
        if in_str {
            if c == "\\" {
                if i + 1 >= n {
                    break
                }
                i += 2
                continue
            }
            if c == "\"" {
                in_str = false
            }
            i += 1
            continue
        }
        if c == "\"" {
            in_str = true
            str_start = col
        } elif c == "(" or c == "[" or c == "{" {
            chars.append(c)
            cols.append(col)
        } elif c == ")" or c == "]" or c == "}" {
            if len(chars) == 0 or chars[len(chars) - 1] != match_open(c) {
                return f"ERR {col} unexpected {c}"
            }
            chars.pop()
            cols.pop()
        }
        i += 1
    }
    if in_str {
        return f"ERR {str_start} unterminated string"
    }
    if len(chars) > 0 {
        return f"ERR {cols[0]} unclosed {chars[0]}"
    }
    return "OK"
}

fn main() {
    for line in read_lines() {
        print(check(line))
    }
}
```