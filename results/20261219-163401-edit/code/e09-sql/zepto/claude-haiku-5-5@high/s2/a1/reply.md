This adds `CASE` expressions as a new `ECase` expression variant, and `DISTINCT` inside aggregates as a flag on `EAgg`. Nothing else changes. I have not compiled or run it.

```zepto
struct Tok { kind: str, text: str }

struct CRef {
    qual: str
    name: str
    grpchk: bool
    scope: int
    src: int
    col: int
    tab: [[Val]]
}

enum Val { VNull, VInt(v: int), VStr(s: str) }

enum Expr {
    ELit(v: Val)
    ECol(r: CRef)
    ENeg(a: Expr)
    EArith(op: str, a: Expr, b: Expr)
    ECmp(op: str, a: Expr, b: Expr)
    EAnd(a: Expr, b: Expr)
    EOr(a: Expr, b: Expr)
    ENot(a: Expr)
    EIsNull(a: Expr, neg: bool)
    EIn(a: Expr, items: [Expr], neg: bool)
    EBetween(a: Expr, lo: Expr, hi: Expr, neg: bool)
    ELike(a: Expr, pat: Expr, neg: bool)
    EAgg(kind: str, arg: Expr, dist: bool)
    ECase(conds: [Expr], vals: [Expr], els: Expr)
}

struct Table { name: str, cols: [str], rows: [[Val]] }

struct Source { name: str, tname: str, tidx: int, left: bool, on: Expr }

struct Item { expr: Expr, name: str, alias: str, star: bool }

struct Key { expr: Expr, desc: bool }

struct Rec { out: [Val], keys: [Val] }

fn is_keyword(w: str) -> bool {
    let kws = {"SELECT", "DISTINCT", "FROM", "JOIN", "LEFT", "ON", "WHERE", "GROUP", "BY", "HAVING", "ORDER", "LIMIT", "OFFSET", "AS", "AND", "OR", "NOT", "IS", "NULL", "IN", "BETWEEN", "LIKE", "ASC", "DESC", "COUNT", "SUM", "MIN", "MAX", "CASE", "WHEN", "THEN", "ELSE", "END"}
    return w in kws
}

fn tokenize(s: str) -> [Tok] {
    let out: [Tok] = []
    let n = len(s)
    let i = 0
    while i < n {
        let c = s[i]
        if c == " " {
            i += 1
        } elif c.isdigit() {
            let j = i
            while j < n and s[j].isdigit() {
                j += 1
            }
            out.append(Tok("int", s[i:j]))
            i = j
        } elif c.isalpha() or c == "_" {
            let j = i
            while j < n and (s[j].isalnum() or s[j] == "_") {
                j += 1
            }
            let w = s[i:j]
            let up = w.upper()
            if is_keyword(up) {
                out.append(Tok("kw", up))
            } else {
                out.append(Tok("id", w))
            }
            i = j
        } elif c == "'" {
            let j = i + 1
            let buf = ""
            while j < n {
                if s[j] == "'" {
                    if j + 1 < n and s[j + 1] == "'" {
                        buf += "'"
                        j += 2
                    } else {
                        break
                    }
                } else {
                    buf += s[j]
                    j += 1
                }
            }
            out.append(Tok("str", buf))
            i = j + 1
        } else {
            let two = ""
            if i + 1 < n { two = s[i:i + 2] }
            if two == "<>" or two == "<=" or two == ">=" {
                out.append(Tok("sym", two))
                i += 2
            } else {
                out.append(Tok("sym", c))
                i += 1
            }
        }
    }
    out.append(Tok("eof", ""))
    return out
}

fn find_table(tables: [Table], name: str) -> int {
    for i in range(len(tables)) {
        if tables[i].name == name { return i }
    }
    return -1
}

fn col_index(cols: [str], name: str) -> int {
    for i in range(len(cols)) {
        if cols[i] == name { return i }
    }
    return -1
}

fn colname(e: Expr) -> str {
    return match e {
        ECol(r) => r.name
        _ => "?"
    }
}

struct Parser {
    toks: [Tok]
    tables: [Table]
    pos: int = 0
    distinct: bool = false
    items: [Item] = []
    sources: [Source] = []
    where_e: Expr? = none
    groupby: [CRef] = []
    having_e: Expr? = none
    keys: [Key] = []
    limit: int = -1
    offset: int = 0
    crefs: [CRef] = []
    chk: bool = false
    scope: int = -1
    in_agg: bool = false
    has_agg: bool = false
    has_group: bool = false
    has_having: bool = false
    grouped: bool = false

    fn peek(self) -> Tok {
        return self.toks[self.pos]
    }

    fn peek2(self) -> Tok {
        if self.pos + 1 < len(self.toks) { return self.toks[self.pos + 1] }
        return Tok("eof", "")
    }

    fn advance(self) -> Tok {
        let t = self.toks[self.pos]
        if self.pos < len(self.toks) - 1 { self.pos += 1 }
        return t
    }

    fn is_kw(self, kw: str) -> bool {
        let t = self.peek()
        return t.kind == "kw" and t.text == kw
    }

    fn is_sym(self, s: str) -> bool {
        let t = self.peek()
        return t.kind == "sym" and t.text == s
    }

    fn accept_kw(self, kw: str) -> bool {
        if self.is_kw(kw) {
            self.advance()
            return true
        }
        return false
    }

    fn accept_sym(self, s: str) -> bool {
        if self.is_sym(s) {
            self.advance()
            return true
        }
        return false
    }

    fn expect_kw(self, kw: str) {
        if not self.accept_kw(kw) { fail("syntax error") }
    }

    fn expect_sym(self, s: str) {
        if not self.accept_sym(s) { fail("syntax error") }
    }

    fn mk_cref(self, qual: str, name: str) -> CRef {
        let r = CRef(qual, name, self.chk and not self.in_agg, self.scope, -1, -1, [])
        self.crefs.append(r)
        return r
    }

    fn parse_cref(self) -> CRef {
        let a = self.advance().text
        if self.accept_sym(".") {
            let b = self.advance().text
            return self.mk_cref(a, b)
        }
        return self.mk_cref("", a)
    }

    fn parse_table_ref(self) -> (str, str) {
        let tn = self.advance().text
        let al = tn
        if self.accept_kw("AS") {
            al = self.advance().text
        } elif self.peek().kind == "id" {
            al = self.advance().text
        }
        return (tn, al)
    }

    fn parse_items(self) {
        self.chk = true
        self.scope = -1
        if self.accept_sym("*") {
            self.items.append(Item(ELit(VNull), "*", "", true))
            return
        }
        while true {
            let e = self.parse_expr()
            let als = ""
            if self.accept_kw("AS") { als = self.advance().text }
            let nm = colname(e)
            if als != "" { nm = als }
            self.items.append(Item(e, nm, als, false))
            if not self.accept_sym(",") { break }
        }
    }

    fn parse_query(self) {
        self.expect_kw("SELECT")
        if self.accept_kw("DISTINCT") { self.distinct = true }
        self.parse_items()
        self.expect_kw("FROM")
        let (tn, al) = self.parse_table_ref()
        self.sources.append(Source(al, tn, find_table(self.tables, tn), false, ELit(VNull)))
        while self.is_kw("JOIN") or self.is_kw("LEFT") {
            let left = self.accept_kw("LEFT")
            self.expect_kw("JOIN")
            let (tn2, al2) = self.parse_table_ref()
            self.expect_kw("ON")
            self.chk = false
            self.scope = len(self.sources) + 1
            let on = self.parse_expr()
            self.scope = -1
            self.sources.append(Source(al2, tn2, find_table(self.tables, tn2), left, on))
        }
        if self.accept_kw("WHERE") {
            self.chk = false
            self.scope = -1
            self.where_e = self.parse_expr()
        }
        if self.accept_kw("GROUP") {
            self.expect_kw("BY")
            self.has_group = true
            self.chk = false
            self.scope = -1
            while true {
                self.groupby.append(self.parse_cref())
                if not self.accept_sym(",") { break }
            }
        }
        if self.accept_kw("HAVING") {
            self.has_having = true
            self.chk = true
            self.scope = -1
            self.having_e = self.parse_expr()
        }
        if self.accept_kw("ORDER") {
            self.expect_kw("BY")
            self.chk = true
            self.scope = -1
            while true {
                self.keys.append(self.parse_key())
                if not self.accept_sym(",") { break }
            }
        }
        if self.accept_kw("LIMIT") {
            self.limit = parse_int(self.advance().text)!
            if self.accept_kw("OFFSET") { self.offset = parse_int(self.advance().text)! }
        }
    }

    fn has_alias(self, nm: str) -> bool {
        for it in self.items {
            if it.alias == nm { return true }
        }
        return false
    }

    fn alias_expr(self, nm: str) -> Expr {
        for it in self.items {
            if it.alias == nm { return it.expr }
        }
        return ELit(VNull)
    }

    fn parse_key(self) -> Key {
        let t = self.peek()
        let t2 = self.peek2()
        let alias_key = false
        if t.kind == "id" and not (t2.kind == "sym" and t2.text == ".") {
            if t2.kind == "eof" or (t2.kind == "sym" and t2.text == ",") or (t2.kind == "kw" and (t2.text == "ASC" or t2.text == "DESC" or t2.text == "LIMIT")) {
                alias_key = self.has_alias(t.text)
            }
        }
        let e: Expr = ELit(VNull)
        if alias_key {
            self.advance()
            e = self.alias_expr(t.text)
        } else {
            e = self.parse_expr()
        }
        let desc = false
        if self.accept_kw("DESC") {
            desc = true
        } else {
            self.accept_kw("ASC")
        }
        return Key(e, desc)
    }

    fn parse_expr(self) -> Expr {
        let e = self.parse_conj()
        while self.accept_kw("OR") {
            let r = self.parse_conj()
            e = EOr(e, r)
        }
        return e
    }

    fn parse_conj(self) -> Expr {
        let e = self.parse_neg()
        while self.accept_kw("AND") {
            let r = self.parse_neg()
            e = EAnd(e, r)
        }
        return e
    }

    fn parse_neg(self) -> Expr {
        if self.accept_kw("NOT") { return ENot(self.parse_neg()) }
        return self.parse_pred()
    }

    fn parse_pred(self) -> Expr {
        let a = self.parse_sum()
        let t = self.peek()
        if t.kind == "sym" and (t.text == "=" or t.text == "<>" or t.text == "<" or t.text == "<=" or t.text == ">" or t.text == ">=") {
            self.advance()
            let b = self.parse_sum()
            return ECmp(t.text, a, b)
        }
        if self.accept_kw("IS") {
            let neg = self.accept_kw("NOT")
            self.expect_kw("NULL")
            return EIsNull(a, neg)
        }
        let neg = false
        if self.is_kw("NOT") {
            self.advance()
            neg = true
        }
        if self.accept_kw("IN") {
            self.expect_sym("(")
            let its: [Expr] = [self.parse_sum()]
            while self.accept_sym(",") {
                its.append(self.parse_sum())
            }
            self.expect_sym(")")
            return EIn(a, its, neg)
        }
        if self.accept_kw("BETWEEN") {
            let lo = self.parse_sum()
            self.expect_kw("AND")
            let hi = self.parse_sum()
            return EBetween(a, lo, hi, neg)
        }
        if self.accept_kw("LIKE") {
            let p = self.parse_sum()
            return ELike(a, p, neg)
        }
        return a
    }

    fn parse_sum(self) -> Expr {
        let a = self.parse_product()
        while self.is_sym("+") or self.is_sym("-") {
            let op = self.advance().text
            let b = self.parse_product()
            a = EArith(op, a, b)
        }
        return a
    }

    fn parse_product(self) -> Expr {
        let a = self.parse_factor()
        while self.is_sym("*") {
            self.advance()
            let b = self.parse_factor()
            a = EArith("*", a, b)
        }
        return a
    }

    fn parse_factor(self) -> Expr {
        let t = self.peek()
        if t.kind == "sym" and t.text == "-" {
            self.advance()
            return ENeg(self.parse_factor())
        }
        if t.kind == "int" {
            self.advance()
            return ELit(VInt(parse_int(t.text)!))
        }
        if t.kind == "str" {
            self.advance()
            return ELit(VStr(t.text))
        }
        if t.kind == "kw" and t.text == "NULL" {
            self.advance()
            return ELit(VNull)
        }
        if t.kind == "sym" and t.text == "(" {
            self.advance()
            let e = self.parse_expr()
            self.expect_sym(")")
            return e
        }
        if t.kind == "id" { return ECol(self.parse_cref()) }
        if t.kind == "kw" and t.text == "CASE" {
            self.advance()
            let conds: [Expr] = []
            let vals: [Expr] = []
            while self.accept_kw("WHEN") {
                conds.append(self.parse_expr())
                self.expect_kw("THEN")
                vals.append(self.parse_sum())
            }
            let els: Expr = ELit(VNull)
            if self.accept_kw("ELSE") { els = self.parse_sum() }
            self.expect_kw("END")
            return ECase(conds, vals, els)
        }
        if t.kind == "kw" and (t.text == "COUNT" or t.text == "SUM" or t.text == "MIN" or t.text == "MAX") {
            self.advance()
            self.expect_sym("(")
            self.has_agg = true
            if t.text == "COUNT" and self.is_sym("*") {
                self.advance()
                self.expect_sym(")")
                return EAgg("COUNTSTAR", ELit(VNull), false)
            }
            let dist = self.accept_kw("DISTINCT")
            let saved = self.in_agg
            self.in_agg = true
            let arg = self.parse_expr()
            self.in_agg = saved
            self.expect_sym(")")
            return EAgg(t.text, arg, dist)
        }
        fail("syntax error")
        return ELit(VNull)
    }
}

fn bv(b: bool) -> Val {
    if b { return VInt(1) }
    return VInt(0)
}

fn truthy(v: Val) -> bool {
    return match v {
        VInt(x) => x != 0
        _ => false
    }
}

fn falsy(v: Val) -> bool {
    return match v {
        VInt(x) => x == 0
        _ => false
    }
}

fn isnull(v: Val) -> bool {
    return match v {
        VNull => true
        _ => false
    }
}

fn ival(v: Val) -> int {
    return match v {
        VInt(x) => x
        _ => 0
    }
}

fn sval(v: Val) -> str {
    return match v {
        VStr(s) => s
        _ => ""
    }
}

fn vkey(v: Val) -> (int, int, str) {
    return match v {
        VNull => (0, 0, "")
        VInt(x) => (1, x, "")
        VStr(s) => (2, 0, s)
    }
}

fn cmpv(a: Val, b: Val) -> int {
    let ka = vkey(a)
    let kb = vkey(b)
    if ka < kb { return -1 }
    if ka == kb { return 0 }
    return 1
}

fn not3(a: Val) -> Val {
    if isnull(a) { return VNull }
    return bv(not truthy(a))
}

fn and3(a: Val, b: Val) -> Val {
    if falsy(a) or falsy(b) { return VInt(0) }
    if isnull(a) or isnull(b) { return VNull }
    return VInt(1)
}

fn or3(a: Val, b: Val) -> Val {
    if truthy(a) or truthy(b) { return VInt(1) }
    if isnull(a) or isnull(b) { return VNull }
    return VInt(0)
}

fn cmp_op(op: str, a: Val, b: Val) -> Val {
    if isnull(a) or isnull(b) { return VNull }
    let c = cmpv(a, b)
    if op == "=" { return bv(c == 0) }
    if op == "<>" { return bv(c != 0) }
    if op == "<" { return bv(c < 0) }
    if op == "<=" { return bv(c <= 0) }
    if op == ">" { return bv(c > 0) }
    return bv(c >= 0)
}

fn arith(op: str, a: Val, b: Val) -> Val {
    if isnull(a) or isnull(b) { return VNull }
    let x = ival(a)
    let y = ival(b)
    if op == "+" { return VInt(x + y) }
    if op == "-" { return VInt(x - y) }
    return VInt(x * y)
}

fn neg_v(a: Val) -> Val {
    if isnull(a) { return VNull }
    return VInt(0 - ival(a))
}

fn isnull_v(v: Val, neg: bool) -> Val {
    let r = isnull(v)
    if neg { r = not r }
    return bv(r)
}

fn colval(r: CRef, row: [int]) -> Val {
    let ri = row[r.src]
    if ri < 0 { return VNull }
    return r.tab[ri][r.col]
}

fn like_match(s: str, p: str) -> bool {
    let i = 0
    let j = 0
    let star_j = -1
    let star_i = 0
    let n = len(s)
    let m = len(p)
    while i < n {
        if j < m and (p[j] == "_" or p[j] == s[i]) {
            i += 1
            j += 1
        } elif j < m and p[j] == "%" {
            star_j = j
            star_i = i
            j += 1
        } elif star_j >= 0 {
            j = star_j + 1
            star_i += 1
            i = star_i
        } else {
            return false
        }
    }
    while j < m and p[j] == "%" {
        j += 1
    }
    return j == m
}

fn in_v(a: Expr, items: [Expr], neg: bool, row: [int], grp: [[int]]) -> Val {
    let av = ev(a, row, grp)
    let res: Val = VInt(0)
    for it in items {
        res = or3(res, cmp_op("=", av, ev(it, row, grp)))
    }
    if neg { return not3(res) }
    return res
}

fn between_v(a: Expr, lo: Expr, hi: Expr, neg: bool, row: [int], grp: [[int]]) -> Val {
    let av = ev(a, row, grp)
    let r = and3(cmp_op(">=", av, ev(lo, row, grp)), cmp_op("<=", av, ev(hi, row, grp)))
    if neg { return not3(r) }
    return r
}

fn like_v(a: Expr, pat: Expr, neg: bool, row: [int], grp: [[int]]) -> Val {
    let av = ev(a, row, grp)
    let pv = ev(pat, row, grp)
    if isnull(av) or isnull(pv) { return VNull }
    let m = like_match(sval(av), sval(pv))
    if neg { return bv(not m) }
    return bv(m)
}

fn case_v(conds: [Expr], vals: [Expr], els: Expr, row: [int], grp: [[int]]) -> Val {
    for i in range(len(conds)) {
        if truthy(ev(conds[i], row, grp)) { return ev(vals[i], row, grp) }
    }
    return ev(els, row, grp)
}

fn agg_v(kind: str, a: Expr, dist: bool, grp: [[int]]) -> Val {
    if kind == "COUNTSTAR" { return VInt(len(grp)) }
    let cnt = 0
    let total = 0
    let best: Val = VNull
    let seen: {str: bool} = {}
    for r in grp {
        let v = ev(a, r, [])
        if not isnull(v) {
            if dist {
                let k = enc(v)
                if k in seen { continue }
                seen[k] = true
            }
            cnt += 1
            total += ival(v)
            if isnull(best) {
                best = v
            } elif kind == "MIN" and cmpv(v, best) < 0 {
                best = v
            } elif kind == "MAX" and cmpv(v, best) > 0 {
                best = v
            }
        }
    }
    if kind == "COUNT" { return VInt(cnt) }
    if kind == "SUM" {
        if cnt == 0 { return VNull }
        return VInt(total)
    }
    return best
}

fn ev(e: Expr, row: [int], grp: [[int]]) -> Val {
    return match e {
        ELit(v) => v
        ECol(r) => colval(r, row)
        ENeg(a) => neg_v(ev(a, row, grp))
        EArith(op, a, b) => arith(op, ev(a, row, grp), ev(b, row, grp))
        ECmp(op, a, b) => cmp_op(op, ev(a, row, grp), ev(b, row, grp))
        EAnd(a, b) => and3(ev(a, row, grp), ev(b, row, grp))
        EOr(a, b) => or3(ev(a, row, grp), ev(b, row, grp))
        ENot(a) => not3(ev(a, row, grp))
        EIsNull(a, neg) => isnull_v(ev(a, row, grp), neg)
        EIn(a, items, neg) => in_v(a, items, neg, row, grp)
        EBetween(a, lo, hi, neg) => between_v(a, lo, hi, neg, row, grp)
        ELike(a, pat, neg) => like_v(a, pat, neg, row, grp)
        EAgg(kind, a, dist) => agg_v(kind, a, dist, grp)
        ECase(conds, vals, els) => case_v(conds, vals, els, row, grp)
    }
}

fn enc(v: Val) -> str {
    return match v {
        VNull => "n"
        VInt(x) => "i" + str(x) + ";"
        VStr(s) => "s" + str(len(s)) + ":" + s
    }
}

fn vstr(v: Val) -> str {
    return match v {
        VNull => "NULL"
        VInt(x) => str(x)
        VStr(s) => s
    }
}

fn cmp_rec(a: Rec, b: Rec, descs: [bool]) -> int {
    for i in range(len(descs)) {
        let c = cmpv(a.keys[i], b.keys[i])
        if descs[i] { c = -c }
        if c != 0 { return c }
    }
    return 0
}

fn merge_sort(xs: [Rec], descs: [bool]) -> [Rec] {
    let n = len(xs)
    if n <= 1 { return xs }
    let mid = n // 2
    let left = merge_sort(xs[0:mid], descs)
    let right = merge_sort(xs[mid:n], descs)
    let out: [Rec] = []
    let i = 0
    let j = 0
    while i < len(left) and j < len(right) {
        if cmp_rec(right[j], left[i], descs) < 0 {
            out.append(right[j])
            j += 1
        } else {
            out.append(left[i])
            i += 1
        }
    }
    while i < len(left) {
        out.append(left[i])
        i += 1
    }
    while j < len(right) {
        out.append(right[j])
        j += 1
    }
    return out
}

fn check_query(p: Parser) -> str {
    for s in p.sources {
        if s.tidx < 0 { return "error: unknown table " + s.tname }
    }
    for c in p.crefs {
        let known = len(p.sources)
        if c.scope >= 0 { known = c.scope }
        if c.qual != "" {
            let sidx = -1
            for i in range(known) {
                if p.sources[i].name == c.qual { sidx = i }
            }
            if sidx < 0 { return "error: unknown column " + c.qual + "." + c.name }
            let ci = col_index(p.tables[p.sources[sidx].tidx].cols, c.name)
            if ci < 0 { return "error: unknown column " + c.qual + "." + c.name }
            c.src = sidx
            c.col = ci
        } else {
            let cnt = 0
            let fs = -1
            let fc = -1
            for i in range(known) {
                let ci = col_index(p.tables[p.sources[i].tidx].cols, c.name)
                if ci >= 0 {
                    cnt += 1
                    fs = i
                    fc = ci
                }
            }
            if cnt == 0 { return "error: unknown column " + c.name }
            if cnt > 1 { return "error: ambiguous column " + c.name }
            c.src = fs
            c.col = fc
        }
        c.tab = p.tables[p.sources[c.src].tidx].rows
    }
    p.grouped = p.has_group or p.has_having or p.has_agg
    if p.grouped {
        for c in p.crefs {
            if c.grpchk {
                let ok = false
                for g in p.groupby {
                    if g.src == c.src and g.col == c.col { ok = true }
                }
                if not ok {
                    let nm = c.name
                    if c.qual != "" { nm = c.qual + "." + c.name }
                    return "error: column " + nm + " is not grouped"
                }
            }
        }
    }
    return ""
}

fn execute(p: Parser) {
    let nsrc = len(p.sources)
    let rows: [[int]] = []
    let n0 = len(p.tables[p.sources[0].tidx].rows)
    for i in range(n0) {
        rows.append([i])
    }
    for k in range(1, nsrc) {
        let src = p.sources[k]
        let m = len(p.tables[src.tidx].rows)
        let nrows: [[int]] = []
        for r in rows {
            let matched = false
            for j in range(m) {
                let nr = r + [j]
                if truthy(ev(src.on, nr, [])) {
                    nrows.append(nr)
                    matched = true
                }
            }
            if not matched and src.left { nrows.append(r + [-1]) }
        }
        rows = nrows
    }

    if p.where_e != none {
        let w = p.where_e!
        let kept: [[int]] = []
        for r in rows {
            if truthy(ev(w, r, [])) { kept.append(r) }
        }
        rows = kept
    }

    let groups: [[[int]]] = []
    if p.grouped {
        if len(p.groupby) > 0 {
            let index: {str: int} = {}
            for r in rows {
                let key = ""
                for g in p.groupby {
                    key += enc(colval(g, r))
                }
                if key in index {
                    groups[index[key]].append(r)
                } else {
                    index[key] = len(groups)
                    groups.append([r])
                }
            }
        } else {
            groups.append(rows)
        }
    } else {
        for r in rows {
            groups.append([r])
        }
    }

    let dummy: [int] = []
    for q in range(nsrc) {
        dummy.append(-1)
    }

    let proj: [Expr] = []
    let names: [str] = []
    for it in p.items {
        if it.star {
            for s in range(nsrc) {
                let tb = p.tables[p.sources[s].tidx]
                for c in range(len(tb.cols)) {
                    proj.append(ECol(CRef("", tb.cols[c], false, -1, s, c, tb.rows)))
                    names.append(tb.cols[c])
                }
            }
        } else {
            proj.append(it.expr)
            names.append(it.name)
        }
    }

    let descs: [bool] = [k.desc for k in p.keys]
    let recs: [Rec] = []
    for g in groups {
        let rep = dummy
        if len(g) > 0 { rep = g[0] }
        if p.having_e != none {
            if not truthy(ev(p.having_e!, rep, g)) { continue }
        }
        let outv: [Val] = []
        for e in proj {
            outv.append(ev(e, rep, g))
        }
        let keyv: [Val] = []
        for k in p.keys {
            keyv.append(ev(k.expr, rep, g))
        }
        recs.append(Rec(outv, keyv))
    }

    if p.distinct {
        let seen: {str: bool} = {}
        let uniq: [Rec] = []
        for rc in recs {
            let k = ""
            for v in rc.out {
                k += enc(v)
            }
            if k not in seen {
                seen[k] = true
                uniq.append(rc)
            }
        }
        recs = uniq
    }

    if len(p.keys) > 0 { recs = merge_sort(recs, descs) }

    let total = len(recs)
    let s0 = min(p.offset, total)
    let e0 = total
    if p.limit >= 0 { e0 = min(s0 + p.limit, total) }
    print("|".join(names))
    for i in range(s0, e0) {
        let parts: [str] = []
        for v in recs[i].out {
            parts.append(vstr(v))
        }
        print("|".join(parts))
    }
    print("(" + str(e0 - s0) + " rows)")
}

fn main() {
    let lines = read_lines()
    let tables: [Table] = []
    let idx = 0
    while idx < len(lines) and lines[idx].startswith("table ") {
        let hp = lines[idx].split(" ")
        let tname = hp[1]
        let nrows = parse_int(hp[2])!
        idx += 1
        let cspec = lines[idx].split(" ")
        idx += 1
        let cols: [str] = []
        let types: [str] = []
        for cs in cspec {
            let pp = cs.split(":")
            cols.append(pp[0])
            types.append(pp[1])
        }
        let rows: [[Val]] = []
        for k in range(nrows) {
            let vals = lines[idx].split("|")
            idx += 1
            let row: [Val] = []
            for c in range(len(cols)) {
                let v = vals[c]
                if v == "" {
                    row.append(VNull)
                } elif types[c] == "int" {
                    row.append(VInt(parse_int(v)!))
                } else {
                    row.append(VStr(v))
                }
            }
            rows.append(row)
        }
        tables.append(Table(tname, cols, rows))
    }

    let qn = 0
    while idx < len(lines) {
        let line = lines[idx].strip()
        idx += 1
        if line == "" { continue }
        qn += 1
        print("query " + str(qn))
        let p = Parser(tokenize(line), tables)
        p.parse_query()
        let err = check_query(p)
        if err != "" {
            print(err)
        } else {
            execute(p)
        }
    }
}
```