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

type Value struct {
	k uint8
	i int64
	s string
}

const (
	vNull uint8 = iota
	vInt
	vText
	vBool
)

type Table struct {
	name     string
	colNames []string
	colIsInt []bool
	colIdx   map[string]int
	rows     [][]Value
}

var tables = map[string]*Table{}

const (
	tKw = iota
	tName
	tInt
	tStr
	tOp
	tEOF
)

type Token struct {
	t int
	s string
}

var keywords = map[string]bool{
	"SELECT": true, "DISTINCT": true, "FROM": true, "JOIN": true, "LEFT": true,
	"ON": true, "WHERE": true, "GROUP": true, "BY": true, "HAVING": true,
	"ORDER": true, "LIMIT": true, "OFFSET": true, "AS": true, "ASC": true,
	"DESC": true, "AND": true, "OR": true, "NOT": true, "IS": true, "NULL": true,
	"IN": true, "BETWEEN": true, "LIKE": true, "COUNT": true, "SUM": true,
	"MIN": true, "MAX": true,
	"CASE": true, "WHEN": true, "THEN": true, "ELSE": true, "END": true,
}

func isDigit(c byte) bool  { return c >= '0' && c <= '9' }
func isLetter(c byte) bool { return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') }

func lex(q string) []Token {
	var toks []Token
	n := len(q)
	i := 0
	for i < n {
		c := q[i]
		switch {
		case c == ' ' || c == '\t' || c == '\r':
			i++
		case c == '\'':
			i++
			var sb strings.Builder
			for i < n {
				if q[i] == '\'' {
					if i+1 < n && q[i+1] == '\'' {
						sb.WriteByte('\'')
						i += 2
						continue
					}
					break
				}
				sb.WriteByte(q[i])
				i++
			}
			i++
			toks = append(toks, Token{tStr, sb.String()})
		case isDigit(c):
			j := i
			for j < n && isDigit(q[j]) {
				j++
			}
			toks = append(toks, Token{tInt, q[i:j]})
			i = j
		case isLetter(c) || c == '_':
			j := i
			for j < n && (isLetter(q[j]) || isDigit(q[j]) || q[j] == '_') {
				j++
			}
			w := q[i:j]
			up := strings.ToUpper(w)
			if keywords[up] {
				toks = append(toks, Token{tKw, up})
			} else {
				toks = append(toks, Token{tName, w})
			}
			i = j
		default:
			if i+1 < n {
				two := q[i : i+2]
				if two == "<>" || two == "<=" || two == ">=" {
					toks = append(toks, Token{tOp, two})
					i += 2
					continue
				}
			}
			toks = append(toks, Token{tOp, string(c)})
			i++
		}
	}
	toks = append(toks, Token{tEOF, ""})
	return toks
}

const (
	opLit = iota
	opCol
	opNeg
	opNot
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
	opIsNull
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
	clWhere = iota
	clOn
	clItems
	clGroup
	clHaving
	clOrder
)

type ColRef struct {
	qual, name string
	scope      int
	clause     int
	inAgg      bool
	src, col   int
	tbl        *Table
}

type Expr struct {
	op       int
	lit      Value
	a, b     *Expr
	ref      *ColRef
	agg      int
	distinct bool
	list     []*Expr
}

type Source struct{ table, alias string }

type Join struct {
	src  int
	left bool
	cond *Expr
}

type Item struct {
	e        *Expr
	name     string
	alias    string
	hasAlias bool
}

type OrderKey struct {
	e    *Expr
	desc bool
}

type Query struct {
	distinct bool
	star     bool
	items    []Item
	sources  []Source
	joins    []Join
	where    *Expr
	groupBy  []*ColRef
	having   *Expr
	orderBy  []OrderKey
	hasLimit bool
	limit    int
	offset   int
	refs     []*ColRef
	hasAgg   bool
}

type P struct {
	toks     []Token
	pos      int
	q        *Query
	scope    int
	clause   int
	aggDepth int
	aliases  map[string]*Expr
}

func (p *P) cur() Token { return p.toks[p.pos] }
func (p *P) peekAt(k int) Token {
	if p.pos+k < len(p.toks) {
		return p.toks[p.pos+k]
	}
	return p.toks[len(p.toks)-1]
}
func (p *P) adv() Token {
	t := p.toks[p.pos]
	if p.pos < len(p.toks)-1 {
		p.pos++
	}
	return t
}
func (p *P) isKw(s string) bool { t := p.toks[p.pos]; return t.t == tKw && t.s == s }
func (p *P) isOp(s string) bool { t := p.toks[p.pos]; return t.t == tOp && t.s == s }

func bin(op int, a, b *Expr) *Expr { return &Expr{op: op, a: a, b: b} }
func un(op int, a *Expr) *Expr     { return &Expr{op: op, a: a} }

func (p *P) parseExpr() *Expr {
	e := p.parseConj()
	for p.isKw("OR") {
		p.adv()
		r := p.parseConj()
		e = bin(opOr, e, r)
	}
	return e
}

func (p *P) parseConj() *Expr {
	e := p.parseNeg()
	for p.isKw("AND") {
		p.adv()
		r := p.parseNeg()
		e = bin(opAnd, e, r)
	}
	return e
}

func (p *P) parseNeg() *Expr {
	if p.isKw("NOT") {
		p.adv()
		return un(opNot, p.parseNeg())
	}
	return p.parsePred()
}

func (p *P) parsePred() *Expr {
	l := p.parseSum()
	t := p.cur()
	if t.t == tOp {
		op := -1
		switch t.s {
		case "=":
			op = opEq
		case "<>":
			op = opNe
		case "<":
			op = opLt
		case "<=":
			op = opLe
		case ">":
			op = opGt
		case ">=":
			op = opGe
		}
		if op >= 0 {
			p.adv()
			r := p.parseSum()
			return bin(op, l, r)
		}
		return l
	}
	if t.t != tKw {
		return l
	}
	switch t.s {
	case "IS":
		p.adv()
		neg := false
		if p.isKw("NOT") {
			p.adv()
			neg = true
		}
		p.adv() // NULL
		e := un(opIsNull, l)
		if neg {
			e = un(opNot, e)
		}
		return e
	case "NOT", "IN", "BETWEEN", "LIKE":
		neg := false
		if t.s == "NOT" {
			p.adv()
			neg = true
			t = p.cur()
		}
		var e *Expr
		switch t.s {
		case "IN":
			p.adv()
			p.adv() // (
			first := p.parseSum()
			e = bin(opEq, l, first)
			for p.isOp(",") {
				p.adv()
				x := p.parseSum()
				e = bin(opOr, e, bin(opEq, l, x))
			}
			p.adv() // )
		case "BETWEEN":
			p.adv()
			lo := p.parseSum()
			p.adv() // AND
			hi := p.parseSum()
			e = bin(opAnd, bin(opGe, l, lo), bin(opLe, l, hi))
		case "LIKE":
			p.adv()
			r := p.parseSum()
			e = bin(opLike, l, r)
		}
		if neg {
			e = un(opNot, e)
		}
		return e
	}
	return l
}

func (p *P) parseSum() *Expr {
	e := p.parseProd()
	for {
		if p.isOp("+") {
			p.adv()
			r := p.parseProd()
			e = bin(opAdd, e, r)
		} else if p.isOp("-") {
			p.adv()
			r := p.parseProd()
			e = bin(opSub, e, r)
		} else {
			return e
		}
	}
}

func (p *P) parseProd() *Expr {
	e := p.parseFactor()
	for p.isOp("*") {
		p.adv()
		r := p.parseFactor()
		e = bin(opMul, e, r)
	}
	return e
}

func (p *P) parseColumn() *ColRef {
	t := p.adv()
	qual := ""
	name := t.s
	if p.isOp(".") {
		p.adv()
		qual = name
		name = p.adv().s
	}
	r := &ColRef{qual: qual, name: name, scope: p.scope, clause: p.clause, inAgg: p.aggDepth > 0}
	p.q.refs = append(p.q.refs, r)
	return r
}

func (p *P) parseFactor() *Expr {
	t := p.cur()
	switch t.t {
	case tOp:
		if t.s == "-" {
			p.adv()
			return un(opNeg, p.parseFactor())
		}
		if t.s == "(" {
			p.adv()
			e := p.parseExpr()
			p.adv() // )
			return e
		}
	case tInt:
		p.adv()
		v, _ := strconv.ParseInt(t.s, 10, 64)
		return &Expr{op: opLit, lit: Value{k: vInt, i: v}}
	case tStr:
		p.adv()
		return &Expr{op: opLit, lit: Value{k: vText, s: t.s}}
	case tName:
		r := p.parseColumn()
		return &Expr{op: opCol, ref: r}
	case tKw:
		switch t.s {
		case "NULL":
			p.adv()
			return &Expr{op: opLit}
		case "CASE":
			p.adv()
			e := &Expr{op: opCase}
			for p.isKw("WHEN") {
				p.adv()
				c := p.parseExpr()
				p.adv() // THEN
				v := p.parseSum()
				e.list = append(e.list, c, v)
			}
			if p.isKw("ELSE") {
				p.adv()
				e.a = p.parseSum()
			}
			p.adv() // END
			return e
		case "COUNT", "SUM", "MIN", "MAX":
			p.adv()
			p.adv() // (
			p.aggDepth++
			p.q.hasAgg = true
			var e *Expr
			if t.s == "COUNT" && p.isOp("*") {
				p.adv()
				e = &Expr{op: opAgg, agg: agCountStar}
			} else {
				dist := false
				if p.isKw("DISTINCT") {
					p.adv()
					dist = true
				}
				arg := p.parseExpr()
				ag := agCount
				switch t.s {
				case "SUM":
					ag = agSum
				case "MIN":
					ag = agMin
				case "MAX":
					ag = agMax
				}
				e = &Expr{op: opAgg, agg: ag, a: arg, distinct: dist}
			}
			p.aggDepth--
			p.adv() // )
			return e
		}
	}
	p.adv()
	return &Expr{op: opLit}
}

func isKeyEnd(t Token) bool {
	if t.t == tEOF {
		return true
	}
	if t.t == tOp && t.s == "," {
		return true
	}
	if t.t == tKw && (t.s == "ASC" || t.s == "DESC" || t.s == "LIMIT") {
		return true
	}
	return false
}

func (p *P) parseSource() Source {
	name := p.adv().s
	alias := name
	if p.isKw("AS") {
		p.adv()
		alias = p.adv().s
	} else if p.cur().t == tName {
		alias = p.adv().s
	}
	return Source{table: name, alias: alias}
}

func (p *P) parseQuery() {
	q := p.q
	p.adv() // SELECT
	if p.isKw("DISTINCT") {
		p.adv()
		q.distinct = true
	}
	p.clause = clItems
	p.scope = -1
	if p.isOp("*") {
		p.adv()
		q.star = true
	} else {
		for {
			e := p.parseExpr()
			it := Item{e: e}
			if p.isKw("AS") {
				p.adv()
				it.alias = p.adv().s
				it.hasAlias = true
				it.name = it.alias
				p.aliases[it.alias] = e
			} else if e.op == opCol {
				it.name = e.ref.name
			} else {
				it.name = "?"
			}
			q.items = append(q.items, it)
			if !p.isOp(",") {
				break
			}
			p.adv()
		}
	}
	p.adv() // FROM
	q.sources = append(q.sources, p.parseSource())
	for p.isKw("JOIN") || p.isKw("LEFT") {
		left := false
		if p.isKw("LEFT") {
			p.adv()
			left = true
		}
		p.adv() // JOIN
		q.sources = append(q.sources, p.parseSource())
		p.adv() // ON
		p.scope = len(q.sources)
		p.clause = clOn
		cond := p.parseExpr()
		p.scope = -1
		q.joins = append(q.joins, Join{src: len(q.sources) - 1, left: left, cond: cond})
	}
	if p.isKw("WHERE") {
		p.adv()
		p.clause = clWhere
		q.where = p.parseExpr()
	}
	if p.isKw("GROUP") {
		p.adv()
		p.adv() // BY
		p.clause = clGroup
		for {
			q.groupBy = append(q.groupBy, p.parseColumn())
			if !p.isOp(",") {
				break
			}
			p.adv()
		}
	}
	if p.isKw("HAVING") {
		p.adv()
		p.clause = clHaving
		q.having = p.parseExpr()
	}
	if p.isKw("ORDER") {
		p.adv()
		p.adv() // BY
		p.clause = clOrder
		for {
			var e *Expr
			t := p.cur()
			if t.t == tName && p.aliases[t.s] != nil && isKeyEnd(p.peekAt(1)) {
				p.adv()
				e = p.aliases[t.s]
			} else {
				e = p.parseExpr()
			}
			desc := false
			if p.isKw("ASC") {
				p.adv()
			} else if p.isKw("DESC") {
				p.adv()
				desc = true
			}
			q.orderBy = append(q.orderBy, OrderKey{e: e, desc: desc})
			if !p.isOp(",") {
				break
			}
			p.adv()
		}
	}
	if p.isKw("LIMIT") {
		p.adv()
		q.hasLimit = true
		q.limit, _ = strconv.Atoi(p.adv().s)
		if p.isKw("OFFSET") {
			p.adv()
			q.offset, _ = strconv.Atoi(p.adv().s)
		}
	}
}

type Ctx struct {
	tup []int32
	grp [][]int32
}

func colVal(r *ColRef, tup []int32) Value {
	if tup == nil {
		return Value{}
	}
	ri := tup[r.src]
	if ri < 0 {
		return Value{}
	}
	return r.tbl.rows[ri][r.col]
}

func truthy(v Value) bool { return v.k == vBool && v.i == 1 }

func boolV(b bool) Value {
	if b {
		return Value{k: vBool, i: 1}
	}
	return Value{k: vBool}
}

func cmpValues(a, b Value) int {
	if a.k == vText {
		return strings.Compare(a.s, b.s)
	}
	if a.i < b.i {
		return -1
	}
	if a.i > b.i {
		return 1
	}
	return 0
}

func cmpNull(a, b Value) int {
	if a.k == vNull && b.k == vNull {
		return 0
	}
	if a.k == vNull {
		return -1
	}
	if b.k == vNull {
		return 1
	}
	return cmpValues(a, b)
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
		return colVal(e.ref, c.tup)
	case opCase:
		for i := 0; i+1 < len(e.list); i += 2 {
			if truthy(eval(e.list[i], c)) {
				return eval(e.list[i+1], c)
			}
		}
		if e.a != nil {
			return eval(e.a, c)
		}
		return Value{}
	case opNeg:
		v := eval(e.a, c)
		if v.k != vInt {
			return Value{}
		}
		return Value{k: vInt, i: -v.i}
	case opNot:
		v := eval(e.a, c)
		if v.k == vNull {
			return Value{}
		}
		return boolV(v.i == 0)
	case opAdd, opSub, opMul:
		a := eval(e.a, c)
		b := eval(e.b, c)
		if a.k == vNull || b.k == vNull {
			return Value{}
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
		return Value{k: vInt, i: r}
	case opEq, opNe, opLt, opLe, opGt, opGe:
		a := eval(e.a, c)
		b := eval(e.b, c)
		if a.k == vNull || b.k == vNull {
			return Value{}
		}
		r := cmpValues(a, b)
		var ok bool
		switch e.op {
		case opEq:
			ok = r == 0
		case opNe:
			ok = r != 0
		case opLt:
			ok = r < 0
		case opLe:
			ok = r <= 0
		case opGt:
			ok = r > 0
		default:
			ok = r >= 0
		}
		return boolV(ok)
	case opAnd:
		a := eval(e.a, c)
		b := eval(e.b, c)
		if (a.k == vBool && a.i == 0) || (b.k == vBool && b.i == 0) {
			return boolV(false)
		}
		if a.k == vNull || b.k == vNull {
			return Value{}
		}
		return boolV(true)
	case opOr:
		a := eval(e.a, c)
		b := eval(e.b, c)
		if truthy(a) || truthy(b) {
			return boolV(true)
		}
		if a.k == vNull || b.k == vNull {
			return Value{}
		}
		return boolV(false)
	case opIsNull:
		return boolV(eval(e.a, c).k == vNull)
	case opLike:
		a := eval(e.a, c)
		b := eval(e.b, c)
		if a.k == vNull || b.k == vNull {
			return Value{}
		}
		return boolV(likeMatch(a.s, b.s))
	case opAgg:
		if e.agg == agCountStar {
			return Value{k: vInt, i: int64(len(c.grp))}
		}
		var cnt, sum int64
		var best Value
		has := false
		var seen map[string]bool
		if e.distinct {
			seen = map[string]bool{}
		}
		for _, t := range c.grp {
			v := eval(e.a, &Ctx{tup: t})
			if v.k == vNull {
				continue
			}
			if seen != nil {
				k := string(encodeValue(nil, v))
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
				if !has || cmpValues(v, best) < 0 {
					best = v
				}
			case agMax:
				if !has || cmpValues(v, best) > 0 {
					best = v
				}
			}
			has = true
		}
		switch e.agg {
		case agCount:
			return Value{k: vInt, i: cnt}
		case agSum:
			if !has {
				return Value{}
			}
			return Value{k: vInt, i: sum}
		default:
			if !has {
				return Value{}
			}
			return best
		}
	}
	return Value{}
}

func encodeValue(b []byte, v Value) []byte {
	b = append(b, v.k)
	switch v.k {
	case vInt, vBool:
		b = strconv.AppendInt(b, v.i, 10)
		b = append(b, ';')
	case vText:
		b = strconv.AppendInt(b, int64(len(v.s)), 10)
		b = append(b, ':')
		b = append(b, v.s...)
	}
	return b
}

func fmtVal(v Value) string {
	switch v.k {
	case vInt:
		return strconv.FormatInt(v.i, 10)
	case vText:
		return v.s
	case vBool:
		if v.i == 1 {
			return "1"
		}
		return "0"
	}
	return "NULL"
}

type orow struct {
	vals []Value
	keys []Value
}

func process(w *bufio.Writer, qn int, text string) {
	toks := lex(text)
	p := &P{toks: toks, q: &Query{}, scope: -1, clause: clItems, aliases: map[string]*Expr{}}
	p.parseQuery()
	q := p.q
	fmt.Fprintf(w, "query %d\n", qn)

	errOut := func(kind, x string) {
		fmt.Fprintf(w, "error: %s %s\n", kind, x)
	}

	srcTbl := make([]*Table, len(q.sources))
	for i, s := range q.sources {
		t, ok := tables[s.table]
		if !ok {
			fmt.Fprintf(w, "error: unknown table %s\n", s.table)
			return
		}
		srcTbl[i] = t
	}

	for _, r := range q.refs {
		full := r.name
		if r.qual != "" {
			full = r.qual + "." + r.name
		}
		nk := len(q.sources)
		if r.scope >= 0 {
			nk = r.scope
		}
		if r.qual != "" {
			f := -1
			for i := 0; i < nk; i++ {
				if q.sources[i].alias == r.qual {
					f = i
					break
				}
			}
			if f < 0 {
				errOut("unknown column", full)
				return
			}
			ci, ok := srcTbl[f].colIdx[r.name]
			if !ok {
				errOut("unknown column", full)
				return
			}
			r.src, r.col, r.tbl = f, ci, srcTbl[f]
		} else {
			cnt, f, ci := 0, -1, -1
			for i := 0; i < nk; i++ {
				if c, ok := srcTbl[i].colIdx[r.name]; ok {
					cnt++
					f = i
					ci = c
				}
			}
			if cnt == 0 {
				errOut("unknown column", full)
				return
			}
			if cnt > 1 {
				errOut("ambiguous column", full)
				return
			}
			r.src, r.col, r.tbl = f, ci, srcTbl[f]
		}
	}

	grouped := len(q.groupBy) > 0 || q.having != nil || q.hasAgg
	if grouped {
		gs := map[[2]int]bool{}
		for _, g := range q.groupBy {
			gs[[2]int{g.src, g.col}] = true
		}
		for _, r := range q.refs {
			if r.inAgg || !(r.clause == clItems || r.clause == clHaving || r.clause == clOrder) {
				continue
			}
			if !gs[[2]int{r.src, r.col}] {
				full := r.name
				if r.qual != "" {
					full = r.qual + "." + r.name
				}
				errOut("column", full+" is not grouped")
				return
			}
		}
	}

	nsrc := len(q.sources)
	var tuples [][]int32
	for r := range srcTbl[0].rows {
		tp := make([]int32, nsrc)
		tp[0] = int32(r)
		tuples = append(tuples, tp)
	}
	for _, jn := range q.joins {
		rows := srcTbl[jn.src].rows
		buf := make([]int32, nsrc)
		var nt [][]int32
		for _, t := range tuples {
			matched := false
			copy(buf, t)
			for r := range rows {
				buf[jn.src] = int32(r)
				c := Ctx{tup: buf}
				if truthy(eval(jn.cond, &c)) {
					matched = true
					nt = append(nt, append([]int32(nil), buf...))
				}
			}
			if jn.left && !matched {
				tp := append([]int32(nil), t...)
				tp[jn.src] = -1
				nt = append(nt, tp)
			}
		}
		tuples = nt
	}

	if q.where != nil {
		var nt [][]int32
		for _, t := range tuples {
			c := Ctx{tup: t}
			if truthy(eval(q.where, &c)) {
				nt = append(nt, t)
			}
		}
		tuples = nt
	}

	var outExprs []*Expr
	var outNames []string
	if q.star {
		for si, t := range srcTbl {
			for ci, cn := range t.colNames {
				outExprs = append(outExprs, &Expr{op: opCol, ref: &ColRef{src: si, col: ci, tbl: t}})
				outNames = append(outNames, cn)
			}
		}
	} else {
		for _, it := range q.items {
			outExprs = append(outExprs, it.e)
			outNames = append(outNames, it.name)
		}
	}

	var orows []orow
	evalRow := func(c *Ctx) {
		vals := make([]Value, len(outExprs))
		for i, e := range outExprs {
			vals[i] = eval(e, c)
		}
		keys := make([]Value, len(q.orderBy))
		for i, k := range q.orderBy {
			keys[i] = eval(k.e, c)
		}
		orows = append(orows, orow{vals: vals, keys: keys})
	}

	if !grouped {
		for _, t := range tuples {
			c := &Ctx{tup: t}
			evalRow(c)
		}
	} else {
		var groups [][][]int32
		if len(q.groupBy) == 0 {
			groups = [][][]int32{tuples}
		} else {
			idx := map[string]int{}
			for _, t := range tuples {
				var kb []byte
				for _, g := range q.groupBy {
					kb = encodeValue(kb, colVal(g, t))
				}
				k := string(kb)
				if gi, ok := idx[k]; ok {
					groups[gi] = append(groups[gi], t)
				} else {
					idx[k] = len(groups)
					groups = append(groups, [][]int32{t})
				}
			}
		}
		for _, g := range groups {
			var rep []int32
			if len(g) > 0 {
				rep = g[0]
			}
			c := &Ctx{tup: rep, grp: g}
			if q.having != nil && !truthy(eval(q.having, c)) {
				continue
			}
			evalRow(c)
		}
	}

	if q.distinct {
		seen := map[string]bool{}
		var nr []orow
		for _, r := range orows {
			var kb []byte
			for _, v := range r.vals {
				kb = encodeValue(kb, v)
			}
			k := string(kb)
			if !seen[k] {
				seen[k] = true
				nr = append(nr, r)
			}
		}
		orows = nr
	}

	if len(q.orderBy) > 0 {
		sort.SliceStable(orows, func(i, j int) bool {
			a, b := orows[i].keys, orows[j].keys
			for k := range q.orderBy {
				c := cmpNull(a[k], b[k])
				if q.orderBy[k].desc {
					c = -c
				}
				if c != 0 {
					return c < 0
				}
			}
			return false
		})
	}

	start := q.offset
	if start > len(orows) {
		start = len(orows)
	}
	end := len(orows)
	if q.hasLimit && q.limit < end-start {
		end = start + q.limit
	}

	w.WriteString(strings.Join(outNames, "|") + "\n")
	for _, r := range orows[start:end] {
		parts := make([]string, len(r.vals))
		for i, v := range r.vals {
			parts[i] = fmtVal(v)
		}
		w.WriteString(strings.Join(parts, "|") + "\n")
	}
	fmt.Fprintf(w, "(%d rows)\n", end-start)
}

func main() {
	data, _ := io.ReadAll(os.Stdin)
	text := strings.ReplaceAll(string(data), "\r", "")
	lines := strings.Split(text, "\n")
	idx := 0
	for idx < len(lines) && strings.HasPrefix(lines[idx], "table ") {
		f := strings.Fields(lines[idx])
		idx++
		t := &Table{name: f[1], colIdx: map[string]int{}}
		nrows, _ := strconv.Atoi(f[2])
		cf := strings.Fields(lines[idx])
		idx++
		for ci, c := range cf {
			parts := strings.SplitN(c, ":", 2)
			t.colNames = append(t.colNames, parts[0])
			t.colIdx[parts[0]] = ci
			t.colIsInt = append(t.colIsInt, len(parts) > 1 && parts[1] == "int")
		}
		for r := 0; r < nrows; r++ {
			line := lines[idx]
			idx++
			parts := strings.Split(line, "|")
			row := make([]Value, len(cf))
			for ci := range cf {
				s := ""
				if ci < len(parts) {
					s = parts[ci]
				}
				var v Value
				if s != "" {
					if t.colIsInt[ci] {
						x, _ := strconv.ParseInt(s, 10, 64)
						v = Value{k: vInt, i: x}
					} else {
						v = Value{k: vText, s: s}
					}
				}
				row[ci] = v
			}
			t.rows = append(t.rows, row)
		}
		tables[t.name] = t
	}

	w := bufio.NewWriter(os.Stdout)
	defer w.Flush()
	qn := 0
	for ; idx < len(lines); idx++ {
		line := strings.TrimSpace(lines[idx])
		if line == "" {
			continue
		}
		qn++
		process(w, qn, line)
	}
}
```