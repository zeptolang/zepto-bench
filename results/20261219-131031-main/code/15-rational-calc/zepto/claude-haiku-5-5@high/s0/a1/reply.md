```zepto
# Exact rational calculator.
# Values are Rat (numerator, denominator in lowest terms, denominator > 0).
# Each line is tokenized, checked against the grammar (fail "syntax"),
# then evaluated (fail with the spec's error messages). Errors are caught
# per line and printed as "ERROR <message>".

struct Rat { p: big, q: big }
struct Tok { kind: int, text: str, r: Rat, dot: bool }
struct P { toks: [Tok], pos: int, vars: {str: Rat} }

fn zero_rat() -> Rat {
    return Rat(big(0), big(1))
}

fn mk(p: big, q: big) -> Rat {
    let pp = p
    let qq = q
    if qq < 0 {
        pp = -pp
        qq = -qq
    }
    let g = gcd(abs(pp), qq)
    if g != 1 {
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
    if b.p == 0 {
        fail("division by zero")
    }
    return mk(a.p * b.q, a.q * b.p)
}

fn rpow(a: Rat, e: Rat) -> Rat {
    if e.q != 1 {
        fail("non-integer exponent")
    }
    if abs(e.p) > 1000 {
        fail("exponent too large")
    }
    let n = int(e.p)
    if n == 0 {
        return Rat(big(1), big(1))
    }
    if n > 0 {
        return Rat(a.p ** n, a.q ** n)
    }
    if a.p == 0 {
        fail("division by zero")
    }
    return mk(a.q ** (-n), a.p ** (-n))
}

# Nearest integer to p/q (q > 0), halves away from zero.
fn rround(p: big, q: big) -> big {
    if p >= 0 {
        return (2 * p + q) // (2 * q)
    }
    return -((2 * (-p) + q) // (2 * q))
}

fn fmt_rat(r: Rat) -> str {
    if r.q == 1 {
        return str(r.p)
    }
    return str(r.p) + "/" + str(r.q)
}

fn fmt_places(r: Rat, k: int) -> str {
    let scale = big(10) ** k
    let n = rround(r.p * scale, r.q)
    let m = abs(n)
    let ip = m // scale
    let fr = m % scale
    let sign = ""
    if n < 0 {
        sign = "-"
    }
    if k == 0 {
        return sign + str(ip)
    }
    let fs = str(fr)
    let pad = "0" * (k - len(fs))
    return sign + str(ip) + "." + pad + fs
}

fn is_digit(c: str) -> bool {
    return c >= "0" and c <= "9"
}

fn is_alpha(c: str) -> bool {
    return (c >= "a" and c <= "z") or (c >= "A" and c <= "Z") or c == "_"
}

fn is_func(name: str) -> bool {
    return name == "floor" or name == "ceil" or name == "round" or name == "abs" or name == "num" or name == "den"
}

fn tokenize(line: str) -> [Tok] {
    let toks: [Tok] = []
    let n = len(line)
    let i = 0
    while i < n {
        let c = line[i]
        if c == " " or c == "\t" {
            i += 1
        } elif is_digit(c) {
            let start = i
            while i < n and is_digit(line[i]) {
                i += 1
            }
            let ip = line[start:i]
            let fp = ""
            let dot = false
            if i + 1 < n and line[i] == "." and is_digit(line[i + 1]) {
                dot = true
                i += 1
                let fs = i
                while i < n and is_digit(line[i]) {
                    i += 1
                }
                fp = line[fs:i]
            }
            let v = big(0)
            for d in ip {
                v = v * 10 + (ord(d) - 48)
            }
            let den = big(1)
            for d in fp {
                v = v * 10 + (ord(d) - 48)
                den = den * 10
            }
            toks.append(Tok(0, "", mk(v, den), dot))
        } elif is_alpha(c) {
            let start = i
            while i < n and (is_alpha(line[i]) or is_digit(line[i])) {
                i += 1
            }
            toks.append(Tok(1, line[start:i], zero_rat(), false))
        } elif c == "+" or c == "-" or c == "*" or c == "/" or c == "^" or c == "(" or c == ")" or c == "=" or c == ":" {
            toks.append(Tok(2, c, zero_rat(), false))
            i += 1
        } else {
            fail("syntax")
        }
    }
    toks.append(Tok(3, "", zero_rat(), false))
    return toks
}

fn is_op(p: P, s: str) -> bool {
    let t = p.toks[p.pos]
    return t.kind == 2 and t.text == s
}

fn want(p: P, s: str) {
    if not is_op(p, s) {
        fail("syntax")
    }
    p.pos += 1
}

# ---- grammar check (no evaluation) ----

fn check_expr(p: P) {
    check_term(p)
    while is_op(p, "+") or is_op(p, "-") {
        p.pos += 1
        check_term(p)
    }
}

fn check_term(p: P) {
    check_factor(p)
    while is_op(p, "*") or is_op(p, "/") {
        p.pos += 1
        check_factor(p)
    }
}

fn check_factor(p: P) {
    if is_op(p, "-") {
        p.pos += 1
        check_factor(p)
    } else {
        check_power(p)
    }
}

fn check_power(p: P) {
    check_atom(p)
    if is_op(p, "^") {
        p.pos += 1
        check_factor(p)
    }
}

fn check_atom(p: P) {
    let t = p.toks[p.pos]
    if t.kind == 0 {
        p.pos += 1
    } elif t.kind == 1 {
        p.pos += 1
        if is_func(t.text) {
            want(p, "(")
            check_expr(p)
            want(p, ")")
        }
    } elif is_op(p, "(") {
        p.pos += 1
        check_expr(p)
        want(p, ")")
    } else {
        fail("syntax")
    }
}

# ---- evaluation ----

fn apply_func(name: str, x: Rat) -> Rat {
    if name == "floor" {
        return Rat(x.p // x.q, big(1))
    }
    if name == "ceil" {
        return Rat(-((-x.p) // x.q), big(1))
    }
    if name == "round" {
        return Rat(rround(x.p, x.q), big(1))
    }
    if name == "abs" {
        return Rat(abs(x.p), x.q)
    }
    if name == "num" {
        return Rat(x.p, big(1))
    }
    return Rat(x.q, big(1))
}

fn ev_expr(s: P) -> Rat {
    let a = ev_term(s)
    while is_op(s, "+") or is_op(s, "-") {
        let op = s.toks[s.pos].text
        s.pos += 1
        let b = ev_term(s)
        if op == "+" {
            a = radd(a, b)
        } else {
            a = rsub(a, b)
        }
    }
    return a
}

fn ev_term(s: P) -> Rat {
    let a = ev_factor(s)
    while is_op(s, "*") or is_op(s, "/") {
        let op = s.toks[s.pos].text
        s.pos += 1
        let b = ev_factor(s)
        if op == "*" {
            a = rmul(a, b)
        } else {
            a = rdiv(a, b)
        }
    }
    return a
}

fn ev_factor(s: P) -> Rat {
    if is_op(s, "-") {
        s.pos += 1
        let x = ev_factor(s)
        return Rat(-x.p, x.q)
    }
    return ev_power(s)
}

fn ev_power(s: P) -> Rat {
    let a = ev_atom(s)
    if is_op(s, "^") {
        s.pos += 1
        let e = ev_factor(s)
        return rpow(a, e)
    }
    return a
}

fn ev_atom(s: P) -> Rat {
    let t = s.toks[s.pos]
    if t.kind == 0 {
        s.pos += 1
        return t.r
    }
    if t.kind == 1 {
        s.pos += 1
        if is_func(t.text) {
            s.pos += 1
            let x = ev_expr(s)
            s.pos += 1
            return apply_func(t.text, x)
        }
        let v = s.vars.get(t.text)
        if v == none {
            fail("undefined variable " + t.text)
        }
        return v!
    }
    s.pos += 1
    let x = ev_expr(s)
    s.pos += 1
    return x
}

# ---- line driver ----

fn run_line(line: str, vars: {str: Rat}) -> str {
    let toks = tokenize(line)
    if toks[0].kind == 3 {
        return ""
    }
    let is_assign = toks[0].kind == 1 and not is_func(toks[0].text) and toks[1].kind == 2 and toks[1].text == "="
    let p = P(toks, 0, vars)
    if is_assign {
        p.pos = 2
    }
    check_expr(p)
    let places = -1
    if not is_assign and is_op(p, ":") {
        p.pos += 1
        let t = p.toks[p.pos]
        if t.kind != 0 or t.dot or t.r.p > 100 {
            fail("syntax")
        }
        places = int(t.r.p)
        p.pos += 1
    }
    if p.toks[p.pos].kind != 3 {
        fail("syntax")
    }
    if is_assign {
        p.pos = 2
    } else {
        p.pos = 0
    }
    let r = ev_expr(p)
    if is_assign {
        let name = toks[0].text
        vars[name] = r
        return fmt_rat(r)
    }
    if places >= 0 {
        return fmt_places(r, places)
    }
    return fmt_rat(r)
}

fn main() {
    let vars: {str: Rat} = {}
    for line in read_lines() {
        try {
            let out = run_line(line, vars)
            if out != "" {
                print(out)
            }
        } catch e {
            print("ERROR " + e)
        }
    }
}
```