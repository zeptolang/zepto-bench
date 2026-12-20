```go
package main

import (
	"bufio"
	"os"
	"strconv"
	"strings"
)

const (
	cNum = iota
	cText
	cForm
	cBool
)

const (
	vEmpty = iota
	vNum
	vText
	vErr
	vBool
)

type Val struct {
	k int
	n int64
	s string
}

func errV(s string) Val { return Val{k: vErr, s: s} }
func numV(n int64) Val  { return Val{k: vNum, n: n} }
func boolV(b bool) Val {
	if b {
		return Val{k: vBool, n: 1}
	}
	return Val{k: vBool, n: 0}
}

const (
	nNum = iota
	nStr
	nRef
	nRange
	nErrRef
	nUn
	nBin
	nParen
	nCall
	nBool
)

type Node struct {
	kind     int
	op       string
	text     string
	num      int64
	c, r     int
	ac, ar   bool
	c2, r2   int
	ac2, ar2 bool
	args     []*Node
}

type Cell struct {
	kind   int
	num    int64
	text   string
	ast    *Node
	pc, pr int
	idx    int
	cyc    bool
	memoOK bool
	memo   Val
}

var grid [26][1000]*Cell
var occ []*Cell
var dirty = true

const (
	tkNum = iota
	tkStr
	tkRef
	tkErrRef
	tkIdent
	tkOp
	tkLP
	tkRP
	tkComma
	tkColon
	tkBool
)

type tok struct {
	k      int
	s      string
	c, r   int
	ac, ar bool
}

func isLetter(b byte) bool { return (b >= 'a' && b <= 'z') || (b >= 'A' && b <= 'Z') }
func isDigit(b byte) bool  { return b >= '0' && b <= '9' }
func upperB(b byte) byte {
	if b >= 'a' && b <= 'z' {
		return b - 32
	}
	return b
}

func parseRefWord(w string) (tok, bool) {
	var t tok
	t.k = tkRef
	i := 0
	if i < len(w) && w[i] == '$' {
		t.ac = true
		i++
	}
	if i >= len(w) || !isLetter(w[i]) {
		return tok{}, false
	}
	t.c = int(upperB(w[i]) - 'A')
	i++
	if i < len(w) && w[i] == '$' {
		t.ar = true
		i++
	}
	rest := w[i:]
	if len(rest) == 0 || len(rest) > 3 || rest[0] == '0' {
		return tok{}, false
	}
	for j := 0; j < len(rest); j++ {
		if !isDigit(rest[j]) {
			return tok{}, false
		}
	}
	v, _ := strconv.Atoi(rest)
	if v < 1 || v > 999 {
		return tok{}, false
	}
	t.r = v
	return t, true
}

func classify(w string) (tok, bool) {
	allDig := true
	for j := 0; j < len(w); j++ {
		if !isDigit(w[j]) {
			allDig = false
			break
		}
	}
	if allDig {
		if len(w) > 15 {
			return tok{}, false
		}
		return tok{k: tkNum, s: w}, true
	}
	if t, ok := parseRefWord(w); ok {
		return t, true
	}
	allLet := true
	for j := 0; j < len(w); j++ {
		if !isLetter(w[j]) {
			allLet = false
			break
		}
	}
	if allLet {
		up := strings.ToUpper(w)
		switch up {
		case "SUM", "MIN", "MAX", "COUNT", "IF", "NOT":
			return tok{k: tkIdent, s: up}, true
		case "TRUE", "FALSE":
			return tok{k: tkBool, s: up}, true
		}
	}
	return tok{}, false
}

func tokenize(s string) ([]tok, bool) {
	var out []tok
	i := 0
	for i < len(s) {
		ch := s[i]
		switch {
		case ch == ' ':
			i++
		case ch == '"':
			j := strings.IndexByte(s[i+1:], '"')
			if j < 0 {
				return nil, false
			}
			out = append(out, tok{k: tkStr, s: s[i+1 : i+1+j]})
			i = i + 1 + j + 1
		case ch == '#':
			if !strings.HasPrefix(s[i:], "#REF!") {
				return nil, false
			}
			out = append(out, tok{k: tkErrRef})
			i += 5
		case isLetter(ch) || isDigit(ch) || ch == '$':
			j := i
			for j < len(s) && (isLetter(s[j]) || isDigit(s[j]) || s[j] == '$') {
				j++
			}
			t, ok := classify(s[i:j])
			if !ok {
				return nil, false
			}
			out = append(out, t)
			i = j
		case ch == '<':
			if i+1 < len(s) && s[i+1] == '>' {
				out = append(out, tok{k: tkOp, s: "<>"})
				i += 2
			} else if i+1 < len(s) && s[i+1] == '=' {
				out = append(out, tok{k: tkOp, s: "<="})
				i += 2
			} else {
				out = append(out, tok{k: tkOp, s: "<"})
				i++
			}
		case ch == '>':
			if i+1 < len(s) && s[i+1] == '=' {
				out = append(out, tok{k: tkOp, s: ">="})
				i += 2
			} else {
				out = append(out, tok{k: tkOp, s: ">"})
				i++
			}
		case strings.IndexByte("+-*/&=", ch) >= 0:
			out = append(out, tok{k: tkOp, s: string([]byte{ch})})
			i++
		case ch == '(':
			out = append(out, tok{k: tkLP})
			i++
		case ch == ')':
			out = append(out, tok{k: tkRP})
			i++
		case ch == ',':
			out = append(out, tok{k: tkComma})
			i++
		case ch == ':':
			out = append(out, tok{k: tkColon})
			i++
		default:
			return nil, false
		}
	}
	return out, true
}

type parser struct {
	t []tok
	p int
}

func (ps *parser) cur() *tok {
	if ps.p < len(ps.t) {
		return &ps.t[ps.p]
	}
	return nil
}

func (ps *parser) isOp(s string) bool {
	t := ps.cur()
	return t != nil && t.k == tkOp && t.s == s
}

func (ps *parser) kind(k int) bool {
	t := ps.cur()
	return t != nil && t.k == k
}

func (ps *parser) expect(k int) bool {
	if ps.kind(k) {
		ps.p++
		return true
	}
	return false
}

func isCmp(s string) bool {
	switch s {
	case "=", "<>", "<", "<=", ">", ">=":
		return true
	}
	return false
}

func (ps *parser) comparison() *Node {
	l := ps.concat()
	if l == nil {
		return nil
	}
	t := ps.cur()
	if t != nil && t.k == tkOp && isCmp(t.s) {
		op := t.s
		ps.p++
		r := ps.concat()
		if r == nil {
			return nil
		}
		return &Node{kind: nBin, op: op, args: []*Node{l, r}}
	}
	return l
}

func (ps *parser) concat() *Node {
	l := ps.sum()
	if l == nil {
		return nil
	}
	for ps.isOp("&") {
		ps.p++
		r := ps.sum()
		if r == nil {
			return nil
		}
		l = &Node{kind: nBin, op: "&", args: []*Node{l, r}}
	}
	return l
}

func (ps *parser) sum() *Node {
	l := ps.product()
	if l == nil {
		return nil
	}
	for ps.isOp("+") || ps.isOp("-") {
		op := ps.cur().s
		ps.p++
		r := ps.product()
		if r == nil {
			return nil
		}
		l = &Node{kind: nBin, op: op, args: []*Node{l, r}}
	}
	return l
}

func (ps *parser) product() *Node {
	l := ps.unary()
	if l == nil {
		return nil
	}
	for ps.isOp("*") || ps.isOp("/") {
		op := ps.cur().s
		ps.p++
		r := ps.unary()
		if r == nil {
			return nil
		}
		l = &Node{kind: nBin, op: op, args: []*Node{l, r}}
	}
	return l
}

func (ps *parser) unary() *Node {
	if ps.isOp("-") {
		ps.p++
		x := ps.unary()
		if x == nil {
			return nil
		}
		return &Node{kind: nUn, op: "-", args: []*Node{x}}
	}
	return ps.primary()
}

func (ps *parser) arg() *Node {
	if ps.p+2 < len(ps.t) && ps.t[ps.p].k == tkRef && ps.t[ps.p+1].k == tkColon && ps.t[ps.p+2].k == tkRef {
		a := ps.t[ps.p]
		b := ps.t[ps.p+2]
		ps.p += 3
		return &Node{kind: nRange, c: a.c, r: a.r, ac: a.ac, ar: a.ar, c2: b.c, r2: b.r, ac2: b.ac, ar2: b.ar}
	}
	return ps.comparison()
}

func (ps *parser) primary() *Node {
	t := ps.cur()
	if t == nil {
		return nil
	}
	switch t.k {
	case tkNum:
		ps.p++
		v, _ := strconv.ParseInt(t.s, 10, 64)
		return &Node{kind: nNum, text: t.s, num: v}
	case tkStr:
		ps.p++
		return &Node{kind: nStr, text: t.s}
	case tkBool:
		ps.p++
		var v int64
		if t.s == "TRUE" {
			v = 1
		}
		return &Node{kind: nBool, num: v}
	case tkRef:
		ps.p++
		return &Node{kind: nRef, c: t.c, r: t.r, ac: t.ac, ar: t.ar}
	case tkErrRef:
		ps.p++
		return &Node{kind: nErrRef}
	case tkLP:
		ps.p++
		x := ps.comparison()
		if x == nil || !ps.expect(tkRP) {
			return nil
		}
		return &Node{kind: nParen, args: []*Node{x}}
	case tkIdent:
		name := t.s
		ps.p++
		if !ps.expect(tkLP) {
			return nil
		}
		if name == "IF" {
			var args []*Node
			for i := 0; i < 3; i++ {
				if i > 0 && !ps.expect(tkComma) {
					return nil
				}
				x := ps.comparison()
				if x == nil {
					return nil
				}
				args = append(args, x)
			}
			if !ps.expect(tkRP) {
				return nil
			}
			return &Node{kind: nCall, op: name, args: args}
		}
		if name == "NOT" {
			x := ps.comparison()
			if x == nil || !ps.expect(tkRP) {
				return nil
			}
			return &Node{kind: nCall, op: name, args: []*Node{x}}
		}
		var args []*Node
		x := ps.arg()
		if x == nil {
			return nil
		}
		args = append(args, x)
		for ps.kind(tkComma) {
			ps.p++
			x = ps.arg()
			if x == nil {
				return nil
			}
			args = append(args, x)
		}
		if !ps.expect(tkRP) {
			return nil
		}
		return &Node{kind: nCall, op: name, args: args}
	}
	return nil
}

func parseFormula(s string) *Node {
	toks, ok := tokenize(s)
	if !ok || len(toks) == 0 || toks[0].k != tkOp || toks[0].s != "=" {
		return nil
	}
	ps := &parser{t: toks, p: 1}
	n := ps.comparison()
	if n == nil || ps.p != len(toks) {
		return nil
	}
	return n
}

// ---------- printing ----------

func writeRef(sb *strings.Builder, c, r int, ac, ar bool) {
	if ac {
		sb.WriteByte('$')
	}
	sb.WriteByte(byte('A' + c))
	if ar {
		sb.WriteByte('$')
	}
	sb.WriteString(strconv.Itoa(r))
}

func writeNode(sb *strings.Builder, n *Node) {
	switch n.kind {
	case nNum:
		sb.WriteString(n.text)
	case nStr:
		sb.WriteByte('"')
		sb.WriteString(n.text)
		sb.WriteByte('"')
	case nBool:
		if n.num != 0 {
			sb.WriteString("TRUE")
		} else {
			sb.WriteString("FALSE")
		}
	case nRef:
		writeRef(sb, n.c, n.r, n.ac, n.ar)
	case nRange:
		writeRef(sb, n.c, n.r, n.ac, n.ar)
		sb.WriteByte(':')
		writeRef(sb, n.c2, n.r2, n.ac2, n.ar2)
	case nErrRef:
		sb.WriteString("#REF!")
	case nUn:
		sb.WriteString("-")
		writeNode(sb, n.args[0])
	case nBin:
		writeNode(sb, n.args[0])
		sb.WriteString(n.op)
		writeNode(sb, n.args[1])
	case nParen:
		sb.WriteByte('(')
		writeNode(sb, n.args[0])
		sb.WriteByte(')')
	case nCall:
		sb.WriteString(n.op)
		sb.WriteByte('(')
		for i, a := range n.args {
			if i > 0 {
				sb.WriteByte(',')
			}
			writeNode(sb, a)
		}
		sb.WriteByte(')')
	}
}

func formStr(n *Node) string {
	var sb strings.Builder
	sb.WriteByte('=')
	writeNode(&sb, n)
	return sb.String()
}

// ---------- adapting ----------

func errNode() *Node { return &Node{kind: nErrRef} }

func mapRefs(n *Node, f func(*Node) *Node) *Node {
	if n.kind == nRef || n.kind == nRange {
		return f(n)
	}
	m := *n
	if len(n.args) > 0 {
		m.args = make([]*Node, len(n.args))
		for i, a := range n.args {
			m.args[i] = mapRefs(a, f)
		}
	}
	return &m
}

func shiftC(c int, abs bool, d int) (int, bool) {
	if abs {
		return c, true
	}
	n := c + d
	return n, n >= 0 && n < 26
}

func shiftR(r int, abs bool, d int) (int, bool) {
	if abs {
		return r, true
	}
	n := r + d
	return n, n >= 1 && n <= 999
}

func adaptCopy(n *Node, dc, dr int) *Node {
	return mapRefs(n, func(x *Node) *Node {
		if x.kind == nRef {
			c, ok1 := shiftC(x.c, x.ac, dc)
			r, ok2 := shiftR(x.r, x.ar, dr)
			if !ok1 || !ok2 {
				return errNode()
			}
			return &Node{kind: nRef, c: c, r: r, ac: x.ac, ar: x.ar}
		}
		c1, ok1 := shiftC(x.c, x.ac, dc)
		r1, ok2 := shiftR(x.r, x.ar, dr)
		c2, ok3 := shiftC(x.c2, x.ac2, dc)
		r2, ok4 := shiftR(x.r2, x.ar2, dr)
		if !(ok1 && ok2 && ok3 && ok4) {
			return errNode()
		}
		return &Node{kind: nRange, c: c1, r: r1, ac: x.ac, ar: x.ar, c2: c2, r2: r2, ac2: x.ac2, ar2: x.ar2}
	})
}

func adaptInsert(n *Node, N int) *Node {
	return mapRefs(n, func(x *Node) *Node {
		if x.kind == nRef {
			r := x.r
			if r >= N {
				r++
			}
			if r == 1000 {
				return errNode()
			}
			return &Node{kind: nRef, c: x.c, r: r, ac: x.ac, ar: x.ar}
		}
		r1, r2 := x.r, x.r2
		if r1 >= N {
			r1++
		}
		if r2 >= N {
			r2++
		}
		if r1 == 1000 || r2 == 1000 {
			return errNode()
		}
		return &Node{kind: nRange, c: x.c, r: r1, ac: x.ac, ar: x.ar, c2: x.c2, r2: r2, ac2: x.ac2, ar2: x.ar2}
	})
}

func delRow(r, other, N int) int {
	if r > N {
		return r - 1
	}
	if r < N {
		return r
	}
	if other > N {
		return N
	}
	return N - 1
}

func adaptDelete(n *Node, N int) *Node {
	return mapRefs(n, func(x *Node) *Node {
		if x.kind == nRef {
			if x.r == N {
				return errNode()
			}
			r := x.r
			if r > N {
				r--
			}
			return &Node{kind: nRef, c: x.c, r: r, ac: x.ac, ar: x.ar}
		}
		if x.r == N && x.r2 == N {
			return errNode()
		}
		r1 := delRow(x.r, x.r2, N)
		r2 := delRow(x.r2, x.r, N)
		return &Node{kind: nRange, c: x.c, r: r1, ac: x.ac, ar: x.ar, c2: x.c2, r2: r2, ac2: x.ac2, ar2: x.ar2}
	})
}

// ---------- graph and evaluation ----------

func minmax(a, b int) (int, int) {
	if a < b {
		return a, b
	}
	return b, a
}

func collectDeps(n *Node, out []int) []int {
	switch n.kind {
	case nRef:
		if cl := grid[n.c][n.r]; cl != nil {
			out = append(out, cl.idx)
		}
	case nRange:
		c1, c2 := minmax(n.c, n.c2)
		r1, r2 := minmax(n.r, n.r2)
		for _, cl := range occ {
			if cl.pc >= c1 && cl.pc <= c2 && cl.pr >= r1 && cl.pr <= r2 {
				out = append(out, cl.idx)
			}
		}
	}
	for _, a := range n.args {
		out = collectDeps(a, out)
	}
	return out
}

func rebuild() {
	occ = occ[:0]
	for r := 1; r <= 999; r++ {
		for c := 0; c < 26; c++ {
			if cl := grid[c][r]; cl != nil {
				cl.pc = c
				cl.pr = r
				cl.idx = len(occ)
				cl.memoOK = false
				cl.cyc = false
				occ = append(occ, cl)
			}
		}
	}
	n := len(occ)
	adj := make([][]int, n)
	for i, cl := range occ {
		if cl.kind == cForm {
			adj[i] = collectDeps(cl.ast, nil)
		}
	}
	index := make([]int, n)
	low := make([]int, n)
	onStk := make([]bool, n)
	for i := range index {
		index[i] = -1
	}
	var stk []int
	counter := 0
	var strong func(v int)
	strong = func(v int) {
		index[v] = counter
		low[v] = counter
		counter++
		stk = append(stk, v)
		onStk[v] = true
		for _, w := range adj[v] {
			if index[w] < 0 {
				strong(w)
				if low[w] < low[v] {
					low[v] = low[w]
				}
			} else if onStk[w] {
				if index[w] < low[v] {
					low[v] = index[w]
				}
			}
		}
		if low[v] == index[v] {
			start := len(stk) - 1
			for stk[start] != v {
				start--
			}
			comp := stk[start:]
			if len(comp) > 1 {
				for _, w := range comp {
					occ[w].cyc = true
				}
			} else {
				for _, w := range adj[v] {
					if w == v {
						occ[v].cyc = true
					}
				}
			}
			for _, w := range comp {
				onStk[w] = false
			}
			stk = stk[:start]
		}
	}
	for v := 0; v < n; v++ {
		if index[v] < 0 {
			strong(v)
		}
	}
	dirty = false
}

func ensure() {
	if dirty {
		rebuild()
	}
}

func cellVal(cl *Cell) Val {
	switch cl.kind {
	case cNum:
		return numV(cl.num)
	case cText:
		return Val{k: vText, s: cl.text}
	case cBool:
		return boolV(cl.num != 0)
	}
	if cl.memoOK {
		return cl.memo
	}
	var v Val
	if cl.cyc {
		v = errV("#CYCLE!")
	} else {
		v = eval(cl.ast)
		if v.k == vEmpty {
			v = numV(0)
		}
	}
	cl.memo = v
	cl.memoOK = true
	return v
}

func valueAt(c, r int) Val {
	cl := grid[c][r]
	if cl == nil {
		return Val{k: vEmpty}
	}
	return cellVal(cl)
}

func numOf(v Val) int64 {
	if v.k == vNum || v.k == vBool {
		return v.n
	}
	return 0
}

func strOf(v Val) string {
	switch v.k {
	case vNum:
		return strconv.FormatInt(v.n, 10)
	case vText:
		return v.s
	case vBool:
		if v.n != 0 {
			return "TRUE"
		}
		return "FALSE"
	}
	return ""
}

func eval(n *Node) Val {
	switch n.kind {
	case nNum:
		return numV(n.num)
	case nStr:
		return Val{k: vText, s: n.text}
	case nBool:
		return boolV(n.num != 0)
	case nRef:
		return valueAt(n.c, n.r)
	case nErrRef:
		return errV("#REF!")
	case nParen:
		return eval(n.args[0])
	case nUn:
		v := eval(n.args[0])
		if v.k == vErr {
			return v
		}
		if v.k == vText {
			return errV("#VALUE!")
		}
		return numV(-numOf(v))
	case nBin:
		return evalBin(n)
	case nCall:
		return evalCall(n)
	}
	return errV("#VALUE!")
}

func evalBin(n *Node) Val {
	l := eval(n.args[0])
	r := eval(n.args[1])
	if l.k == vErr {
		return l
	}
	if r.k == vErr {
		return r
	}
	switch n.op {
	case "+", "-", "*", "/":
		if l.k == vText || r.k == vText {
			return errV("#VALUE!")
		}
		a := numOf(l)
		b := numOf(r)
		switch n.op {
		case "+":
			return numV(a + b)
		case "-":
			return numV(a - b)
		case "*":
			return numV(a * b)
		}
		if b == 0 {
			return errV("#DIV/0!")
		}
		return numV(a / b)
	case "&":
		return Val{k: vText, s: strOf(l) + strOf(r)}
	}
	// comparisons
	if l.k == vEmpty && r.k == vEmpty {
		l = numV(0)
		r = numV(0)
	} else {
		if l.k == vEmpty {
			switch r.k {
			case vNum:
				l = numV(0)
			case vBool:
				l = boolV(false)
			default:
				l = Val{k: vText, s: ""}
			}
		}
		if r.k == vEmpty {
			switch l.k {
			case vNum:
				r = numV(0)
			case vBool:
				r = boolV(false)
			default:
				r = Val{k: vText, s: ""}
			}
		}
	}
	if l.k != r.k {
		return errV("#VALUE!")
	}
	var c int
	if l.k == vText {
		c = strings.Compare(l.s, r.s)
	} else {
		if l.n < r.n {
			c = -1
		} else if l.n > r.n {
			c = 1
		} else {
			c = 0
		}
	}
	var res bool
	switch n.op {
	case "=":
		res = c == 0
	case "<>":
		res = c != 0
	case "<":
		res = c < 0
	case "<=":
		res = c <= 0
	case ">":
		res = c > 0
	case ">=":
		res = c >= 0
	}
	return boolV(res)
}

func evalCall(n *Node) Val {
	if n.op == "NOT" {
		v := eval(n.args[0])
		switch v.k {
		case vErr:
			return v
		case vText:
			return errV("#VALUE!")
		case vBool, vNum:
			return boolV(v.n == 0)
		}
		return boolV(true)
	}
	if n.op == "IF" {
		c := eval(n.args[0])
		if c.k == vErr {
			return c
		}
		if c.k == vText {
			return errV("#VALUE!")
		}
		if (c.k == vNum || c.k == vBool) && c.n != 0 {
			return eval(n.args[1])
		}
		return eval(n.args[2])
	}
	errSeen := false
	var ev Val
	var cnt, sum, mn, mx int64
	visit := func(v Val) {
		if errSeen {
			return
		}
		switch v.k {
		case vErr:
			errSeen = true
			ev = v
		case vNum:
			if cnt == 0 {
				mn = v.n
				mx = v.n
			} else {
				if v.n < mn {
					mn = v.n
				}
				if v.n > mx {
					mx = v.n
				}
			}
			cnt++
			sum += v.n
		}
	}
	for _, a := range n.args {
		if errSeen {
			break
		}
		if a.kind == nRange {
			c1, c2 := minmax(a.c, a.c2)
			r1, r2 := minmax(a.r, a.r2)
			for _, cl := range occ {
				if cl.pc >= c1 && cl.pc <= c2 && cl.pr >= r1 && cl.pr <= r2 {
					visit(cellVal(cl))
					if errSeen {
						break
					}
				}
			}
		} else {
			visit(eval(a))
		}
	}
	if errSeen {
		return ev
	}
	switch n.op {
	case "SUM":
		return numV(sum)
	case "COUNT":
		return numV(cnt)
	case "MIN":
		if cnt == 0 {
			return numV(0)
		}
		return numV(mn)
	case "MAX":
		if cnt == 0 {
			return numV(0)
		}
		return numV(mx)
	}
	return errV("#VALUE!")
}

func valStr(v Val) string {
	switch v.k {
	case vNum:
		return strconv.FormatInt(v.n, 10)
	case vText, vErr:
		return v.s
	case vBool:
		if v.n != 0 {
			return "TRUE"
		}
		return "FALSE"
	}
	return ""
}

// ---------- commands ----------

func splitWord(s string) (string, string) {
	s = strings.TrimLeft(s, " ")
	i := strings.IndexByte(s, ' ')
	if i < 0 {
		return s, ""
	}
	return s[:i], strings.TrimLeft(s[i:], " ")
}

func parseCell(s string) (int, int) {
	s = strings.TrimSpace(s)
	c := int(upperB(s[0]) - 'A')
	r, _ := strconv.Atoi(s[1:])
	return c, r
}

func isNumber(s string) bool {
	i := 0
	if len(s) > 0 && s[0] == '-' {
		i = 1
	}
	d := len(s) - i
	if d < 1 || d > 15 {
		return false
	}
	for j := i; j < len(s); j++ {
		if !isDigit(s[j]) {
			return false
		}
	}
	return true
}

func setCell(c, r int, content string, w *bufio.Writer) {
	if len(content) > 0 && content[0] == '=' {
		ast := parseFormula(content)
		if ast == nil {
			w.WriteString("error: bad formula\n")
			return
		}
		grid[c][r] = &Cell{kind: cForm, ast: ast}
	} else if isNumber(content) {
		v, _ := strconv.ParseInt(content, 10, 64)
		grid[c][r] = &Cell{kind: cNum, num: v}
	} else if strings.EqualFold(content, "true") {
		grid[c][r] = &Cell{kind: cBool, num: 1}
	} else if strings.EqualFold(content, "false") {
		grid[c][r] = &Cell{kind: cBool, num: 0}
	} else {
		grid[c][r] = &Cell{kind: cText, text: content}
	}
	dirty = true
}

func doCopy(c1, r1, c2, r2 int) {
	src := grid[c1][r1]
	dirty = true
	if src == nil {
		grid[c2][r2] = nil
		return
	}
	if src.kind == cForm {
		dc := c2 - c1
		dr := r2 - r1
		grid[c2][r2] = &Cell{kind: cForm, ast: adaptCopy(src.ast, dc, dr)}
		return
	}
	cp := *src
	grid[c2][r2] = &cp
}

func doInsert(w *bufio.Writer, N int) {
	for c := 0; c < 26; c++ {
		if grid[c][999] != nil {
			w.WriteString("error: sheet full\n")
			return
		}
	}
	for r := 999; r > N; r-- {
		for c := 0; c < 26; c++ {
			grid[c][r] = grid[c][r-1]
		}
	}
	for c := 0; c < 26; c++ {
		grid[c][N] = nil
	}
	for c := 0; c < 26; c++ {
		for r := 1; r <= 999; r++ {
			if cl := grid[c][r]; cl != nil && cl.kind == cForm {
				cl.ast = adaptInsert(cl.ast, N)
			}
		}
	}
	dirty = true
}

func doDelete(N int) {
	for r := N; r < 999; r++ {
		for c := 0; c < 26; c++ {
			grid[c][r] = grid[c][r+1]
		}
	}
	for c := 0; c < 26; c++ {
		grid[c][999] = nil
	}
	for c := 0; c < 26; c++ {
		for r := 1; r <= 999; r++ {
			if cl := grid[c][r]; cl != nil && cl.kind == cForm {
				cl.ast = adaptDelete(cl.ast, N)
			}
		}
	}
	dirty = true
}

func handle(line string, w *bufio.Writer) {
	cmd, rest := splitWord(line)
	switch cmd {
	case "set":
		cs, content := splitWord(rest)
		c, r := parseCell(cs)
		setCell(c, r, content, w)
	case "clear":
		c, r := parseCell(rest)
		grid[c][r] = nil
		dirty = true
	case "get":
		c, r := parseCell(rest)
		ensure()
		cl := grid[c][r]
		if cl == nil {
			w.WriteString("(empty)\n")
		} else {
			w.WriteString(valStr(cellVal(cl)) + "\n")
		}
	case "formula":
		c, r := parseCell(rest)
		cl := grid[c][r]
		if cl == nil {
			w.WriteString("(empty)\n")
		} else {
			switch cl.kind {
			case cNum:
				w.WriteString(strconv.FormatInt(cl.num, 10) + "\n")
			case cText:
				w.WriteString(cl.text + "\n")
			case cBool:
				if cl.num != 0 {
					w.WriteString("TRUE\n")
				} else {
					w.WriteString("FALSE\n")
				}
			case cForm:
				w.WriteString(formStr(cl.ast) + "\n")
			}
		}
	case "show":
		parts := strings.SplitN(strings.TrimSpace(rest), ":", 2)
		if len(parts) != 2 {
			return
		}
		ca, ra := parseCell(parts[0])
		cb, rb := parseCell(parts[1])
		c1, c2 := minmax(ca, cb)
		r1, r2 := minmax(ra, rb)
		ensure()
		var sb strings.Builder
		for r := r1; r <= r2; r++ {
			for c := c1; c <= c2; c++ {
				if c > c1 {
					sb.WriteByte('|')
				}
				if cl := grid[c][r]; cl != nil {
					sb.WriteString(valStr(cellVal(cl)))
				}
			}
			sb.WriteByte('\n')
		}
		w.WriteString(sb.String())
	case "copy":
		a, b := splitWord(rest)
		c1, r1 := parseCell(a)
		c2, r2 := parseCell(b)
		doCopy(c1, r1, c2, r2)
	case "insert":
		n, _ := strconv.Atoi(strings.TrimSpace(rest))
		doInsert(w, n)
	case "delete":
		n, _ := strconv.Atoi(strings.TrimSpace(rest))
		doDelete(n)
	}
}

func main() {
	sc := bufio.NewScanner(os.Stdin)
	sc.Buffer(make([]byte, 1<<16), 1<<22)
	w := bufio.NewWriter(os.Stdout)
	defer w.Flush()
	for sc.Scan() {
		line := strings.TrimRight(sc.Text(), "\r")
		if strings.TrimSpace(line) == "" {
			continue
		}
		handle(line, w)
	}
}
```