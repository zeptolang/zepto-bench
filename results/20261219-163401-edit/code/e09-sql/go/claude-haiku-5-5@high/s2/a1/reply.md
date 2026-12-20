```go
package main

import (
	"bufio"
	"fmt"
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
}

type Table struct {
	name  string
	cols  []string
	isInt []bool
	rows  [][]Value
}

func (t *Table) colIndex(name string) int {
	for i, c := range t.cols {
		if c == name {
			return i
		}
	}
	return -1
}

var tables = map[string]*Table{}

const (
	eLit = iota
	eCol
	eNeg
	eNot
	eArith
	eCmp
	eAnd
	eOr
	eIsNull
	eLike
	eAgg
	eCase
)

const (
	aCount = iota
	aSum
	aMin
	aMax
)

type Expr struct {
	kind     int
	op       byte
	cmp      string
	val      Value
	qual     string
	name     string
	scope    int
	g        int
	inAgg    bool
	checked  bool
	agg      int
	star     bool
	distinct bool
	conds    []*Expr
	vals     []*Expr
	l, r     *Expr
}

func tri(v Value) int {
	if v.k == kNull {
		return 2
	}
	if v.i != 0 {
		return 1
	}
	return 0
}

func triV(t int) Value {
	switch t {
	case 2:
		return Value{}
	case 1:
		return Value{k: kBool, i: 1}
	}
	return Value{k: kBool, i: 0}
}

func boolV(b bool) Value {
	if b {
		return Value{k: kBool, i: 1}
	}
	return Value{k: kBool, i: 0}
}

func and3(a, b int) int {
	if a == 0 || b == 0 {
		return 0
	}
	if a == 2 || b == 2 {
		return 2
	}
	return 1
}

func or3(a, b int) int {
	if a == 1 || b == 1 {
		return 1
	}
	if a == 2 || b == 2 {
		return 2
	}
	return 0
}

func not3(a int) int {
	if a == 2 {
		return 2
	}
	return 1 - a
}

func cmpVal(a, b Value) int {
	if a.k == kNull || b.k == kNull {
		if a.k == kNull && b.k == kNull {
			return 0
		}
		if a.k == kNull {
			return -1
		}
		return 1
	}
	if a.k == kText || b.k == kText {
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

func (e *Expr) eval(row []Value, group [][]Value) Value {
	switch e.kind {
	case eLit:
		return e.val
	case eCol:
		if row == nil {
			return Value{}
		}
		return row[e.g]
	case eNeg:
		v := e.l.eval(row, group)
		if v.k == kNull {
			return v
		}
		return Value{k: kInt, i: -v.i}
	case eNot:
		return triV(not3(tri(e.l.eval(row, group))))
	case eAnd:
		a := tri(e.l.eval(row, group))
		b := tri(e.r.eval(row, group))
		return triV(and3(a, b))
	case eOr:
		a := tri(e.l.eval(row, group))
		b := tri(e.r.eval(row, group))
		return triV(or3(a, b))
	case eIsNull:
		return boolV(e.l.eval(row, group).k == kNull)
	case eArith:
		a := e.l.eval(row, group)
		b := e.r.eval(row, group)
		if a.k == kNull || b.k == kNull {
			return Value{}
		}
		switch e.op {
		case '+':
			return Value{k: kInt, i: a.i + b.i}
		case '-':
			return Value{k: kInt, i: a.i - b.i}
		default:
			return Value{k: kInt, i: a.i * b.i}
		}
	case eCmp:
		a := e.l.eval(row, group)
		b := e.r.eval(row, group)
		if a.k == kNull || b.k == kNull {
			return Value{}
		}
		c := cmpVal(a, b)
		switch e.cmp {
		case "=":
			return boolV(c == 0)
		case "<>":
			return boolV(c != 0)
		case "<":
			return boolV(c < 0)
		case "<=":
			return boolV(c <= 0)
		case ">":
			return boolV(c > 0)
		default:
			return boolV(c >= 0)
		}
	case eLike:
		a := e.l.eval(row, group)
		b := e.r.eval(row, group)
		if a.k == kNull || b.k == kNull {
			return Value{}
		}
		return boolV(likeMatch(a.s, b.s))
	case eCase:
		for i, c := range e.conds {
			if tri(c.eval(row, group)) == 1 {
				return e.vals[i].eval(row, group)
			}
		}
		if e.l != nil {
			return e.l.eval(row, group)
		}
		return Value{}
	case eAgg:
		var cnt, sum int64
		var best Value
		var seen map[string]bool
		if e.distinct {
			seen = map[string]bool{}
		}
		for _, r := range group {
			if e.star {
				cnt++
				continue
			}
			v := e.l.eval(r, nil)
			if v.k == kNull {
				continue
			}
			if seen != nil {
				k := encodeVals([]Value{v})
				if seen[k] {
					continue
				}
				seen[k] = true
			}
			cnt++
			switch e.agg {
			case aMin:
				if cnt == 1 || cmpVal(v, best) < 0 {
					best = v
				}
			case aMax:
				if cnt == 1 || cmpVal(v, best) > 0 {
					best = v
				}
			case aSum:
				sum += v.i
			}
		}
		switch e.agg {
		case aCount:
			return Value{k: kInt, i: cnt}
		case aSum:
			if cnt == 0 {
				return Value{}
			}
			return Value{k: kInt, i: sum}
		default:
			if cnt == 0 {
				return Value{}
			}
			return best
		}
	}
	return Value{}
}

// ---------- tokens ----------

type Token struct {
	kind int
	text string
}

const (
	tEOF = iota
	tIdent
	tNum
	tStr
	tPunct
)

func isLetter(c byte) bool { return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') }
func isDigit(c byte) bool  { return c >= '0' && c <= '9' }

func tokenize(s string) []Token {
	var toks []Token
	i := 0
	for i < len(s) {
		c := s[i]
		switch {
		case c == ' ' || c == '\t' || c == '\r':
			i++
		case isLetter(c) || c == '_':
			j := i
			for j < len(s) && (isLetter(s[j]) || isDigit(s[j]) || s[j] == '_') {
				j++
			}
			toks = append(toks, Token{tIdent, s[i:j]})
			i = j
		case isDigit(c):
			j := i
			for j < len(s) && isDigit(s[j]) {
				j++
			}
			toks = append(toks, Token{tNum, s[i:j]})
			i = j
		case c == '\'':
			var b strings.Builder
			j := i + 1
			for j < len(s) {
				if s[j] == '\'' {
					if j+1 < len(s) && s[j+1] == '\'' {
						b.WriteByte('\'')
						j += 2
						continue
					}
					break
				}
				b.WriteByte(s[j])
				j++
			}
			toks = append(toks, Token{tStr, b.String()})
			i = j + 1
		case (c == '<' || c == '>') && i+1 < len(s) && (s[i+1] == '=' || (c == '<' && s[i+1] == '>')):
			toks = append(toks, Token{tPunct, s[i : i+2]})
			i += 2
		default:
			toks = append(toks, Token{tPunct, string(c)})
			i++
		}
	}
	toks = append(toks, Token{kind: tEOF})
	return toks
}

var keywords = map[string]bool{
	"SELECT": true, "DISTINCT": true, "FROM": true, "LEFT": true, "JOIN": true, "ON": true,
	"WHERE": true, "GROUP": true, "BY": true, "HAVING": true, "ORDER": true, "LIMIT": true,
	"OFFSET": true, "AS": true, "ASC": true, "DESC": true, "AND": true, "OR": true, "NOT": true,
	"IS": true, "NULL": true, "IN": true, "BETWEEN": true, "LIKE": true, "COUNT": true,
	"SUM": true, "MIN": true, "MAX": true,
	"CASE": true, "WHEN": true, "THEN": true, "ELSE": true, "END": true,
}

func isKw(t Token, s string) bool {
	return t.kind == tIdent && strings.EqualFold(t.text, s)
}

func aggCode(s string) int {
	switch strings.ToUpper(s) {
	case "COUNT":
		return aCount
	case "SUM":
		return aSum
	case "MIN":
		return aMin
	case "MAX":
		return aMax
	}
	return -1
}

func isCmp(s string) bool {
	switch s {
	case "=", "<>", "<", "<=", ">", ">=":
		return true
	}
	return false
}

// ---------- query structure ----------

type Join struct {
	left bool
	src  int
	on   *Expr
}

type Item struct {
	e     *Expr
	alias string
	name  string
}

type Key struct {
	e     *Expr
	alias int
	desc  bool
}

type Source struct {
	name  string
	tname string
	table *Table
	off   int
}

type Query struct {
	distinct  bool
	star      bool
	items     []Item
	sources   []Source
	joins     []Join
	where     *Expr
	groupRefs []*Expr
	having    *Expr
	keys      []Key
	hasLimit  bool
	limit     int64
	offset    int64
	hasAgg    bool
	refs      []*Expr
}

type Parser struct {
	toks     []Token
	pos      int
	aggDepth int
	section  int
	scope    int
	refs     []*Expr
	q        *Query
}

func (p *Parser) cur() Token { return p.toks[p.pos] }

func (p *Parser) kw(s string) bool { return isKw(p.toks[p.pos], s) }

func (p *Parser) punct(s string) bool {
	t := p.toks[p.pos]
	return t.kind == tPunct && t.text == s
}

func (p *Parser) parseExpr() *Expr {
	l := p.parseConj()
	for p.kw("OR") {
		p.pos++
		r := p.parseConj()
		l = &Expr{kind: eOr, l: l, r: r}
	}
	return l
}

func (p *Parser) parseConj() *Expr {
	l := p.parseNeg()
	for p.kw("AND") {
		p.pos++
		r := p.parseNeg()
		l = &Expr{kind: eAnd, l: l, r: r}
	}
	return l
}

func (p *Parser) parseNeg() *Expr {
	if p.kw("NOT") {
		p.pos++
		return &Expr{kind: eNot, l: p.parseNeg()}
	}
	return p.parsePred()
}

func (p *Parser) parsePred() *Expr {
	l := p.parseSum()
	t := p.cur()
	if t.kind == tPunct && isCmp(t.text) {
		p.pos++
		r := p.parseSum()
		return &Expr{kind: eCmp, cmp: t.text, l: l, r: r}
	}
	if p.kw("IS") {
		p.pos++
		neg := false
		if p.kw("NOT") {
			p.pos++
			neg = true
		}
		p.pos++ // NULL
		e := &Expr{kind: eIsNull, l: l}
		if neg {
			return &Expr{kind: eNot, l: e}
		}
		return e
	}
	neg := false
	if p.kw("NOT") {
		p.pos++
		neg = true
	}
	var res *Expr
	switch {
	case p.kw("IN"):
		p.pos++
		p.pos++ // (
		var ors *Expr
		for {
			x := p.parseSum()
			c := &Expr{kind: eCmp, cmp: "=", l: l, r: x}
			if ors == nil {
				ors = c
			} else {
				ors = &Expr{kind: eOr, l: ors, r: c}
			}
			if p.punct(",") {
				p.pos++
				continue
			}
			break
		}
		p.pos++ // )
		res = ors
	case p.kw("BETWEEN"):
		p.pos++
		lo := p.parseSum()
		p.pos++ // AND
		hi := p.parseSum()
		res = &Expr{kind: eAnd,
			l: &Expr{kind: eCmp, cmp: ">=", l: l, r: lo},
			r: &Expr{kind: eCmp, cmp: "<=", l: l, r: hi}}
	case p.kw("LIKE"):
		p.pos++
		pat := p.parseSum()
		res = &Expr{kind: eLike, l: l, r: pat}
	default:
		return l
	}
	if neg {
		res = &Expr{kind: eNot, l: res}
	}
	return res
}

func (p *Parser) parseSum() *Expr {
	l := p.parseProduct()
	for p.punct("+") || p.punct("-") {
		op := p.cur().text
		p.pos++
		r := p.parseProduct()
		l = &Expr{kind: eArith, op: op[0], l: l, r: r}
	}
	return l
}

func (p *Parser) parseProduct() *Expr {
	l := p.parseFactor()
	for p.punct("*") {
		p.pos++
		r := p.parseFactor()
		l = &Expr{kind: eArith, op: '*', l: l, r: r}
	}
	return l
}

func (p *Parser) parseCase() *Expr {
	p.pos++ // CASE
	e := &Expr{kind: eCase}
	for p.kw("WHEN") {
		p.pos++
		c := p.parseExpr()
		p.pos++ // THEN
		v := p.parseSum()
		e.conds = append(e.conds, c)
		e.vals = append(e.vals, v)
	}
	if p.kw("ELSE") {
		p.pos++
		e.l = p.parseSum()
	}
	p.pos++ // END
	return e
}

func (p *Parser) parseFactor() *Expr {
	t := p.cur()
	switch t.kind {
	case tPunct:
		if t.text == "-" {
			p.pos++
			return &Expr{kind: eNeg, l: p.parseFactor()}
		}
		if t.text == "(" {
			p.pos++
			e := p.parseExpr()
			p.pos++ // )
			return e
		}
	case tNum:
		p.pos++
		v, _ := strconv.ParseInt(t.text, 10, 64)
		return &Expr{kind: eLit, val: Value{k: kInt, i: v}}
	case tStr:
		p.pos++
		return &Expr{kind: eLit, val: Value{k: kText, s: t.text}}
	case tIdent:
		if isKw(t, "CASE") {
			return p.parseCase()
		}
		if isKw(t, "NULL") {
			p.pos++
			return &Expr{kind: eLit}
		}
		nt := p.toks[p.pos+1]
		if aggCode(t.text) >= 0 && nt.kind == tPunct && nt.text == "(" {
			return p.parseAgg()
		}
		return p.parseColumn()
	}
	panic("unexpected token")
}

func (p *Parser) parseAgg() *Expr {
	fn := aggCode(p.cur().text)
	p.pos += 2
	p.q.hasAgg = true
	p.aggDepth++
	e := &Expr{kind: eAgg, agg: fn}
	if fn == aCount && p.punct("*") {
		p.pos++
		e.star = true
	} else {
		if p.kw("DISTINCT") {
			p.pos++
			e.distinct = true
		}
		e.l = p.parseExpr()
	}
	p.aggDepth--
	p.pos++ // )
	return e
}

func (p *Parser) parseColumn() *Expr {
	t := p.cur()
	p.pos++
	ref := &Expr{kind: eCol, name: t.text}
	if p.punct(".") {
		p.pos++
		ref.qual = ref.name
		ref.name = p.cur().text
		p.pos++
	}
	ref.scope = p.scope
	ref.inAgg = p.aggDepth > 0
	ref.checked = p.section == 1
	p.refs = append(p.refs, ref)
	return ref
}

func (p *Parser) parseSource() Source {
	name := p.cur().text
	p.pos++
	alias := name
	if p.kw("AS") {
		p.pos++
		alias = p.cur().text
		p.pos++
	} else {
		t := p.cur()
		if t.kind == tIdent && !keywords[strings.ToUpper(t.text)] {
			alias = t.text
			p.pos++
		}
	}
	return Source{name: alias, tname: name}
}

func parseQuery(s string) *Query {
	p := &Parser{toks: tokenize(s), q: &Query{}, section: 1, scope: -1}
	q := p.q
	p.pos++ // SELECT
	if p.kw("DISTINCT") {
		q.distinct = true
		p.pos++
	}
	if p.punct("*") {
		q.star = true
		p.pos++
	} else {
		for {
			e := p.parseExpr()
			it := Item{e: e}
			if p.kw("AS") {
				p.pos++
				it.alias = p.cur().text
				p.pos++
			}
			q.items = append(q.items, it)
			if p.punct(",") {
				p.pos++
				continue
			}
			break
		}
	}
	p.pos++ // FROM
	q.sources = append(q.sources, p.parseSource())
	for p.kw("JOIN") || p.kw("LEFT") {
		left := false
		if p.kw("LEFT") {
			left = true
			p.pos++
		}
		p.pos++ // JOIN
		q.sources = append(q.sources, p.parseSource())
		p.pos++ // ON
		p.section = 0
		p.scope = len(q.sources)
		on := p.parseExpr()
		p.scope = -1
		q.joins = append(q.joins, Join{left: left, src: len(q.sources) - 1, on: on})
	}
	p.section = 0
	if p.kw("WHERE") {
		p.pos++
		q.where = p.parseExpr()
	}
	if p.kw("GROUP") {
		p.pos += 2
		for {
			q.groupRefs = append(q.groupRefs, p.parseColumn())
			if p.punct(",") {
				p.pos++
				continue
			}
			break
		}
	}
	if p.kw("HAVING") {
		p.pos++
		p.section = 1
		q.having = p.parseExpr()
		p.section = 0
	}
	if p.kw("ORDER") {
		p.pos += 2
		p.section = 1
		for {
			k := Key{alias: -1}
			t := p.cur()
			nt := p.toks[p.pos+1]
			matched := false
			if t.kind == tIdent && (nt.kind == tEOF || (nt.kind == tPunct && nt.text == ",") ||
				isKw(nt, "ASC") || isKw(nt, "DESC") || isKw(nt, "LIMIT")) {
				for i, it := range q.items {
					if it.alias != "" && it.alias == t.text {
						k.alias = i
						matched = true
						break
					}
				}
			}
			if matched {
				p.pos++
			} else {
				k.e = p.parseExpr()
			}
			if p.kw("ASC") {
				p.pos++
			} else if p.kw("DESC") {
				k.desc = true
				p.pos++
			}
			q.keys = append(q.keys, k)
			if p.punct(",") {
				p.pos++
				continue
			}
			break
		}
		p.section = 0
	}
	if p.kw("LIMIT") {
		p.pos++
		q.hasLimit = true
		q.limit, _ = strconv.ParseInt(p.cur().text, 10, 64)
		p.pos++
		if p.kw("OFFSET") {
			p.pos++
			q.offset, _ = strconv.ParseInt(p.cur().text, 10, 64)
			p.pos++
		}
	}
	q.refs = p.refs
	return q
}

func written(r *Expr) string {
	if r.qual != "" {
		return r.qual + "." + r.name
	}
	return r.name
}

func (q *Query) resolve(r *Expr) string {
	n := r.scope
	if n < 0 || n > len(q.sources) {
		n = len(q.sources)
	}
	if r.qual != "" {
		for i := 0; i < n; i++ {
			s := &q.sources[i]
			if s.name == r.qual {
				ci := s.table.colIndex(r.name)
				if ci < 0 {
					return "error: unknown column " + written(r)
				}
				r.g = s.off + ci
				return ""
			}
		}
		return "error: unknown column " + written(r)
	}
	cnt := 0
	for i := 0; i < n; i++ {
		s := &q.sources[i]
		if ci := s.table.colIndex(r.name); ci >= 0 {
			cnt++
			if cnt == 1 {
				r.g = s.off + ci
			}
		}
	}
	if cnt == 0 {
		return "error: unknown column " + written(r)
	}
	if cnt > 1 {
		return "error: ambiguous column " + written(r)
	}
	return ""
}

func prepare(q *Query) string {
	for i := range q.sources {
		t, ok := tables[q.sources[i].tname]
		if !ok {
			return "error: unknown table " + q.sources[i].tname
		}
		q.sources[i].table = t
	}
	off := 0
	for i := range q.sources {
		q.sources[i].off = off
		off += len(q.sources[i].table.cols)
	}
	for _, r := range q.refs {
		if msg := q.resolve(r); msg != "" {
			return msg
		}
	}
	grouped := len(q.groupRefs) > 0 || q.having != nil || q.hasAgg
	if grouped {
		gset := map[int]bool{}
		for _, r := range q.groupRefs {
			gset[r.g] = true
		}
		for _, r := range q.refs {
			if r.checked && !r.inAgg && !gset[r.g] {
				return "error: column " + written(r) + " is not grouped"
			}
		}
	}
	if q.star {
		var items []Item
		for _, s := range q.sources {
			for ci, cn := range s.table.cols {
				items = append(items, Item{e: &Expr{kind: eCol, g: s.off + ci}, name: cn})
			}
		}
		q.items = items
	} else {
		for i := range q.items {
			it := &q.items[i]
			if it.alias != "" {
				it.name = it.alias
			} else if it.e.kind == eCol {
				it.name = it.e.name
			} else {
				it.name = "?"
			}
		}
	}
	return ""
}

type rec struct {
	vals []Value
	keys []Value
}

func encodeVals(vals []Value) string {
	var b strings.Builder
	for _, v := range vals {
		switch v.k {
		case kNull:
			b.WriteByte('N')
		case kInt:
			b.WriteByte('I')
			b.WriteString(strconv.FormatInt(v.i, 10))
			b.WriteByte(';')
		default:
			b.WriteByte('T')
			b.WriteString(strconv.Itoa(len(v.s)))
			b.WriteByte(':')
			b.WriteString(v.s)
		}
	}
	return b.String()
}

func showVal(v Value) string {
	switch v.k {
	case kNull:
		return "NULL"
	case kInt:
		return strconv.FormatInt(v.i, 10)
	case kText:
		return v.s
	}
	if v.i != 0 {
		return "1"
	}
	return "0"
}

func run(q *Query) ([]string, []rec) {
	W := 0
	for _, s := range q.sources {
		W += len(s.table.cols)
	}
	s0 := q.sources[0]
	var rows [][]Value
	for _, tr := range s0.table.rows {
		r := make([]Value, W)
		copy(r[s0.off:], tr)
		rows = append(rows, r)
	}
	for _, j := range q.joins {
		src := q.sources[j.src]
		var next [][]Value
		scratch := make([]Value, W)
		for _, r := range rows {
			matched := false
			for _, tr := range src.table.rows {
				copy(scratch, r)
				copy(scratch[src.off:], tr)
				if tri(j.on.eval(scratch, nil)) == 1 {
					matched = true
					nr := make([]Value, W)
					copy(nr, scratch)
					next = append(next, nr)
				}
			}
			if !matched && j.left {
				nr := make([]Value, W)
				copy(nr, r)
				next = append(next, nr)
			}
		}
		rows = next
	}
	if q.where != nil {
		var f [][]Value
		for _, r := range rows {
			if tri(q.where.eval(r, nil)) == 1 {
				f = append(f, r)
			}
		}
		rows = f
	}

	grouped := len(q.groupRefs) > 0 || q.having != nil || q.hasAgg
	var groups [][][]Value
	if !grouped {
		for _, r := range rows {
			groups = append(groups, [][]Value{r})
		}
	} else if len(q.groupRefs) == 0 {
		groups = [][][]Value{rows}
	} else {
		idx := map[string]int{}
		for _, r := range rows {
			kv := make([]Value, len(q.groupRefs))
			for i, g := range q.groupRefs {
				kv[i] = r[g.g]
			}
			key := encodeVals(kv)
			if gi, ok := idx[key]; ok {
				groups[gi] = append(groups[gi], r)
			} else {
				idx[key] = len(groups)
				groups = append(groups, [][]Value{r})
			}
		}
	}

	var recs []rec
	for _, g := range groups {
		var rep []Value
		if len(g) > 0 {
			rep = g[0]
		}
		if q.having != nil && tri(q.having.eval(rep, g)) != 1 {
			continue
		}
		vals := make([]Value, len(q.items))
		for i, it := range q.items {
			vals[i] = it.e.eval(rep, g)
		}
		keys := make([]Value, len(q.keys))
		for i, k := range q.keys {
			if k.alias >= 0 {
				keys[i] = vals[k.alias]
			} else {
				keys[i] = k.e.eval(rep, g)
			}
		}
		recs = append(recs, rec{vals, keys})
	}

	if q.distinct {
		seen := map[string]bool{}
		var out []rec
		for _, r := range recs {
			k := encodeVals(r.vals)
			if !seen[k] {
				seen[k] = true
				out = append(out, r)
			}
		}
		recs = out
	}

	if len(q.keys) > 0 {
		sort.SliceStable(recs, func(a, b int) bool {
			for i, k := range q.keys {
				c := cmpVal(recs[a].keys[i], recs[b].keys[i])
				if k.desc {
					c = -c
				}
				if c != 0 {
					return c < 0
				}
			}
			return false
		})
	}

	st := int64(0)
	if q.offset > 0 {
		st = q.offset
	}
	n := int64(len(recs))
	if st > n {
		st = n
	}
	end := n
	if q.hasLimit && st+q.limit < end {
		end = st + q.limit
	}
	recs = recs[st:end]

	names := make([]string, len(q.items))
	for i, it := range q.items {
		names[i] = it.name
	}
	return names, recs
}

func main() {
	sc := bufio.NewScanner(os.Stdin)
	sc.Buffer(make([]byte, 1<<20), 1<<27)
	var lines []string
	for sc.Scan() {
		lines = append(lines, strings.TrimRight(sc.Text(), "\r"))
	}
	w := bufio.NewWriter(os.Stdout)
	defer w.Flush()

	idx := 0
	for idx < len(lines) {
		l := lines[idx]
		if strings.TrimSpace(l) == "" {
			idx++
			continue
		}
		if !strings.HasPrefix(l, "table ") {
			break
		}
		f := strings.Fields(l)
		t := &Table{name: f[1]}
		n, _ := strconv.Atoi(f[2])
		cf := ""
		if idx+1 < len(lines) {
			cf = lines[idx+1]
		}
		for _, c := range strings.Fields(cf) {
			parts := strings.SplitN(c, ":", 2)
			t.cols = append(t.cols, parts[0])
			t.isInt = append(t.isInt, len(parts) > 1 && parts[1] == "int")
		}
		idx += 2
		for r := 0; r < n; r++ {
			line := ""
			if idx < len(lines) {
				line = lines[idx]
			}
			idx++
			parts := strings.Split(line, "|")
			row := make([]Value, len(t.cols))
			for c := range t.cols {
				s := ""
				if c < len(parts) {
					s = parts[c]
				}
				if s == "" {
					row[c] = Value{}
				} else if t.isInt[c] {
					v, _ := strconv.ParseInt(s, 10, 64)
					row[c] = Value{k: kInt, i: v}
				} else {
					row[c] = Value{k: kText, s: s}
				}
			}
			t.rows = append(t.rows, row)
		}
		tables[t.name] = t
	}

	qn := 0
	for ; idx < len(lines); idx++ {
		l := lines[idx]
		if strings.TrimSpace(l) == "" {
			continue
		}
		qn++
		fmt.Fprintf(w, "query %d\n", qn)
		q := parseQuery(l)
		if msg := prepare(q); msg != "" {
			fmt.Fprintln(w, msg)
			continue
		}
		names, recs := run(q)
		fmt.Fprintln(w, strings.Join(names, "|"))
		for _, r := range recs {
			parts := make([]string, len(r.vals))
			for i, v := range r.vals {
				parts[i] = showVal(v)
			}
			fmt.Fprintln(w, strings.Join(parts, "|"))
		}
		fmt.Fprintf(w, "(%d rows)\n", len(recs))
	}
}
```