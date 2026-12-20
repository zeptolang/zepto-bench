```zepto
# Exact rational calculator.
# Values are big-integer fractions p/q kept in lowest terms with q > 0.
# Each line is first checked by a syntax-only pass (no arithmetic, no lookups),
# then evaluated by the same grammar with arithmetic switched on.

struct Rat { p: big, q: big }
struct Tok { kind: str, text: str }

let ZERO = big(0)
let ONE = big(1)
let vars: {str: Rat} = {}
let toks: [Tok] = []
let pos = 0
let evaluating = false

fn mk(p: big, q: big) -> Rat {
    if p == ZERO { return Rat(ZERO, ONE) }
    let pp = p
    let qq = q
    if qq < ZERO {
        pp = -pp
        qq = -qq
    }
    let g = gcd(abs(pp), qq)
    if g != ONE {
        pp = pp // g
        qq = qq // g
    }
    return Rat(pp, qq)
}

fn radd(a: Rat, b: Rat) -> Rat {
    return mk(a.p * b.q + b.p * a.q, a.q * b.q)
}

fn rsub(a: Rat, b: Rat) -> Rat {
    return mk(a.p * b.q - b.p * a.q, a.q * b.q)
}

fn rmul(a: Rat, b: Rat) -> Rat {
    return mk(a.p * b.p, a.q * b.q)
}

fn rdiv(a: Rat, b: Rat) -> Rat {
    if b.p == ZERO { fail("division by zero") }
    return mk(a.p * b.q, a.q * b.p)
}

fn rneg(a: Rat) -> Rat {
    return Rat(-a.p, a.q)
}

fn rpow(a: Rat, e: Rat) -> Rat {
    if e.q != ONE { fail("non-integer exponent") }
    if abs(e.p) > big(1000) { fail("exponent too large") }
    let n = int(e.p)
    if n == 0 { return Rat(ONE, ONE) }
    if n > 0 {
        return Rat(a.p ** n, a.q ** n)
    }
    if a.p == ZERO { fail("division by zero") }
    let m = -n
    return mk(a.q ** m, a.p ** m)
}

# round p/q (q > 0) to an integer, halves away from zero
fn round_nums(p: big, q: big) -> big {
    let bigP = abs(p)
    let r = (bigP * 2 + q) // (q * 2)
    if p < ZERO { return -r }
    return r
}

fn apply_func(name: str, a: Rat) -> Rat {
    if name == "floor" { return Rat(a.p // a.q, ONE) }
    if name == "ceil" { return Rat(-((-a.p) // a.q), ONE) }
    if name == "round" { return Rat(round_nums(a.p, a.q), ONE) }
    if name == "abs" { return Rat(abs(a.p), a.q) }
    if name == "num" { return Rat(a.p, ONE) }
    return Rat(a.q, ONE)
}

fn is_func(s: str) -> bool {
    return s == "floor" or s == "ceil" or s == "round" or s == "abs" or s == "num" or s == "den"
}

fn rat_from_text(t: str) -> Rat {
    let v = ZERO
    let d = ONE
    let seen = false
    for c in t {
        if c == "." {
            seen = true
        } else {
            v = v * 10 + big(ord(c) - 48)
            if seen {
                d = d * 10
            }
        }
    }
    return mk(v, d)
}

fn fmt_rat(a: Rat) -> str {
    if a.q == ONE { return str(a.p) }
    return str(a.p) + "/" + str(a.q)
}

fn fmt_places(a: Rat, k: int) -> str {
    let scale = ONE
    for i in range(k) {
        scale = scale * 10
    }
    let rr = round_nums(a.p * scale, a.q)
    let neg = rr < ZERO
    let mag = abs(rr)
    let ip = mag // scale
    let fp = mag % scale
    let s = str(ip)
    if neg { s = "-" + s }
    if k > 0 {
        let fs = str(fp)
        while len(fs) < k {
            fs = "0" + fs
        }
        s = s + "." + fs
    }
    return s
}

fn is_digit(c: str) -> bool {
    return c >= "0" and c <= "9"
}

fn is_alpha(c: str) -> bool {
    return (c >= "a" and c <= "z") or (c >= "A" and c <= "Z") or c == "_"
}

fn tokenize(s: str) -> [Tok] {
    let out: [Tok] = []
    let i = 0
    let n = len(s)
    while i < n {
        let c = s[i]
        if c == " " or c == "\t" {
            i += 1
        } elif is_digit(c) {
            let j = i
            while j < n and is_digit(s[j]) {
                j += 1
            }
            if j + 1 < n and s[j] == "." and is_digit(s[j + 1]) {
                j += 1
                while j < n and is_digit(s[j]) {
                    j += 1
                }
            }
            out.append(Tok("num", s[i:j]))
            i = j
        } elif is_alpha(c) {
            let j = i
            while j < n and (is_alpha(s[j]) or is_digit(s[j])) {
                j += 1
            }
            out.append(Tok("name", s[i:j]))
            i = j
        } elif c in "+-*/^()=:" {
            out.append(Tok("op", c))
            i += 1
        } else {
            fail("syntax")
        }
    }
    return out
}

fn is_op(s: str) -> bool {
    return pos < len(toks) and toks[pos].kind == "op" and toks[pos].text == s
}

fn expect(s: str) {
    if not is_op(s) { fail("syntax") }
    pos += 1
}

fn parse_expr() -> Rat {
    let v = parse_term()
    while is_op("+") or is_op("-") {
        let op = toks[pos].text
        pos += 1
        let r = parse_term()
        if evaluating {
            if op == "+" {
                v = radd(v, r)
            } else {
                v = rsub(v, r)
            }
        }
    }
    return v
}

fn parse_term() -> Rat {
    let v = parse_factor()
    while is_op("*") or is_op("/") {
        let op = toks[pos].text
        pos += 1
        let r = parse_factor()
        if evaluating {
            if op == "*" {
                v = rmul(v, r)
            } else {
                v = rdiv(v, r)
            }
        }
    }
    return v
}

fn parse_factor() -> Rat {
    if is_op("-") {
        pos += 1
        let v = parse_factor()
        if evaluating {
            v = rneg(v)
        }
        return v
    }
    return parse_power()
}

fn parse_power() -> Rat {
    let base = parse_atom()
    if is_op("^") {
        pos += 1
        let e = parse_factor()
        if evaluating {
            return rpow(base, e)
        }
    }
    return base
}

fn parse_atom() -> Rat {
    if pos >= len(toks) { fail("syntax") }
    let t = toks[pos]
    if t.kind == "num" {
        pos += 1
        if evaluating { return rat_from_text(t.text) }
        return Rat(ZERO, ONE)
    }
    if t.kind == "name" {
        pos += 1
        if is_func(t.text) {
            expect("(")
            let a = parse_expr()
            expect(")")
            if evaluating { return apply_func(t.text, a) }
            return Rat(ZERO, ONE)
        }
        if evaluating {
            if t.text in vars { return vars[t.text] }
            fail("undefined variable " + t.text)
        }
        return Rat(ZERO, ONE)
    }
    if is_op("(") {
        pos += 1
        let v = parse_expr()
        expect(")")
        return v
    }
    fail("syntax")
    return Rat(ZERO, ONE)
}

fn parse_places() -> int {
    if pos >= len(toks) or toks[pos].kind != "num" { fail("syntax") }
    let t = toks[pos].text
    if "." in t { fail("syntax") }
    pos += 1
    let v = 0
    for c in t {
        if v <= 100 {
            v = v * 10 + (ord(c) - 48)
        }
    }
    if v > 100 { fail("syntax") }
    return v
}

fn run_line(line: str) -> str {
    toks = tokenize(line)
    if len(toks) == 0 { return "" }
    pos = 0
    evaluating = false
    let target = ""
    if len(toks) >= 2 and toks[0].kind == "name" and toks[1].kind == "op" and toks[1].text == "=" and not is_func(toks[0].text) {
        target = toks[0].text
        pos = 2
    }
    let start = pos
    # syntax pass
    parse_expr()
    let places = -1
    if target == "" and is_op(":") {
        pos += 1
        places = parse_places()
    }
    if pos != len(toks) { fail("syntax") }
    # evaluation pass
    evaluating = true
    pos = start
    let v = parse_expr()
    if target != "" {
        vars[target] = v
        return fmt_rat(v)
    }
    if places >= 0 {
        return fmt_places(v, places)
    }
    return fmt_rat(v)
}

fn process(line: str) -> str {
    let out = ""
    try {
        out = run_line(line)
    } catch e {
        out = "ERROR " + e
    }
    return out
}

fn main() {
    for line in read_lines() {
        let out = process(line)
        if out != "" {
            print(out)
        }
    }
}
```