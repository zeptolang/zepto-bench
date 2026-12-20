```go
package main

import (
	"bufio"
	"fmt"
	"io"
	"os"
	"sort"
	"strconv"
	"strings"
)

const (
	kNull = iota
	kInt
	kText
	kBool
)

type Value struct {
	k int
	i int64
	s string
	b bool
}

var nullV = Value{k: kNull}

type Col struct {
	name  string
	isInt bool
}

type Table struct {
	name string
	cols []Col
	rows [][]Value
}

var tables = map[string]*Table{}

func parseVal(s string, isInt bool) Value {
	if s == "" {
		return nullV
	}
	if isInt {
		n, err := strconv.ParseInt(s, 10, 64)
		if err != nil {
			return nullV
		}
		return Value{k: kInt, i: n}
	}
	return Value{k: kText, s: s}
}

const (
	tEOF = iota
	tName
	tKw
	tInt
	tStr
	tOp
)

type Token struct {
	k int
	s string
	n int64
}

var keywords = map[string]bool{
	"select": true, "distinct": true, "from": true, "join": true, "left": true, "on": true,
	"where": true, "group": true, "by": true, "having": true, "order": true, "limit": true,
	"offset": true, "as": true, "asc": true, "desc": true, "and": true, "or": true, "not": true,
	"is": true, "null": true, "in": true, "between": true, "like": true, "count": true,
	"sum": true, "min": true, "max": true,
	"case": true, "when": true, "then": true, "else": true, "end": true,
}

func isAlpha(c byte) bool { return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') }
func isDigit(c byte) bool { return c >= '0' && c <= '9' }

func tokenize(line string) []Token {
	var toks []Token
	n := len(line)
	i := 0
	for i < n {
		c := line[i]
		if c == ' ' || c == '\t' {
			i++
			continue
		}
		if isAlpha(c) {
			j := i
			for j < n && (isAlpha(line[j]) || isDigit(line[j]) || line[j] == '_') {
				j++
			}
			w := line[i:j]
			lw := strings.ToLower(w)
			if keywords[lw] {
				toks = append(toks, Token{k: tKw, s: lw})
			} else {
				toks = append(toks, Token{k: tName, s: w})
			}
			i = j
			continue
		}
		if isDigit(c) {
			j := i
			for j < n && isDigit(line[j]) {
				j++
			}
			v, _ := strconv.ParseInt(line[i:j], 10, 64)
			toks = append(toks, Token{k: tInt, n: v})
			i = j
			continue
		}
		if c == '\'' {
			var sb strings.Builder
			j := i + 1
			for j < n {
				if line[j] == '\'' {
					if j+1 < n && line[j+1] == '\'' {
						sb.WriteByte('\'')
						j += 2
						continue
					}
					break
				}
				sb.WriteByte(line[j])
				j++
			}
			toks = append(toks, Token{k: tStr, s: sb.String()})
			i = j + 1
			continue
		}
		if i+1 < n {
			two := line[i : i+2]
			if two == "<>" || two == "<=" || two == ">=" {
				toks = append(toks, Token{k: tOp, s: two})
				i += 2
				continue
			}
		}
		toks = append(toks, Token{k: tOp, s: string(c)})
		i++
	}
	toks = append(toks, Token{k: tEOF})
	return toks
}

const (
	opLit = iota
	opCol
	opNeg
	opAdd
	opSub
	opMul
	opEq
	opNe
	opLt
	opLe
	opGt
	opGe
	opAnd
	opOr
	opNot
	opIsNull
	opIn
	opBetween
	opLike
	opAgg
	opCase
)

const (
	agCountStar = iota
	agCount
	agSum
	agMin
	agMax
)

const (
	cItems = iota
	cWhere
	cOn
	cGroup
	cHaving
	cOrder
)

type Expr struct {
	op      int
	args    []*Expr
	lit     Value
	gi      int
	agg     int
	neg     bool
	name    string
	hasElse bool
	dist    bool
}

type colRef struct {
	node   *Expr
	qual   string
	name   string
	scopeL int
	clause int
	inAgg  bool
}

type Source struct {
	name  string
	tname string
	table *Table
	off   int
	left  bool
	on    *Expr
}

type Item struct {
	e    *Expr
	name string
}

type Key struct {
	e    *Expr
	desc bool
}

type Query struct {
	distinct bool
	star     bool
	items    []Item
	srcs     []Source
	where    *Expr
	groupBy  []*Expr
	having   *Expr
	keys     []Key
	hasLimit bool
	limit    int64
	offset   int64
	grouped  bool
	refs     []*colRef
}

type parser struct {
	toks     []Token
	p        int
	clause   int
	scopeL   int
	inAgg    int
	refs     []*colRef
	hasAgg   bool
	hasGroup bool
	srcs     []Source
	asNames  map[string]*Expr
}

func (p *parser) cur() Token { return p.toks[p.p] }

func (p *parser) peek1() Token {
	if p.p+1 < len(p.toks) {
		return p.toks[p.p+1]
	}
	return Token{k: tEOF}
}

func (p *parser) adv() {
	if p.toks[p.p].k != tEOF {
		p.p++
	}
}

func (p *parser) isKw(s string) bool {
	t := p.cur()
	return t.k == tKw && t.s == s
}

func (p *parser) isOp(s string) bool {
	t := p.cur()
	return t.k == tOp && t.s == s
}

func (p *parser) expectKw(s string) {
	if !p.isKw(s) {
		panic("syntax")
	}
	p.adv()
}

func (p *parser) expectOp(s string) {
	if !p.isOp(s) {
		panic("syntax")
	}
	p.adv()
}

func (p *parser) expectName() string {
	t := p.cur()
	if t.k != tName {
		panic("syntax")
	}
	p.adv()
	return t.s
}

func (p *parser) expectInt() int64 {
	t := p.cur()
	if t.k != tInt {
		panic("syntax")
	}
	p.adv()
	return t.n
}

var cmpOps = map[string]int{"=": opEq, "<>": opNe, "<": opLt, "<=": opLe, ">": opGt, ">=": opGe}

func (p *parser) parseExpr() *Expr {
	e := p.parseConj()
	for p.isKw("or") {
		p.adv()
		r := p.parseConj()
		e = &Expr{op: opOr, args: []*Expr{e, r}}
	}
	return e
}

func (p *parser) parseConj() *Expr {
	e := p.parseNeg()
	for p.isKw("and") {
		p.adv()
		r := p.parseNeg()
		e = &Expr{op: opAnd, args: []*Expr{e, r}}
	}
	return e
}

func (p *parser) parseNeg() *Expr {
	if p.isKw("not") {
		p.adv()
		return &Expr{op: opNot, args: []*Expr{p.parseNeg()}}
	}
	return p.parsePred()
}

func (p *parser) parsePred() *Expr {
	a := p.parseSum()
	t := p.cur()
	if t.k == tOp {
		if op, ok := cmpOps[t.s]; ok {
			p.adv()
			b := p.parseSum()
			return &Expr{op: op, args: []*Expr{a, b}}
		}
	}
	if p.isKw("is") {
		p.adv()
		neg := false
		if p.isKw("not") {
			p.adv()
			neg = true
		}
		p.expectKw("null")
		return &Expr{op: opIsNull, args: []*Expr{a}, neg: neg}
	}
	neg := false
	if p.isKw("not") {
		p.adv()
		neg = true
	}
	var r *Expr
	switch {
	case p.isKw("in"):
		p.adv()
		p.expectOp("(")
		args := []*Expr{a}
		for {
			args = append(args, p.parseSum())
			if p.isOp(",") {
				p.adv()
				continue
			}
			break
		}
		p.expectOp(")")
		r = &Expr{op: opIn, args: args}
	case p.isKw("between"):
		p.adv()
		lo := p.parseSum()
		p.expectKw("and")
		hi := p.parseSum()
		r = &Expr{op: opBetween, args: []*Expr{a, lo, hi}}
	case p.isKw("like"):
		p.adv()
		pat := p.parseSum()
		r = &Expr{op: opLike, args: []*Expr{a, pat}}
	default:
		return a
	}
	if neg {
		r = &Expr{op: opNot, args: []*Expr{r}}
	}
	return r
}

func (p *parser) parseSum() *Expr {
	e := p.parseProduct()
	for p.isOp("+") || p.isOp("-") {
		op := opAdd
		if p.cur().s == "-" {
			op = opSub
		}
		p.adv()
		r := p.parseProduct()
		e = &Expr{op: op, args: []*Expr{e, r}}
	}
	return e
}

func (p *parser) parseProduct() *Expr {
	e := p.parseFactor()
	for p.isOp("*") {
		p.adv()
		r := p.parseFactor()
		e = &Expr{op: opMul, args: []*Expr{e, r}}
	}
	return e
}

func (p *parser) parseAgg() *Expr {
	t := p.cur()
	p.adv()
	p.expectOp("(")
	p.hasAgg = true
	if t.s == "count" && p.isOp("*") {
		p.adv()
		p.expectOp(")")
		return &Expr{op: opAgg, agg: agCountStar}
	}
	dist := false
	if p.isKw("distinct") {
		p.adv()
		dist = true
	}
	p.inAgg++
	arg := p.parseExpr()
	p.inAgg--
	p.expectOp(")")
	kind := agCount
	switch t.s {
	case "sum":
		kind = agSum
	case "min":
		kind = agMin
	case "max":
		kind = agMax
	}
	return &Expr{op: opAgg, agg: kind, args: []*Expr{arg}, dist: dist}
}

func (p *parser) parseCase() *Expr {
	p.adv() // case
	e := &Expr{op: opCase}
	for p.isKw("when") {
		p.adv()
		c := p.parseExpr()
		p.expectKw("then")
		v := p.parseSum()
		e.args = append(e.args, c, v)
	}
	if len(e.args) == 0 {
		panic("syntax")
	}
	if p.isKw("else") {
		p.adv()
		e.args = append(e.args, p.parseSum())
		e.hasElse = true
	}
	p.expectKw("end")
	return e
}

func (p *parser) parseFactor() *Expr {
	t := p.cur()
	switch t.k {
	case tOp:
		if t.s == "-" {
			p.adv()
			return &Expr{op: opNeg, args: []*Expr{p.parseFactor()}}
		}
		if t.s == "(" {
			p.adv()
			e := p.parseExpr()
			p.expectOp(")")
			return e
		}
	case tInt:
		p.adv()
		return &Expr{op: opLit, lit: Value{k: kInt, i: t.n}}
	case tStr:
		p.adv()
		return &Expr{op: opLit, lit: Value{k: kText, s: t.s}}
	case tKw:
		if t.s == "null" {
			p.adv()
			return &Expr{op: opLit, lit: nullV}
		}
		if t.s == "count" || t.s == "sum" || t.s == "min" || t.s == "max" {
			return p.parseAgg()
		}
		if t.s == "case" {
			return p.parseCase()
		}
	case tName:
		p.adv()
		e := &Expr{op: opCol}
		r := &colRef{node: e, scopeL: p.scopeL, clause: p.clause, inAgg: p.inAgg > 0}
		if p.isOp(".") {
			p.adv()
			r.qual = t.s
			r.name = p.expectName()
		} else {
			r.name = t.s
		}
		e.name = r.name
		p.refs = append(p.refs, r)
		return e
	}
	panic("syntax")
}

func (p *parser) parseSource() Source {
	tn := p.expectName()
	s := Source{name: tn, tname: tn}
	if p.isKw("as") {
		p.adv()
		s.name = p.expectName()
	} else if p.cur().k == tName {
		s.name = p.expectName()
	}
	return s
}

func parseQuery(toks []Token) *Query {
	p := &parser{toks: toks, scopeL: -1, asNames: map[string]*Expr{}}
	q := &Query{}
	p.clause = cItems
	p.expectKw("select")
	if p.isKw("distinct") {
		q.distinct = true
		p.adv()
	}
	if p.isOp("*") {
		q.star = true
		p.adv()
	} else {
		for {
			e := p.parseExpr()
			it := Item{e: e}
			if p.isKw("as") {
				p.adv()
				it.name = p.expectName()
				p.asNames[it.name] = e
			} else if e.op == opCol {
				it.name = e.name
			} else {
				it.name = "?"
			}
			q.items = append(q.items, it)
			if p.isOp(",") {
				p.adv()
				continue
			}
			break
		}
	}
	p.expectKw("from")
	p.srcs = append(p.srcs, p.parseSource())
	for p.isKw("left") || p.isKw("join") {
		left := false
		if p.isKw("left") {
			left = true
			p.adv()
		}
		p.expectKw("join")
		s := p.parseSource()
		s.left = left
		p.srcs = append(p.srcs, s)
		idx := len(p.srcs) - 1
		p.expectKw("on")
		p.clause = cOn
		p.scopeL = len(p.srcs)
		on := p.parseExpr()
		p.srcs[idx].on = on
		p.scopeL = -1
	}
	if p.isKw("where") {
		p.adv()
		p.clause = cWhere
		p.scopeL = -1
		q.where = p.parseExpr()
	}
	if p.isKw("group") {
		p.adv()
		p.expectKw("by")
		p.clause = cGroup
		p.scopeL = -1
		for {
			q.groupBy = append(q.groupBy, p.parseFactor())
			if p.isOp(",") {
				p.adv()
				continue
			}
			break
		}
		p.hasGroup = true
	}
	if p.isKw("having") {
		p.adv()
		p.clause = cHaving
		p.scopeL = -1
		q.having = p.parseExpr()
	}
	if p.isKw("order") {
		p.adv()
		p.expectKw("by")
		p.clause = cOrder
		p.scopeL = -1
		for {
			var k Key
			t := p.cur()
			nt := p.peek1()
			bare := t.k == tName && (nt.k == tEOF || (nt.k == tOp && nt.s == ",") ||
				(nt.k == tKw && (nt.s == "asc" || nt.s == "desc" || nt.s == "limit")))
			if bare {
				if e, ok := p.asNames[t.s]; ok {
					k.e = e
					p.adv()
				}
			}
			if k.e == nil {
				k.e = p.parseExpr()
			}
			if p.isKw("asc") {
				p.adv()
			} else if p.isKw("desc") {
				k.desc = true
				p.adv()
			}
			q.keys = append(q.keys, k)
			if p.isOp(",") {
				p.adv()
				continue
			}
			break
		}
	}
	if p.isKw("limit") {
		p.adv()
		q.hasLimit = true
		q.limit = p.expectInt()
		if p.isKw("offset") {
			p.adv()
			q.offset = p.expectInt()
		}
	}
	q.srcs = p.srcs
	q.refs = p.refs
	q.grouped = p.hasGroup || q.having != nil || p.hasAgg
	return q
}

func colIndex(t *Table, name string) int {
	for i, c := range t.cols {
		if c.name == name {
			return i
		}
	}
	return -1
}

func refLabel(r *colRef) string {
	if r.qual != "" {
		return r.qual + "." + r.name
	}
	return r.name
}

func resolve(r *colRef, srcs []Source) (int, string) {
	L := r.scopeL
	if L < 0 || L > len(srcs) {
		L = len(srcs)
	}
	label := refLabel(r)
	if r.qual != "" {
		for i := 0; i < L; i++ {
			if srcs[i].name == r.qual {
				j := colIndex(srcs[i].table, r.name)
				if j < 0 {
					return 0, "error: unknown column " + label
				}
				return srcs[i].off + j, ""
			}
		}
		return 0, "error: unknown column " + label
	}
	found, cnt := 0, 0
	for i := 0; i < L; i++ {
		j := colIndex(srcs[i].table, r.name)
		if j >= 0 {
			cnt++
			found = srcs[i].off + j
		}
	}
	if cnt == 0 {
		return 0, "error: unknown column " + label
	}
	if cnt > 1 {
		return 0, "error: ambiguous column " + label
	}
	return found, ""
}

func check(q *Query) string {
	for i := range q.srcs {
		t, ok := tables[q.srcs[i].tname]
		if !ok {
			return "error: unknown table " + q.srcs[i].tname
		}
		q.srcs[i].table = t
	}
	off := 0
	for i := range q.srcs {
		q.srcs[i].off = off
		off += len(q.srcs[i].table.cols)
	}
	for _, r := range q.refs {
		gi, err := resolve(r, q.srcs)
		if err != "" {
			return err
		}
		r.node.gi = gi
	}
	if q.grouped {
		gset := map[int]bool{}
		for _, g := range q.groupBy {
			gset[g.gi] = true
		}
		for _, r := range q.refs {
			if r.inAgg {
				continue
			}
			if r.clause == cItems || r.clause == cHaving || r.clause == cOrder {
				if !gset[r.node.gi] {
					return "error: column " + refLabel(r) + " is not grouped"
				}
			}
		}
	}
	return ""
}

type Ctx struct {
	row []Value
	grp [][]Value
}

func truth(v Value) bool { return v.k == kBool && v.b }

func and3(a, b Value) Value {
	if (a.k == kBool && !a.b) || (b.k == kBool && !b.b) {
		return Value{k: kBool, b: false}
	}
	if a.k == kNull || b.k == kNull {
		return nullV
	}
	return Value{k: kBool, b: true}
}

func or3(a, b Value) Value {
	if (a.k == kBool && a.b) || (b.k == kBool && b.b) {
		return Value{k: kBool, b: true}
	}
	if a.k == kNull || b.k == kNull {
		return nullV
	}
	return Value{k: kBool, b: false}
}

func compareVal(a, b Value) int {
	if a.k == kInt {
		if a.i < b.i {
			return -1
		}
		if a.i > b.i {
			return 1
		}
		return 0
	}
	if a.k == kText {
		return strings.Compare(a.s, b.s)
	}
	return 0
}

func cmpOrder(a, b Value) int {
	if a.k == kNull && b.k == kNull {
		return 0
	}
	if a.k == kNull {
		return -1
	}
	if b.k == kNull {
		return 1
	}
	return compareVal(a, b)
}

func cmpOp(op int, a, b Value) Value {
	if a.k == kNull || b.k == kNull {
		return nullV
	}
	c := compareVal(a, b)
	var r bool
	switch op {
	case opEq:
		r = c == 0
	case opNe:
		r = c != 0
	case opLt:
		r = c < 0
	case opLe:
		r = c <= 0
	case opGt:
		r = c > 0
	case opGe:
		r = c >= 0
	}
	return Value{k: kBool, b: r}
}

func likeMatch(s, p string) bool {
	si, pi := 0, 0
	star := -1
	mark := 0
	for si < len(s) {
		if pi < len(p) && p[pi] == '%' {
			star = pi
			mark = si
			pi++
		} else if pi < len(p) && (p[pi] == '_' || p[pi] == s[si]) {
			si++
			pi++
		} else if star >= 0 {
			pi = star + 1
			mark++
			si = mark
		} else {
			return false
		}
	}
	for pi < len(p) && p[pi] == '%' {
		pi++
	}
	return pi == len(p)
}

func eval(e *Expr, c *Ctx) Value {
	switch e.op {
	case opLit:
		return e.lit
	case opCol:
		if c.row == nil {
			return nullV
		}
		return c.row[e.gi]
	case opNeg:
		v := eval(e.args[0], c)
		if v.k == kNull {
			return nullV
		}
		return Value{k: kInt, i: -v.i}
	case opAdd, opSub, opMul:
		a := eval(e.args[0], c)
		b := eval(e.args[1], c)
		if a.k == kNull || b.k == kNull {
			return nullV
		}
		var r int64
		switch e.op {
		case opAdd:
			r = a.i + b.i
		case opSub:
			r = a.i - b.i
		default:
			r = a.i * b.i
		}
		return Value{k: kInt, i: r}
	case opEq, opNe, opLt, opLe, opGt, opGe:
		return cmpOp(e.op, eval(e.args[0], c), eval(e.args[1], c))
	case opAnd:
		return and3(eval(e.args[0], c), eval(e.args[1], c))
	case opOr:
		return or3(eval(e.args[0], c), eval(e.args[1], c))
	case opNot:
		v := eval(e.args[0], c)
		if v.k == kNull {
			return nullV
		}
		return Value{k: kBool, b: !v.b}
	case opIsNull:
		v := eval(e.args[0], c)
		r := v.k == kNull
		if e.neg {
			r = !r
		}
		return Value{k: kBool, b: r}
	case opIn:
		a := eval(e.args[0], c)
		res := Value{k: kBool, b: false}
		for _, x := range e.args[1:] {
			res = or3(res, cmpOp(opEq, a, eval(x, c)))
		}
		return res
	case opBetween:
		a := eval(e.args[0], c)
		lo := eval(e.args[1], c)
		hi := eval(e.args[2], c)
		return and3(cmpOp(opGe, a, lo), cmpOp(opLe, a, hi))
	case opLike:
		a := eval(e.args[0], c)
		p := eval(e.args[1], c)
		if a.k == kNull || p.k == kNull {
			return nullV
		}
		return Value{k: kBool, b: likeMatch(a.s, p.s)}
	case opCase:
		for i := 0; i+1 < len(e.args); i += 2 {
			if truth(eval(e.args[i], c)) {
				return eval(e.args[i+1], c)
			}
		}
		if e.hasElse {
			return eval(e.args[len(e.args)-1], c)
		}
		return nullV
	case opAgg:
		if e.agg == agCountStar {
			return Value{k: kInt, i: int64(len(c.grp))}
		}
		var cnt, sum int64
		best := nullV
		ctx := Ctx{}
		var seen map[string]bool
		if e.dist {
			seen = map[string]bool{}
		}
		for _, r := range c.grp {
			ctx.row = r
			v := eval(e.args[0], &ctx)
			if v.k == kNull {
				continue
			}
			if e.dist {
				k := string(encVal(nil, v))
				if seen[k] {
					continue
				}
				seen[k] = true
			}
			cnt++
			switch e.agg {
			case agSum:
				sum += v.i
			case agMin:
				if best.k == kNull || compareVal(v, best) < 0 {
					best = v
				}
			case agMax:
				if best.k == kNull || compareVal(v, best) > 0 {
					best = v
				}
			}
		}
		switch e.agg {
		case agCount:
			return Value{k: kInt, i: cnt}
		case agSum:
			if cnt == 0 {
				return nullV
			}
			return Value{k: kInt, i: sum}
		default:
			return best
		}
	}
	return nullV
}

func encVal(b []byte, v Value) []byte {
	switch v.k {
	case kNull:
		return append(b, 'N')
	case kInt:
		b = append(b, 'I')
		u := uint64(v.i)
		for i := 0; i < 8; i++ {
			b = append(b, byte(u>>(8*uint(i))))
		}
		return b
	case kText:
		b = append(b, 'S')
		l := len(v.s)
		b = append(b, byte(l), byte(l>>8), byte(l>>16), byte(l>>24))
		return append(b, v.s...)
	case kBool:
		if v.b {
			return append(b, 'T')
		}
		return append(b, 'F')
	}
	return b
}

func fmtVal(v Value) string {
	switch v.k {
	case kInt:
		return strconv.FormatInt(v.i, 10)
	case kText:
		return v.s
	case kBool:
		if v.b {
			return "true"
		}
		return "false"
	}
	return "NULL"
}

type Group struct {
	rep  []Value
	rows [][]Value
}

type OutRow struct {
	vals []Value
	keys []Value
}

func run(q *Query, w *bufio.Writer) {
	first := q.srcs[0].table
	rows := make([][]Value, len(first.rows))
	copy(rows, first.rows)
	for k := 1; k < len(q.srcs); k++ {
		s := &q.srcs[k]
		nc := len(s.table.cols)
		var nr [][]Value
		for _, r := range rows {
			matched := false
			for _, sr := range s.table.rows {
				cand := make([]Value, len(r)+nc)
				copy(cand, r)
				copy(cand[len(r):], sr)
				if truth(eval(s.on, &Ctx{row: cand})) {
					nr = append(nr, cand)
					matched = true
				}
			}
			if !matched && s.left {
				cand := make([]Value, len(r)+nc)
				copy(cand, r)
				nr = append(nr, cand)
			}
		}
		rows = nr
	}
	if q.where != nil {
		var f [][]Value
		for _, r := range rows {
			if truth(eval(q.where, &Ctx{row: r})) {
				f = append(f, r)
			}
		}
		rows = f
	}

	var groups []Group
	if q.grouped {
		if len(q.groupBy) > 0 {
			idx := map[string]int{}
			for _, r := range rows {
				var kb []byte
				for _, g := range q.groupBy {
					kb = encVal(kb, r[g.gi])
				}
				key := string(kb)
				gi, ok := idx[key]
				if !ok {
					gi = len(groups)
					idx[key] = gi
					groups = append(groups, Group{rep: r})
				}
				groups[gi].rows = append(groups[gi].rows, r)
			}
		} else {
			g := Group{rows: rows}
			if len(rows) > 0 {
				g.rep = rows[0]
			}
			groups = append(groups, g)
		}
	} else {
		for _, r := range rows {
			groups = append(groups, Group{rep: r})
		}
	}

	var outs []OutRow
	for _, g := range groups {
		c := &Ctx{row: g.rep, grp: g.rows}
		if q.having != nil && !truth(eval(q.having, c)) {
			continue
		}
		var vals []Value
		if q.star {
			vals = append(vals, g.rep...)
		} else {
			for _, it := range q.items {
				vals = append(vals, eval(it.e, c))
			}
		}
		var keys []Value
		for _, k := range q.keys {
			keys = append(keys, eval(k.e, c))
		}
		outs = append(outs, OutRow{vals: vals, keys: keys})
	}

	if q.distinct {
		seen := map[string]bool{}
		var f []OutRow
		for _, o := range outs {
			var kb []byte
			for _, v := range o.vals {
				kb = encVal(kb, v)
			}
			key := string(kb)
			if !seen[key] {
				seen[key] = true
				f = append(f, o)
			}
		}
		outs = f
	}

	if len(q.keys) > 0 {
		sort.SliceStable(outs, func(i, j int) bool {
			for k, key := range q.keys {
				c := cmpOrder(outs[i].keys[k], outs[j].keys[k])
				if key.desc {
					c = -c
				}
				if c != 0 {
					return c < 0
				}
			}
			return false
		})
	}

	if q.offset > 0 {
		if q.offset >= int64(len(outs)) {
			outs = nil
		} else {
			outs = outs[q.offset:]
		}
	}
	if q.hasLimit && q.limit < int64(len(outs)) {
		outs = outs[:q.limit]
	}

	var names []string
	if q.star {
		for _, s := range q.srcs {
			for _, c := range s.table.cols {
				names = append(names, c.name)
			}
		}
	} else {
		for _, it := range q.items {
			names = append(names, it.name)
		}
	}
	w.WriteString(strings.Join(names, "|"))
	w.WriteByte('\n')
	for _, o := range outs {
		parts := make([]string, len(o.vals))
		for i, v := range o.vals {
			parts[i] = fmtVal(v)
		}
		w.WriteString(strings.Join(parts, "|"))
		w.WriteByte('\n')
	}
	fmt.Fprintf(w, "(%d rows)\n", len(outs))
}

func main() {
	data, _ := io.ReadAll(os.Stdin)
	text := strings.ReplaceAll(string(data), "\r", "")
	lines := strings.Split(text, "\n")
	pos := 0
	nextLine := func() string {
		if pos < len(lines) {
			s := lines[pos]
			pos++
			return s
		}
		pos++
		return ""
	}
	for pos < len(lines) && strings.HasPrefix(lines[pos], "table ") {
		hdr := strings.Fields(nextLine())
		nrows, _ := strconv.Atoi(hdr[2])
		t := &Table{name: hdr[1]}
		for _, c := range strings.Fields(nextLine()) {
			parts := strings.SplitN(c, ":", 2)
			t.cols = append(t.cols, Col{name: parts[0], isInt: len(parts) > 1 && parts[1] == "int"})
		}
		for r := 0; r < nrows; r++ {
			vals := strings.Split(nextLine(), "|")
			row := make([]Value, len(t.cols))
			for j := range t.cols {
				v := ""
				if j < len(vals) {
					v = vals[j]
				}
				row[j] = parseVal(v, t.cols[j].isInt)
			}
			t.rows = append(t.rows, row)
		}
		tables[t.name] = t
	}

	w := bufio.NewWriter(os.Stdout)
	defer w.Flush()
	qn := 0
	for ; pos < len(lines); pos++ {
		line := strings.TrimSpace(lines[pos])
		if line == "" {
			continue
		}
		qn++
		fmt.Fprintf(w, "query %d\n", qn)
		toks := tokenize(line)
		q := parseQuery(toks)
		if msg := check(q); msg != "" {
			fmt.Fprintln(w, msg)
			continue
		}
		run(q, w)
	}
}
```