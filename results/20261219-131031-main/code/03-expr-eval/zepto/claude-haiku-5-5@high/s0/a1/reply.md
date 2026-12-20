```zepto
# Expression evaluator: integer arithmetic on each input line.
# Syntax errors are raised with fail() and caught per line.
# Division by zero is recorded in a flag so the whole line is still parsed.

struct Parser {
    toks: [str],
    pos: int,
    divzero: bool
}

fn tokenize(line: str) -> [str] {
    let toks: [str] = []
    let i = 0
    let n = len(line)
    while i < n {
        let c = line[i]
        if c == " " or c == "\t" {
            i += 1
        } elif c >= "0" and c <= "9" {
            let j = i
            while j < n and line[j] >= "0" and line[j] <= "9" {
                j += 1
            }
            toks.append(line[i:j])
            i = j
        } elif c in ["+", "-", "*", "/", "%", "(", ")"] {
            toks.append(c)
            i += 1
        } else {
            fail("syntax")
        }
    }
    return toks
}

impl_placeholder_never_used = 0

fn evaluate(line: str) -> str {
    let res = "ERROR syntax"
    try {
        let toks = tokenize(line)
        let p = Parser(toks, 0, false)
        let v = p.expr()
        if p.pos != len(toks) {
            fail("syntax")
        }
        if p.divzero {
            res = "ERROR division by zero"
        } else {
            res = str(v)
        }
    } catch e {
        res = "ERROR syntax"
    }
    return res
}

fn main() {
    for line in read_lines() {
        print(evaluate(line))
    }
}
```