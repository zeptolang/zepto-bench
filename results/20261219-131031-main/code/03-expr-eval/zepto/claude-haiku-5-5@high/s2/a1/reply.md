This is a recursive-descent parser over a token list. Each literal and intermediate value is a `big`, so the arithmetic cannot overflow. A zero divisor sets a flag and substitutes 0, so evaluation continues without crashing. Syntax errors take priority over the division-by-zero flag. I have not compiled or run it.

```zepto
struct P { toks: [str], pos: int, dz: bool }

fn tokenize(line: str) -> [str] {
    let toks: [str] = []
    let i = 0
    let n = len(line)
    while i < n {
        let c = line[i]
        if c == " " or c == "\t" {
            i += 1
        } elif c >= "0" and c <= "9" {
            let start = i
            while i < n and line[i] >= "0" and line[i] <= "9" {
                i += 1
            }
            toks.append(line[start:i])
        } elif c in ["+", "-", "*", "/", "%", "(", ")"] {
            toks.append(c)
            i += 1
        } else {
            fail("syntax")
        }
    }
    return toks
}

fn peek(p: P) -> str {
    if p.pos < len(p.toks) {
        return p.toks[p.pos]
    }
    return ""
}

fn is_num(t: str) -> bool {
    return len(t) > 0 and t[0] >= "0" and t[0] <= "9"
}

fn parse_number(t: str) -> big {
    let v = big(0)
    for c in t {
        v = v * 10 + (ord(c) - 48)
    }
    return v
}

fn parse_primary(p: P) -> big {
    let t = peek(p)
    if t == "(" {
        p.pos += 1
        let v = parse_expr(p)
        if peek(p) != ")" {
            fail("syntax")
        }
        p.pos += 1
        return v
    }
    if is_num(t) {
        p.pos += 1
        return parse_number(t)
    }
    fail("syntax")
    return big(0)
}

fn parse_unary(p: P) -> big {
    if peek(p) == "-" {
        p.pos += 1
        let v = parse_unary(p)
        return big(0) - v
    }
    return parse_primary(p)
}

fn parse_term(p: P) -> big {
    let v = parse_unary(p)
    while peek(p) == "*" or peek(p) == "/" or peek(p) == "%" {
        let op = peek(p)
        p.pos += 1
        let r = parse_unary(p)
        if op == "*" {
            v = v * r
        } elif op == "/" {
            if r == big(0) {
                p.dz = true
                v = big(0)
            } else {
                v = trunc_div(v, r)
            }
        } else {
            if r == big(0) {
                p.dz = true
                v = big(0)
            } else {
                v = trunc_mod(v, r)
            }
        }
    }
    return v
}

fn parse_expr(p: P) -> big {
    let v = parse_term(p)
    while peek(p) == "+" or peek(p) == "-" {
        let op = peek(p)
        p.pos += 1
        let r = parse_term(p)
        if op == "+" {
            v = v + r
        } else {
            v = v - r
        }
    }
    return v
}

fn main() {
    for line in read_lines() {
        try {
            let toks = tokenize(line)
            let p = P(toks, 0, false)
            let v = parse_expr(p)
            if p.pos != len(toks) {
                fail("syntax")
            }
            if p.dz {
                print("ERROR division by zero")
            } else {
                print(v)
            }
        } catch e {
            print("ERROR syntax")
        }
    }
}
```