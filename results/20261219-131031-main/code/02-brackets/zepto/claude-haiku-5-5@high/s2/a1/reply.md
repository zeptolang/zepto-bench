```zepto
# Bracket checker: report the first bracket or string problem on each line.

fn matches(top: str, c: str) -> bool {
    let want = "{"
    if c == ")" {
        want = "("
    } elif c == "]" {
        want = "["
    }
    return top == want
}

fn scan(line: str) -> str {
    let n = len(line)
    let stack_c: [str] = []
    let stack_col: [int] = []
    let i = 0
    while i < n {
        let c = line[i]
        if c == "\"" {
            let j = i + 1
            let found = -1
            while j < n {
                if line[j] == "\\" {
                    j += 2
                } elif line[j] == "\"" {
                    found = j
                    break
                } else {
                    j += 1
                }
            }
            if found < 0 {
                return f"ERR {i + 1} unterminated string"
            }
            i = found + 1
            continue
        }
        if c == "(" or c == "[" or c == "{" {
            stack_c.append(c)
            stack_col.append(i + 1)
        } elif c == ")" or c == "]" or c == "}" {
            if len(stack_c) == 0 {
                return f"ERR {i + 1} unexpected {c}"
            }
            let top = stack_c[len(stack_c) - 1]
            if not matches(top, c) {
                return f"ERR {i + 1} unexpected {c}"
            }
            stack_c.pop()
            stack_col.pop()
        }
        i += 1
    }
    if len(stack_c) > 0 {
        return f"ERR {stack_col[0]} unclosed {stack_c[0]}"
    }
    return "OK"
}

fn main() {
    for line in read_lines() {
        print(scan(line))
    }
}
```