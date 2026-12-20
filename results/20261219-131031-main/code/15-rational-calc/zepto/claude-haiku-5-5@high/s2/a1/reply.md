```zepto
struct Rat { p: big, q: big }
struct Tok { k: str, t: str }
struct Parser { toks: [Tok], pos: int, ev: bool, env: {str: Rat}, places: int }

fn mk(p: big, q: big) -> Rat {
    let pp = p
    let qq = q
    if qq < 0 {
        pp = -pp
        qq = -qq
    }
    let g = gcd(abs(pp), qq)
    if g > 1 {
        pp = pp // g
        qq = qq // g
    }
    return Rat(pp, qq)
}

fn zero() -> Rat {
    return Rat(big(0), big(1))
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

fn rneg(a: Rat) -> Rat {
    return Rat(-a.p, a.q)
}

fn roundint(n: big, d: big) -> big {
    if n >= 0 {
        return (2 * n + d) // (2 * d)
    }
    return -((-2 * n + d) // (2 * d))
}

fn rfloor(a: Rat) -> Rat {
    return Rat(a.p // a.q, big(1))
}

fn rceil(a: Rat) -> Rat {
    return Rat(-((-a.p) // a.q), big(1))
}

fn rround(a: Rat) -> Rat {
    return Rat(roundint(a.p, a.q), big(1))
}

fn rpow(a: Rat, ex: Rat) -> Rat {
    if ex.q != 1 {
        fail("non-integer exponent")
    }
    if ex.p > 1000 or ex.p < -1000 {
        fail("exponent too large")
    }
    let n = int(ex.p)
    if n >= 0 {
        return Rat(pow(a.p, n), pow(a.q, n))
    }
    if a.p == 0 {
        fail("division by zero")
    }
    let m = -n
    return mk(pow(a.q, m), pow(a.p, m))
}

fn apply_func(name: str, a: Rat) -> Rat {
    if name == "floor" {
        return rfloor(a)
    }
    if name == "ceil" {
        return rceil(a)
    }
    if name == "round" {
        return rround(a)
    }
    if name == "abs" {
        return Rat(abs(a.p), a.q)
    }
    if name == "num" {
        return Rat(a.p, big(1))
    }
    return Rat(a.q, big(1))
}

fn parse_num(t: str) -> Rat {
    let v = big(0)
    let f = 0
    let after = false
    for c in t {
        if c == "." {
            after = true
        } else {
            v = v * 10 + (ord(c) - 48)
            if after {
                f += 1
            }
        }
    }
    return mk(v, pow(big(10), f))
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
            let j = i
            while j < n and is_digit(line[j]) {
                j += 1
            }
            if j + 1 < n and line[j] == "." and is_digit(line[j + 1]) {
                j += 1
                while j < n and is_digit(line[j]) {
                    j += 1
                }
            }
            toks.append(Tok("NUM", line[i:j]))
            i = j
        } elif is_alpha(c) {
            let j = i
            while j < n and (is_alpha(line[j]) or is_digit(line[j])) {
                j += 1
            }
            let name = line[i:j]
            if is_func(name) {
                toks.append(Tok("FUNC", name))
            } else {
                toks.append(Tok("VAR", name))
            }
            i = j
        } elif c in "+-*/^()=:" {
            toks.append(Tok(c, c))
            i += 1
        } else {
            fail("syntax")
        }
    }
    toks.append(Tok("EOF", ""))
    return toks
}

fn peek(ps: Parser) -> str {
    return ps.toks[ps.pos].k
}

fn expect(ps: Parser, k: str) {
    if peek(ps) != k {
        fail("syntax")
    }
    ps.pos += 1
}

fn p_expr(ps: Parser) -> Rat {
    let v = p_term(ps)
    while peek(ps) == "+" or peek(ps) == "-" {
        let op = peek(ps)
        ps.pos += 1
        let w = p_term(ps)
        if ps.ev {
            if op == "+" {
                v = radd(v, w)
            } else {
                v = rsub(v, w)
            }
        }
    }
    return v
}

fn p_term(ps: Parser) -> Rat {
    let v = p_factor(ps)
    while peek(ps) == "*" or peek(ps) == "/" {
        let op = peek(ps)
        ps.pos += 1
        let w = p_factor(ps)
        if ps.ev {
            if op == "*" {
                v = rmul(v, w)
            } else {
                v = rdiv(v, w)
            }
        }
    }
    return v
}

fn p_factor(ps: Parser) -> Rat {
    if peek(ps) == "-" {
        ps.pos += 1
        let v = p_factor(ps)
        if ps.ev {
            return rneg(v)
        }
        return v
    }
    return p_power(ps)
}

fn p_power(ps: Parser) -> Rat {
    let base = p_atom(ps)
    if peek(ps) == "^" {
        ps.pos += 1
        let ex = p_factor(ps)
        if ps.ev {
            return rpow(base, ex)
        }
    }
    return base
}

fn p_atom(ps: Parser) -> Rat {
    let tk = ps.toks[ps.pos]
    if tk.k == "NUM" {
        ps.pos += 1
        if ps.ev {
            return parse_num(tk.t)
        }
        return zero()
    }
    if tk.k == "VAR" {
        ps.pos += 1
        if ps.ev {
            if tk.t in ps.env {
                return ps.env[tk.t]
            }
            fail("undefined variable " + tk.t)
        }
        return zero()
    }
    if tk.k == "FUNC" {
        ps.pos += 1
        expect(ps, "(")
        let a = p_expr(ps)
        expect(ps, ")")
        if ps.ev {
            return apply_func(tk.t, a)
        }
        return zero()
    }
    if tk.k == "(" {
        ps.pos += 1
        let a = p_expr(ps)
        expect(ps, ")")
        return a
    }
    fail("syntax")
    return zero()
}

fn parse_statement(ps: Parser, assign: bool) -> Rat {
    if assign {
        ps.pos = 2
    }
    let v = p_expr(ps)
    if assign {
        if peek(ps) != "EOF" {
            fail("syntax")
        }
        return v
    }
    if peek(ps) == ":" {
        ps.pos += 1
        let tk = ps.toks[ps.pos]
        if tk.k != "NUM" or ("." in tk.t) {
            fail("syntax")
        }
        let r = parse_num(tk.t)
        if r.p > 100 {
            fail("syntax")
        }
        ps.places = int(r.p)
        ps.pos += 1
    }
    if peek(ps) != "EOF" {
        fail("syntax")
    }
    return v
}

fn fmt_rat(v: Rat) -> str {
    if v.q == 1 {
        return str(v.p)
    }
    return str(v.p) + "/" + str(v.q)
}

fn fmt_places(v: Rat, k: int) -> str {
    let scale = pow(big(10), k)
    let r = roundint(v.p * scale, v.q)
    let neg = r < 0
    let s = str(abs(r))
    let out = ""
    if k > 0 {
        while len(s) < k + 1 {
            s = "0" + s
        }
        out = s[0:len(s) - k] + "." + s[len(s) - k:]
    } else {
        out = s
    }
    if neg {
        return "-" + out
    }
    return out
}

fn run_line(line: str, env: {str: Rat}) -> str {
    let toks = tokenize(line)
    let assign = len(toks) >= 2 and toks[0].k == "VAR" and toks[1].k == "="
    let check = Parser(toks, 0, false, env, -1)
    parse_statement(check, assign)
    let ps = Parser(toks, 0, true, env, -1)
    let v = parse_statement(ps, assign)
    if assign {
        env[toks[0].t] = v
        return fmt_rat(v)
    }
    if ps.places >= 0 {
        return fmt_places(v, ps.places)
    }
    return fmt_rat(v)
}

fn handle_line(line: str, env: {str: Rat}) -> str {
    let res = ""
    try {
        res = run_line(line, env)
    } catch e {
        res = "ERROR " + e
    }
    return res
}

fn main() {
    let env: {str: Rat} = {}
    for line in read_lines() {
        let s = line.strip()
        if s == "" {
            continue
        }
        print(handle_line(s, env))
    }
}
```