```go
package main

import (
	"bufio"
	"io"
	"os"
	"strconv"
	"strings"
)

const (
	kNum = iota
	kStr
	kRef
	kRange
	kRefErr
	kBin
	kNeg
	kParen
	kFunc
	kBoolLit
)

type Ref struct {
	col, row   int
	cabs, rabs bool
}

type Node struct {
	k      int
	lit    string
	r1, r2 Ref
	args   []*Node
}

const (
	cNum = iota
	cText
	cFormula
	cBool
)

type Cell struct {
	kind int
	num  int64
	text string
	ast  *Node
}

const (
	vEmpty = iota
	vNum
	vText
	vErr
	vBool
)

type Value struct {
	k int
	n int64
	s string
}

var (
	sheet  = map[int]*Cell{}
	out    *bufio.Writer
	cx     *evalCtx
	errRef = Value{k: vErr, s: "#REF!"}
	errVal = Value{k: vErr, s: "#VALUE!"}
	errDiv = Value{k: vErr, s: "#DIV/0!"}
	errCyc = Value{k: vErr, s: "#CYCLE!"}
)

func key(r Ref) int { return r.col*1000 + r.row }

func isLetter(c byte) bool { return (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') }
func isDigit(c byte) bool  { return c >= '0' && c <= '9' }

func parseRef(w string) (Ref, bool) {
	var r Ref
	i := 0
	if i < len(w) && w[i] == '$' {
		r.cabs = true
		i++
	}
	if i >= len(w) || !isLetter(w[i]) {
		return r, false
	}
	c := w[i]
	if c >= 'a' {
		c -= 32
	}
	r.col = int(c - 'A')
	i++
	if i < len(w) && w[i] == '$' {
		r.rabs = true
		i++
	}
	rest := w[i:]
	if len(rest) == 0 || len(rest) > 3 || rest[0] == '0' {
		return r, false
	}
	for j := 0; j < len(rest); j++ {
		if !isDigit(rest[j]) {
			return r, false
		}
	}
	n, _ := strconv.Atoi(rest)
	if n < 1 || n > 999 {
		return r, false
	}
	r.row = n
	return r, true
}

const (
	tNum = iota
	tStr
	tRef
	tRefErr
	tName
	tOp
)

type token struct {
	k   int
	s   string
	ref Ref
}

func tokenize(s string) ([]token, bool) {
	var toks []token
	i := 0
	for i < len(s) {
		c := s[i]
		if c == ' ' {
			i++
			continue
		}
		if c == '"' {
			j := strings.IndexByte(s[i+1:], '"')
			if j < 0 {
				return nil, false
			}
			toks = append(toks, token{k: tStr, s: s[i+1 : i+1+j]})
			i += j + 2
			continue
		}
		if c == '#' {
			if !strings.HasPrefix(s[i:], "#REF!") {
				return nil, false
			}
			toks = append(toks, token{k: tRefErr})
			i += 5
			continue
		}
		if i+1 < len(s) {
			two := s[i : i+2]
			if two == "<>" || two == "<=" || two == ">=" {
				toks = append(toks, token{k: tOp, s: two})
				i += 2
				continue
			}
		}
		if strings.IndexByte("+-*/&=<>(),:", c) >= 0 {
			toks = append(toks, token{k: tOp, s: s[i : i+1]})
			i++
			continue
		}
		if isLetter(c) || isDigit(c) || c == '$' {
			j := i
			for j < len(s) && (isLetter(s[j]) || isDigit(s[j]) || s[j] == '$') {
				j++
			}
			w := s[i:j]
			i = j
			allDigits := true
			for x := 0; x < len(w); x++ {
				if !isDigit(w[x]) {
					allDigits = false
					break
				}
			}
			if allDigits {
				if len(w) > 15 {
					return nil, false
				}
				toks = append(toks, token{k: tNum, s: w})
			} else if r, ok := parseRef(w); ok {
				toks = append(toks, token{k: tRef, ref: r})
			} else {
				toks = append(toks, token{k: tName, s: strings.ToUpper(w)})
			}
			continue
		}
		return nil, false
	}
	return toks, true
}

type parser struct {
	toks []token
	pos  int
}

func (p *parser) at(d int) token {
	if p.pos+d < len(p.toks) {
		return p.toks[p.pos+d]
	}
	return token{k: -1}
}

func (p *parser) isOp(d int, s string) bool {
	t := p.at(d)
	return t.k == tOp && t.s == s
}

func bin(op string, l, r *Node) *Node {
	return &Node{k: kBin, lit: op, args: []*Node{l, r}}
}

func (p *parser) comparison() (*Node, bool) {
	l, ok := p.concat()
	if !ok {
		return nil, false
	}
	t := p.at(0)
	if t.k == tOp {
		switch t.s {
		case "=", "<>", "<", "<=", ">", ">=":
			p.pos++
			r, ok := p.concat()
			if !ok {
				return nil, false
			}
			return bin(t.s, l, r), true
		}
	}
	return l, true
}

func (p *parser) concat() (*Node, bool) {
	l, ok := p.sum()
	if !ok {
		return nil, false
	}
	for p.isOp(0, "&") {
		p.pos++
		r, ok := p.sum()
		if !ok {
			return nil, false
		}
		l = bin("&", l, r)
	}
	return l, true
}

func (p *parser) sum() (*Node, bool) {
	l, ok := p.product()
	if !ok {
		return nil, false
	}
	for p.isOp(0, "+") || p.isOp(0, "-") {
		op := p.at(0).s
		p.pos++
		r, ok := p.product()
		if !ok {
			return nil, false
		}
		l = bin(op, l, r)
	}
	return l, true
}

func (p *parser) product() (*Node, bool) {
	l, ok := p.unary()
	if !ok {
		return nil, false
	}
	for p.isOp(0, "*") || p.isOp(0, "/") {
		op := p.at(0).s
		p.pos++
		r, ok := p.unary()
		if !ok {
			return nil, false
		}
		l = bin(op, l, r)
	}
	return l, true
}

func (p *parser) unary() (*Node, bool) {
	if p.isOp(0, "-") {
		p.pos++
		x, ok := p.unary()
		if !ok {
			return nil, false
		}
		return &Node{k: kNeg, args: []*Node{x}}, true
	}
	return p.primary()
}

func (p *parser) primary() (*Node, bool) {
	t := p.at(0)
	switch t.k {
	case tNum:
		p.pos++
		return &Node{k: kNum, lit: t.s}, true
	case tStr:
		p.pos++
		return &Node{k: kStr, lit: t.s}, true
	case tRef:
		p.pos++
		return &Node{k: kRef, r1: t.ref}, true
	case tRefErr:
		p.pos++
		return &Node{k: kRefErr}, true
	case tOp:
		if t.s == "(" {
			p.pos++
			in, ok := p.comparison()
			if !ok || !p.isOp(0, ")") {
				return nil, false
			}
			p.pos++
			return &Node{k: kParen, args: []*Node{in}}, true
		}
	case tName:
		if t.s == "TRUE" || t.s == "FALSE" {
			p.pos++
			return &Node{k: kBoolLit, lit: t.s}, true
		}
		if p.isOp(1, "(") {
			switch t.s {
			case "IF":
				p.pos += 2
				return p.ifArgs()
			case "SUM", "MIN", "MAX", "COUNT":
				p.pos += 2
				return p.aggArgs(t.s)
			case "NOT":
				p.pos += 2
				return p.notArgs()
			}
		}
	}
	return nil, false
}

func (p *parser) notArgs() (*Node, bool) {
	a, ok := p.comparison()
	if !ok {
		return nil, false
	}
	if !p.isOp(0, ")") {
		return nil, false
	}
	p.pos++
	return &Node{k: kFunc, lit: "NOT", args: []*Node{a}}, true
}

func (p *parser) ifArgs() (*Node, bool) {
	var args []*Node
	for i := 0; i < 3; i++ {
		if i > 0 {
			if !p.isOp(0, ",") {
				return nil, false
			}
			p.pos++
		}
		a, ok := p.comparison()
		if !ok {
			return nil, false
		}
		args = append(args, a)
	}
	if !p.isOp(0, ")") {
		return nil, false
	}
	p.pos++
	return &Node{k: kFunc, lit: "IF", args: args}, true
}

func (p *parser) arg() (*Node, bool) {
	t := p.at(0)
	if t.k == tRef && p.isOp(1, ":") && p.at(2).k == tRef {
		r2 := p.at(2).ref
		p.pos += 3
		return &Node{k: kRange, r1: t.ref, r2: r2}, true
	}
	return p.comparison()
}

func (p *parser) aggArgs(name string) (*Node, bool) {
	var args []*Node
	for {
		a, ok := p.arg()
		if !ok {
			return nil, false
		}
		args = append(args, a)
		if p.isOp(0, ",") {
			p.pos++
			continue
		}
		break
	}
	if !p.isOp(0, ")") {
		return nil, false
	}
	p.pos++
	return &Node{k: kFunc, lit: name, args: args}, true
}

func parseFormula(s string) (*Node, bool) {
	toks, ok := tokenize(s[1:])
	if !ok {
		return nil, false
	}
	p := &parser{toks: toks}
	n, ok := p.comparison()
	if !ok || p.pos != len(p.toks) {
		return nil, false
	}
	return n, true
}

// ---------- printing ----------

func writeRef(sb *strings.Builder, r Ref) {
	if r.cabs {
		sb.WriteByte('$')
	}
	sb.WriteByte(byte('A' + r.col))
	if r.rabs {
		sb.WriteByte('$')
	}
	sb.WriteString(strconv.Itoa(r.row))
}

func printNode(sb *strings.Builder, n *Node) {
	switch n.k {
	case kNum:
		sb.WriteString(n.lit)
	case kStr:
		sb.WriteByte('"')
		sb.WriteString(n.lit)
		sb.WriteByte('"')
	case kRef:
		writeRef(sb, n.r1)
	case kRange:
		writeRef(sb, n.r1)
		sb.WriteByte(':')
		writeRef(sb, n.r2)
	case kRefErr:
		sb.WriteString("#REF!")
	case kBoolLit:
		sb.WriteString(n.lit)
	case kParen:
		sb.WriteByte('(')
		printNode(sb, n.args[0])
		sb.WriteByte(')')
	case kNeg:
		sb.WriteByte('-')
		printNode(sb, n.args[0])
	case kBin:
		printNode(sb, n.args[0])
		sb.WriteString(n.lit)
		printNode(sb, n.args[1])
	case kFunc:
		sb.WriteString(n.lit)
		sb.WriteByte('(')
		for i, a := range n.args {
			if i > 0 {
				sb.WriteByte(',')
			}
			printNode(sb, a)
		}
		sb.WriteByte(')')
	}
}

// ---------- reference adjustment ----------

func shiftRef(r Ref, dc, dr int) (Ref, bool) {
	nc, nr := r.col, r.row
	if !r.cabs {
		nc += dc
	}
	if !r.rabs {
		nr += dr
	}
	if nc < 0 || nc > 25 || nr < 1 || nr > 999 {
		return r, false
	}
	r.col, r.row = nc, nr
	return r, true
}

func copyAdjust(n *Node, dc, dr int) *Node {
	m := &Node{k: n.k, lit: n.lit}
	switch n.k {
	case kRef:
		if r, ok := shiftRef(n.r1, dc, dr); ok {
			m.r1 = r
		} else {
			m.k = kRefErr
		}
	case kRange:
		r1, ok1 := shiftRef(n.r1, dc, dr)
		r2, ok2 := shiftRef(n.r2, dc, dr)
		if ok1 && ok2 {
			m.r1, m.r2 = r1, r2
		} else {
			m.k = kRefErr
		}
	default:
		for _, a := range n.args {
			m.args = append(m.args, copyAdjust(a, dc, dr))
		}
	}
	return m
}

func insertAdj(n *Node, N int) {
	switch n.k {
	case kRef:
		if n.r1.row >= N {
			n.r1.row++
			if n.r1.row == 1000 {
				n.k = kRefErr
			}
		}
	case kRange:
		a, b := n.r1.row, n.r2.row
		if a >= N {
			a++
		}
		if b >= N {
			b++
		}
		if a == 1000 || b == 1000 {
			n.k = kRefErr
		} else {
			n.r1.row, n.r2.row = a, b
		}
	default:
		for _, a := range n.args {
			insertAdj(a, N)
		}
	}
}

func adjCorner(r, o, N int) int {
	if r > N {
		return r - 1
	}
	if r < N {
		return r
	}
	if o > N {
		return N
	}
	return N - 1
}

func deleteAdj(n *Node, N int) {
	switch n.k {
	case kRef:
		if n.r1.row == N {
			n.k = kRefErr
		} else if n.r1.row > N {
			n.r1.row--
		}
	case kRange:
		a, b := n.r1.row, n.r2.row
		if a == N && b == N {
			n.k = kRefErr
			return
		}
		na := adjCorner(a, b, N)
		nb := adjCorner(b, a, N)
		n.r1.row, n.r2.row = na, nb
	default:
		for _, a := range n.args {
			deleteAdj(a, N)
		}
	}
}

// ---------- evaluation ----------

type evalCtx struct {
	memo  map[int]Value
	tidx  map[int]int
	low   map[int]int
	onstk map[int]bool
	stk   []int
	cnt   int
	cyc   map[int]bool
	deps  map[int][]int
}

func newCtx() *evalCtx {
	return &evalCtx{
		memo:  map[int]Value{},
		tidx:  map[int]int{},
		low:   map[int]int{},
		onstk: map[int]bool{},
		cyc:   map[int]bool{},
		deps:  map[int][]int{},
	}
}

func rectOf(a, b Ref) (int, int, int, int) {
	return min(a.col, b.col), max(a.col, b.col), min(a.row, b.row), max(a.row, b.row)
}

func walkDeps(n *Node, res *[]int) {
	switch n.k {
	case kRef:
		k := key(n.r1)
		if c, ok := sheet[k]; ok && c.kind == cFormula {
			*res = append(*res, k)
		}
	case kRange:
		c1, c2, r1, r2 := rectOf(n.r1, n.r2)
		area := (c2 - c1 + 1) * (r2 - r1 + 1)
		if area <= len(sheet) {
			for col := c1; col <= c2; col++ {
				for row := r1; row <= r2; row++ {
					k := col*1000 + row
					if c, ok := sheet[k]; ok && c.kind == cFormula {
						*res = append(*res, k)
					}
				}
			}
		} else {
			for k, c := range sheet {
				if c.kind != cFormula {
					continue
				}
				col, row := k/1000, k%1000
				if col >= c1 && col <= c2 && row >= r1 && row <= r2 {
					*res = append(*res, k)
				}
			}
		}
	default:
		for _, a := range n.args {
			walkDeps(a, res)
		}
	}
}

func (c *evalCtx) depsOf(v int) []int {
	if d, ok := c.deps[v]; ok {
		return d
	}
	var res []int
	walkDeps(sheet[v].ast, &res)
	c.deps[v] = res
	return res
}

func (c *evalCtx) strong(v int) {
	c.tidx[v] = c.cnt
	c.low[v] = c.cnt
	c.cnt++
	c.stk = append(c.stk, v)
	c.onstk[v] = true
	for _, w := range c.depsOf(v) {
		if _, seen := c.tidx[w]; !seen {
			c.strong(w)
			if c.low[w] < c.low[v] {
				c.low[v] = c.low[w]
			}
		} else if c.onstk[w] {
			if c.tidx[w] < c.low[v] {
				c.low[v] = c.tidx[w]
			}
		}
	}
	if c.low[v] == c.tidx[v] {
		var members []int
		for {
			m := c.stk[len(c.stk)-1]
			c.stk = c.stk[:len(c.stk)-1]
			c.onstk[m] = false
			members = append(members, m)
			if m == v {
				break
			}
		}
		cyclic := len(members) > 1
		if !cyclic {
			for _, w := range c.depsOf(v) {
				if w == v {
					cyclic = true
					break
				}
			}
		}
		for _, m := range members {
			c.cyc[m] = cyclic
		}
	}
}

func cellValue(k int) Value {
	c := sheet[k]
	if c == nil {
		return Value{}
	}
	switch c.kind {
	case cNum:
		return Value{k: vNum, n: c.num}
	case cText:
		return Value{k: vText, s: c.text}
	case cBool:
		return Value{k: vBool, n: c.num}
	}
	if _, ok := cx.cyc[k]; !ok {
		cx.strong(k)
	}
	if cx.cyc[k] {
		return errCyc
	}
	if m, ok := cx.memo[k]; ok {
		return m
	}
	res := evalNode(c.ast)
	if res.k == vEmpty {
		res = Value{k: vNum}
	}
	cx.memo[k] = res
	return res
}

func boolStr(v Value) string {
	if v.n != 0 {
		return "TRUE"
	}
	return "FALSE"
}

func strOf(v Value) string {
	switch v.k {
	case vNum:
		return strconv.FormatInt(v.n, 10)
	case vText:
		return v.s
	case vBool:
		return boolStr(v)
	}
	return ""
}

func evalNode(n *Node) Value {
	switch n.k {
	case kNum:
		x, _ := strconv.ParseInt(n.lit, 10, 64)
		return Value{k: vNum, n: x}
	case kStr:
		return Value{k: vText, s: n.lit}
	case kBoolLit:
		if n.lit == "TRUE" {
			return Value{k: vBool, n: 1}
		}
		return Value{k: vBool, n: 0}
	case kRef:
		return cellValue(key(n.r1))
	case kRefErr:
		return errRef
	case kParen:
		return evalNode(n.args[0])
	case kNeg:
		v := evalNode(n.args[0])
		switch v.k {
		case vErr:
			return v
		case vText:
			return errVal
		case vEmpty:
			return Value{k: vNum}
		}
		return Value{k: vNum, n: -v.n}
	case kBin:
		return evalBin(n)
	case kFunc:
		switch n.lit {
		case "IF":
			return evalIf(n)
		case "NOT":
			return evalNot(n)
		}
		return evalAgg(n)
	}
	return errVal
}

func fillEmpty(x, other Value) Value {
	if x.k != vEmpty {
		return x
	}
	switch other.k {
	case vNum:
		return Value{k: vNum}
	case vBool:
		return Value{k: vBool}
	}
	return Value{k: vText}
}

func evalBin(n *Node) Value {
	op := n.lit
	l := evalNode(n.args[0])
	if l.k == vErr {
		return l
	}
	r := evalNode(n.args[1])
	if r.k == vErr {
		return r
	}
	switch op {
	case "&":
		return Value{k: vText, s: strOf(l) + strOf(r)}
	case "=", "<>", "<", "<=", ">", ">=":
		var c int
		if !(l.k == vEmpty && r.k == vEmpty) {
			l = fillEmpty(l, r)
			r = fillEmpty(r, l)
			switch {
			case l.k == vNum && r.k == vNum:
				if l.n < r.n {
					c = -1
				} else if l.n > r.n {
					c = 1
				}
			case l.k == vText && r.k == vText:
				c = strings.Compare(l.s, r.s)
			case l.k == vBool && r.k == vBool:
				if l.n < r.n {
					c = -1
				} else if l.n > r.n {
					c = 1
				}
			default:
				return errVal
			}
		}
		var ok bool
		switch op {
		case "=":
			ok = c == 0
		case "<>":
			ok = c != 0
		case "<":
			ok = c < 0
		case "<=":
			ok = c <= 0
		case ">":
			ok = c > 0
		case ">=":
			ok = c >= 0
		}
		if ok {
			return Value{k: vBool, n: 1}
		}
		return Value{k: vBool, n: 0}
	}
	if l.k == vText || r.k == vText {
		return errVal
	}
	a, b := l.n, r.n
	switch op {
	case "+":
		return Value{k: vNum, n: a + b}
	case "-":
		return Value{k: vNum, n: a - b}
	case "*":
		return Value{k: vNum, n: a * b}
	default:
		if b == 0 {
			return errDiv
		}
		return Value{k: vNum, n: a / b}
	}
}

func evalIf(n *Node) Value {
	c := evalNode(n.args[0])
	switch c.k {
	case vErr:
		return c
	case vText:
		return errVal
	}
	if c.k == vEmpty || c.n == 0 {
		return evalNode(n.args[2])
	}
	return evalNode(n.args[1])
}

func evalNot(n *Node) Value {
	v := evalNode(n.args[0])
	switch v.k {
	case vErr:
		return v
	case vText:
		return errVal
	case vEmpty:
		return Value{k: vBool, n: 1}
	}
	if v.n == 0 {
		return Value{k: vBool, n: 1}
	}
	return Value{k: vBool, n: 0}
}

func evalAgg(n *Node) Value {
	var cnt, sum, mn, mx int64
	process := func(v Value) (Value, bool) {
		if v.k == vErr {
			return v, true
		}
		if v.k == vNum {
			if cnt == 0 {
				mn, mx = v.n, v.n
			} else {
				mn = min(mn, v.n)
				mx = max(mx, v.n)
			}
			sum += v.n
			cnt++
		}
		return Value{}, false
	}
	for _, a := range n.args {
		if a.k == kRange {
			c1, c2, r1, r2 := rectOf(a.r1, a.r2)
			for row := r1; row <= r2; row++ {
				for col := c1; col <= c2; col++ {
					if ev, stop := process(cellValue(col*1000 + row)); stop {
						return ev
					}
				}
			}
		} else {
			if ev, stop := process(evalNode(a)); stop {
				return ev
			}
		}
	}
	switch n.lit {
	case "SUM":
		return Value{k: vNum, n: sum}
	case "MIN":
		if cnt == 0 {
			return Value{k: vNum}
		}
		return Value{k: vNum, n: mn}
	case "MAX":
		if cnt == 0 {
			return Value{k: vNum}
		}
		return Value{k: vNum, n: mx}
	default:
		return Value{k: vNum, n: cnt}
	}
}

func valueString(v Value) string {
	switch v.k {
	case vNum:
		return strconv.FormatInt(v.n, 10)
	case vText, vErr:
		return v.s
	case vBool:
		return boolStr(v)
	}
	return ""
}

// ---------- commands ----------

func parseNumLit(s string) (int64, bool) {
	t := s
	if strings.HasPrefix(t, "-") {
		t = t[1:]
	}
	if len(t) < 1 || len(t) > 15 {
		return 0, false
	}
	for i := 0; i < len(t); i++ {
		if !isDigit(t[i]) {
			return 0, false
		}
	}
	n, _ := strconv.ParseInt(s, 10, 64)
	return n, true
}

func cmdSet(name, content string) {
	r, ok := parseRef(name)
	if !ok || len(content) == 0 {
		return
	}
	var c *Cell
	if content[0] == '=' {
		ast, ok := parseFormula(content)
		if !ok {
			out.WriteString("error: bad formula\n")
			return
		}
		c = &Cell{kind: cFormula, ast: ast}
	} else if strings.EqualFold(content, "true") {
		c = &Cell{kind: cBool, num: 1}
	} else if strings.EqualFold(content, "false") {
		c = &Cell{kind: cBool, num: 0}
	} else if n, ok := parseNumLit(content); ok {
		c = &Cell{kind: cNum, num: n}
	} else {
		c = &Cell{kind: cText, text: content}
	}
	sheet[key(r)] = c
}

func cmdClear(name string) {
	r, ok := parseRef(name)
	if !ok {
		return
	}
	delete(sheet, key(r))
}

func cmdGet(name string) {
	r, _ := parseRef(name)
	k := key(r)
	cx = newCtx()
	if sheet[k] == nil {
		out.WriteString("(empty)\n")
		return
	}
	out.WriteString(valueString(cellValue(k)) + "\n")
}

func cmdFormula(name string) {
	r, _ := parseRef(name)
	c := sheet[key(r)]
	if c == nil {
		out.WriteString("(empty)\n")
		return
	}
	switch c.kind {
	case cNum:
		out.WriteString(strconv.FormatInt(c.num, 10) + "\n")
	case cText:
		out.WriteString(c.text + "\n")
	case cBool:
		if c.num != 0 {
			out.WriteString("TRUE\n")
		} else {
			out.WriteString("FALSE\n")
		}
	case cFormula:
		var sb strings.Builder
		sb.WriteByte('=')
		printNode(&sb, c.ast)
		out.WriteString(sb.String() + "\n")
	}
}

func cmdShow(arg string) {
	i := strings.IndexByte(arg, ':')
	if i < 0 {
		return
	}
	a, _ := parseRef(arg[:i])
	b, _ := parseRef(arg[i+1:])
	c1, c2, r1, r2 := rectOf(a, b)
	cx = newCtx()
	for row := r1; row <= r2; row++ {
		var sb strings.Builder
		for col := c1; col <= c2; col++ {
			if col > c1 {
				sb.WriteByte('|')
			}
			k := col*1000 + row
			if sheet[k] != nil {
				sb.WriteString(valueString(cellValue(k)))
			}
		}
		sb.WriteByte('\n')
		out.WriteString(sb.String())
	}
}

func cmdCopy(a, b string) {
	da, ok1 := parseRef(a)
	db, ok2 := parseRef(b)
	if !ok1 || !ok2 {
		return
	}
	src := sheet[key(da)]
	if src == nil {
		delete(sheet, key(db))
		return
	}
	nc := *src
	if nc.kind == cFormula {
		nc.ast = copyAdjust(src.ast, db.col-da.col, db.row-da.row)
	}
	sheet[key(db)] = &nc
}

func cmdInsert(N int) {
	for k := range sheet {
		if k%1000 == 999 {
			out.WriteString("error: sheet full\n")
			return
		}
	}
	ns := make(map[int]*Cell, len(sheet))
	for k, c := range sheet {
		col, row := k/1000, k%1000
		if row >= N {
			row++
		}
		ns[col*1000+row] = c
	}
	sheet = ns
	for _, c := range sheet {
		if c.kind == cFormula {
			insertAdj(c.ast, N)
		}
	}
}

func cmdDelete(N int) {
	ns := make(map[int]*Cell, len(sheet))
	for k, c := range sheet {
		col, row := k/1000, k%1000
		if row == N {
			continue
		}
		if row > N {
			row--
		}
		ns[col*1000+row] = c
	}
	sheet = ns
	for _, c := range sheet {
		if c.kind == cFormula {
			deleteAdj(c.ast, N)
		}
	}
}

func handle(line string) {
	if strings.HasPrefix(line, "set ") {
		parts := strings.SplitN(line, " ", 3)
		if len(parts) < 3 {
			return
		}
		cmdSet(parts[1], parts[2])
		return
	}
	f := strings.Fields(line)
	if len(f) == 0 {
		return
	}
	switch f[0] {
	case "clear":
		if len(f) >= 2 {
			cmdClear(f[1])
		}
	case "get":
		if len(f) >= 2 {
			cmdGet(f[1])
		}
	case "formula":
		if len(f) >= 2 {
			cmdFormula(f[1])
		}
	case "show":
		if len(f) >= 2 {
			cmdShow(f[1])
		}
	case "copy":
		if len(f) >= 3 {
			cmdCopy(f[1], f[2])
		}
	case "insert":
		if len(f) >= 2 {
			n, _ := strconv.Atoi(f[1])
			cmdInsert(n)
		}
	case "delete":
		if len(f) >= 2 {
			n, _ := strconv.Atoi(f[1])
			cmdDelete(n)
		}
	}
}

func main() {
	data, _ := io.ReadAll(os.Stdin)
	out = bufio.NewWriter(os.Stdout)
	defer out.Flush()
	for _, line := range strings.Split(string(data), "\n") {
		line = strings.TrimRight(line, "\r")
		if strings.TrimSpace(line) == "" {
			continue
		}
		handle(line)
	}
}
```