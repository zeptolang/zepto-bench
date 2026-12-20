```go
package main

import (
	"bufio"
	"os"
	"strconv"
	"strings"
)

const (
	kEmpty = iota
	kNum
	kText
	kFormula
	kBool
)

const (
	vEmpty = iota
	vNum
	vText
	vErr
	vBool
)

type val struct {
	k int
	n int64
	s string
}

const (
	tkNum = iota
	tkStr
	tkRef
	tkErr
	tkName
	tkOp
)

type token struct {
	k    int
	s    string
	col  int
	row  int
	cabs bool
	rabs bool
}

const (
	nNum = iota
	nStr
	nRef
	nErr
	nBin
	nNeg
	nIf
	nFunc
	nRange
	nBool
	nNot
)

type node struct {
	kind           int
	op             string
	num            int64
	str            string
	fn             string
	col, row       int
	c1, r1, c2, r2 int
	kids           []*node
}

type cell struct {
	kind   int
	num    int64
	text   string
	toks   []token
	cyc    bool
	memoEp int
	memo   val
}

var rows [1000]*[26]cell
var epoch = 1
var cycEp = 0
var out *bufio.Writer

func isDigit(c byte) bool  { return c >= '0' && c <= '9' }
func isLetter(c byte) bool { return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') }
func upperB(c byte) byte {
	if c >= 'a' && c <= 'z' {
		return c - 32
	}
	return c
}

func errv(s string) val { return val{k: vErr, s: s} }

func boolv(b bool) val {
	if b {
		return val{k: vBool, n: 1}
	}
	return val{k: vBool, n: 0}
}

func boolStr(n int64) string {
	if n != 0 {
		return "TRUE"
	}
	return "FALSE"
}

// parseRefWord parses CELL with optional $ signs.
func parseRefWord(w string) (int, int, bool, bool, bool) {
	i := 0
	ca, ra := false, false
	if i < len(w) && w[i] == '$' {
		ca = true
		i++
	}
	if i >= len(w) || !isLetter(w[i]) {
		return 0, 0, false, false, false
	}
	col := int(upperB(w[i]) - 'A')
	i++
	if i < len(w) && w[i] == '$' {
		ra = true
		i++
	}
	d := w[i:]
	if len(d) == 0 || len(d) > 3 || d[0] == '0' {
		return 0, 0, false, false, false
	}
	for j := 0; j < len(d); j++ {
		if !isDigit(d[j]) {
			return 0, 0, false, false, false
		}
	}
	row, _ := strconv.Atoi(d)
	if row < 1 || row > 999 {
		return 0, 0, false, false, false
	}
	return col, row, ca, ra, true
}

func classify(w string) (token, bool) {
	allDigit, allLetter := true, true
	for i := 0; i < len(w); i++ {
		if !isDigit(w[i]) {
			allDigit = false
		}
		if !isLetter(w[i]) {
			allLetter = false
		}
	}
	if allDigit {
		if len(w) <= 15 {
			return token{k: tkNum, s: w}, true
		}
		return token{}, false
	}
	if col, row, ca, ra, ok := parseRefWord(w); ok {
		return token{k: tkRef, col: col, row: row, cabs: ca, rabs: ra}, true
	}
	if allLetter {
		up := strings.ToUpper(w)
		switch up {
		case "SUM", "MIN", "MAX", "COUNT", "IF", "NOT", "TRUE", "FALSE":
			return token{k: tkName, s: up}, true
		}
	}
	return token{}, false
}

func tokenize(s string) ([]token, bool) {
	var res []token
	n := len(s)
	i := 0
	for i < n {
		c := s[i]
		switch {
		case c == ' ':
			i++
		case c == '"':
			j := strings.IndexByte(s[i+1:], '"')
			if j < 0 {
				return nil, false
			}
			end := i + 1 + j + 1
			res = append(res, token{k: tkStr, s: s[i:end]})
			i = end
		case strings.IndexByte("+-*/&=(),:", c) >= 0:
			res = append(res, token{k: tkOp, s: string([]byte{c})})
			i++
		case c == '<':
			if i+1 < n && s[i+1] == '>' {
				res = append(res, token{k: tkOp, s: "<>"})
				i += 2
			} else if i+1 < n && s[i+1] == '=' {
				res = append(res, token{k: tkOp, s: "<="})
				i += 2
			} else {
				res = append(res, token{k: tkOp, s: "<"})
				i++
			}
		case c == '>':
			if i+1 < n && s[i+1] == '=' {
				res = append(res, token{k: tkOp, s: ">="})
				i += 2
			} else {
				res = append(res, token{k: tkOp, s: ">"})
				i++
			}
		case c == '#':
			if strings.HasPrefix(s[i:], "#REF!") {
				res = append(res, token{k: tkErr, s: "#REF!"})
				i += 5
			} else {
				return nil, false
			}
		case isDigit(c) || isLetter(c) || c == '$':
			j := i
			for j < n && (isDigit(s[j]) || isLetter(s[j]) || s[j] == '$') {
				j++
			}
			t, ok := classify(s[i:j])
			if !ok {
				return nil, false
			}
			res = append(res, t)
			i = j
		default:
			return nil, false
		}
	}
	return res, true
}

type perr struct{}

type parser struct {
	t []token
	p int
}

func (ps *parser) fail() { panic(perr{}) }

func (ps *parser) isOp(s string) bool {
	return ps.p < len(ps.t) && ps.t[ps.p].k == tkOp && ps.t[ps.p].s == s
}

func (ps *parser) expect(s string) {
	if !ps.isOp(s) {
		ps.fail()
	}
	ps.p++
}

func (ps *parser) comparison() *node {
	l := ps.concat()
	if ps.p < len(ps.t) && ps.t[ps.p].k == tkOp {
		switch ps.t[ps.p].s {
		case "=", "<>", "<", "<=", ">", ">=":
			op := ps.t[ps.p].s
			ps.p++
			r := ps.concat()
			return &node{kind: nBin, op: op, kids: []*node{l, r}}
		}
	}
	return l
}

func (ps *parser) concat() *node {
	l := ps.sum()
	for ps.isOp("&") {
		ps.p++
		r := ps.sum()
		l = &node{kind: nBin, op: "&", kids: []*node{l, r}}
	}
	return l
}

func (ps *parser) sum() *node {
	l := ps.product()
	for ps.isOp("+") || ps.isOp("-") {
		op := ps.t[ps.p].s
		ps.p++
		r := ps.product()
		l = &node{kind: nBin, op: op, kids: []*node{l, r}}
	}
	return l
}

func (ps *parser) product() *node {
	l := ps.unary()
	for ps.isOp("*") || ps.isOp("/") {
		op := ps.t[ps.p].s
		ps.p++
		r := ps.unary()
		l = &node{kind: nBin, op: op, kids: []*node{l, r}}
	}
	return l
}

func (ps *parser) unary() *node {
	if ps.isOp("-") {
		ps.p++
		return &node{kind: nNeg, kids: []*node{ps.unary()}}
	}
	return ps.primary()
}

func (ps *parser) arg() *node {
	if ps.p+1 < len(ps.t) && ps.t[ps.p].k == tkRef && ps.t[ps.p+1].k == tkOp && ps.t[ps.p+1].s == ":" {
		if ps.p+2 >= len(ps.t) || ps.t[ps.p+2].k != tkRef {
			ps.fail()
		}
		a := ps.t[ps.p]
		b := ps.t[ps.p+2]
		ps.p += 3
		n := &node{kind: nRange}
		n.c1, n.c2 = a.col, b.col
		if n.c1 > n.c2 {
			n.c1, n.c2 = n.c2, n.c1
		}
		n.r1, n.r2 = a.row, b.row
		if n.r1 > n.r2 {
			n.r1, n.r2 = n.r2, n.r1
		}
		return n
	}
	return ps.comparison()
}

func (ps *parser) primary() *node {
	if ps.p >= len(ps.t) {
		ps.fail()
	}
	t := ps.t[ps.p]
	switch t.k {
	case tkNum:
		ps.p++
		v, _ := strconv.ParseInt(t.s, 10, 64)
		return &node{kind: nNum, num: v}
	case tkStr:
		ps.p++
		return &node{kind: nStr, str: t.s[1 : len(t.s)-1]}
	case tkRef:
		if ps.p+1 < len(ps.t) && ps.t[ps.p+1].k == tkOp && ps.t[ps.p+1].s == ":" {
			ps.fail()
		}
		ps.p++
		return &node{kind: nRef, col: t.col, row: t.row}
	case tkErr:
		ps.p++
		return &node{kind: nErr}
	case tkOp:
		if t.s == "(" {
			ps.p++
			c := ps.comparison()
			ps.expect(")")
			return c
		}
	case tkName:
		switch t.s {
		case "TRUE", "FALSE":
			ps.p++
			v := int64(0)
			if t.s == "TRUE" {
				v = 1
			}
			return &node{kind: nBool, num: v}
		case "NOT":
			ps.p++
			ps.expect("(")
			c := ps.comparison()
			ps.expect(")")
			return &node{kind: nNot, kids: []*node{c}}
		case "IF":
			ps.p++
			ps.expect("(")
			c := ps.comparison()
			ps.expect(",")
			x := ps.comparison()
			ps.expect(",")
			y := ps.comparison()
			ps.expect(")")
			return &node{kind: nIf, kids: []*node{c, x, y}}
		case "SUM", "MIN", "MAX", "COUNT":
			ps.p++
			ps.expect("(")
			args := []*node{ps.arg()}
			for ps.isOp(",") {
				ps.p++
				args = append(args, ps.arg())
			}
			ps.expect(")")
			return &node{kind: nFunc, fn: t.s, kids: args}
		}
	}
	ps.fail()
	return nil
}

func parseFormula(toks []token) (n *node, ok bool) {
	defer func() {
		if r := recover(); r != nil {
			if _, is := r.(perr); is {
				n = nil
				ok = false
				return
			}
			panic(r)
		}
	}()
	if len(toks) == 0 || toks[0].k != tkOp || toks[0].s != "=" {
		return nil, false
	}
	ps := &parser{t: toks, p: 1}
	n = ps.comparison()
	if ps.p != len(toks) {
		return nil, false
	}
	return n, true
}

func render(toks []token) string {
	var sb strings.Builder
	for _, t := range toks {
		if t.k == tkRef {
			if t.cabs {
				sb.WriteByte('$')
			}
			sb.WriteByte(byte('A' + t.col))
			if t.rabs {
				sb.WriteByte('$')
			}
			sb.WriteString(strconv.Itoa(t.row))
		} else {
			sb.WriteString(t.s)
		}
	}
	return sb.String()
}

func errTok() token { return token{k: tkErr, s: "#REF!"} }

func transform(toks []token, single func(token) (token, bool), pair func(a, b token) (token, token, bool)) []token {
	res := make([]token, 0, len(toks))
	for i := 0; i < len(toks); {
		t := toks[i]
		if t.k == tkRef && i+2 < len(toks) && toks[i+1].k == tkOp && toks[i+1].s == ":" && toks[i+2].k == tkRef {
			a, b, ok := pair(t, toks[i+2])
			if ok {
				res = append(res, a, toks[i+1], b)
			} else {
				res = append(res, errTok())
			}
			i += 3
			continue
		}
		if t.k == tkRef {
			a, ok := single(t)
			if ok {
				res = append(res, a)
			} else {
				res = append(res, errTok())
			}
		} else {
			res = append(res, t)
		}
		i++
	}
	return res
}

func copyAdapt(toks []token, dc, dr int) []token {
	shift := func(t token) (token, bool) {
		c := t.col
		r := t.row
		if !t.cabs {
			c += dc
		}
		if !t.rabs {
			r += dr
		}
		if c < 0 || c > 25 || r < 1 || r > 999 {
			return t, false
		}
		t.col = c
		t.row = r
		return t, true
	}
	return transform(toks, shift, func(a, b token) (token, token, bool) {
		x, ok1 := shift(a)
		y, ok2 := shift(b)
		return x, y, ok1 && ok2
	})
}

func insertAdapt(toks []token, N int) []token {
	inc := func(t token) (token, bool) {
		if t.row >= N {
			t.row++
		}
		if t.row > 999 {
			return t, false
		}
		return t, true
	}
	return transform(toks, inc, func(a, b token) (token, token, bool) {
		x, ok1 := inc(a)
		y, ok2 := inc(b)
		return x, y, ok1 && ok2
	})
}

func deleteAdapt(toks []token, N int) []token {
	single := func(t token) (token, bool) {
		if t.row == N {
			return t, false
		}
		if t.row > N {
			t.row--
		}
		return t, true
	}
	delCorner := func(t token, other int) token {
		if t.row > N {
			t.row--
		} else if t.row == N {
			if other > N {
				// stays N
			} else {
				t.row = N - 1
			}
		}
		return t
	}
	pair := func(a, b token) (token, token, bool) {
		if a.row == N && b.row == N {
			return a, b, false
		}
		return delCorner(a, b.row), delCorner(b, a.row), true
	}
	return transform(toks, single, pair)
}

func forEachFormula(f func(cl *cell)) {
	for r := 1; r <= 999; r++ {
		for c := 0; c < 26; c++ {
			cl := &rows[r][c]
			if cl.kind == kFormula {
				f(cl)
			}
		}
	}
}

func ensureCycles() {
	if cycEp == epoch {
		return
	}
	cycEp = epoch
	var fl []int
	pos := make([]int, 1000*26)
	for i := range pos {
		pos[i] = -1
	}
	for r := 1; r <= 999; r++ {
		for c := 0; c < 26; c++ {
			if rows[r][c].kind == kFormula {
				pos[r*26+c] = len(fl)
				fl = append(fl, r*26+c)
			}
		}
	}
	N := len(fl)
	if N == 0 {
		return
	}
	adj := make([][]int, N)
	var collect func(n *node, o *[]int)
	collect = func(n *node, o *[]int) {
		switch n.kind {
		case nRef:
			if p := pos[n.row*26+n.col]; p >= 0 {
				*o = append(*o, p)
			}
		case nRange:
			area := (n.r2 - n.r1 + 1) * (n.c2 - n.c1 + 1)
			if area <= N {
				for r := n.r1; r <= n.r2; r++ {
					for c := n.c1; c <= n.c2; c++ {
						if p := pos[r*26+c]; p >= 0 {
							*o = append(*o, p)
						}
					}
				}
			} else {
				for p, idx := range fl {
					r := idx / 26
					c := idx % 26
					if r >= n.r1 && r <= n.r2 && c >= n.c1 && c <= n.c2 {
						*o = append(*o, p)
					}
				}
			}
		default:
			for _, k := range n.kids {
				collect(k, o)
			}
		}
	}
	for i, idx := range fl {
		ast, _ := parseFormula(rows[idx/26][idx%26].toks)
		if ast != nil {
			collect(ast, &adj[i])
		}
	}
	index := make([]int, N)
	low := make([]int, N)
	onStk := make([]bool, N)
	for i := range index {
		index[i] = -1
	}
	stack := []int{}
	counter := 0
	var strong func(v int)
	strong = func(v int) {
		index[v] = counter
		low[v] = counter
		counter++
		stack = append(stack, v)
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
			start := len(stack) - 1
			for stack[start] != v {
				start--
			}
			comp := stack[start:]
			cyc := len(comp) > 1
			if !cyc {
				for _, w := range adj[v] {
					if w == v {
						cyc = true
						break
					}
				}
			}
			for _, w := range comp {
				onStk[w] = false
				idx := fl[w]
				rows[idx/26][idx%26].cyc = cyc
			}
			stack = stack[:start]
		}
	}
	for v := 0; v < N; v++ {
		if index[v] < 0 {
			strong(v)
		}
	}
}

func valueAt(c, r int) val {
	cl := &rows[r][c]
	switch cl.kind {
	case kEmpty:
		return val{}
	case kNum:
		return val{k: vNum, n: cl.num}
	case kText:
		return val{k: vText, s: cl.text}
	case kBool:
		return val{k: vBool, n: cl.num}
	}
	ensureCycles()
	if cl.cyc {
		return errv("#CYCLE!")
	}
	if cl.memoEp == epoch {
		return cl.memo
	}
	ast, _ := parseFormula(cl.toks)
	var v val
	if ast != nil {
		v = evalNode(ast)
	}
	if v.k == vEmpty {
		v = val{k: vNum}
	}
	cl.memo = v
	cl.memoEp = epoch
	return v
}

func toText(v val) string {
	switch v.k {
	case vNum:
		return strconv.FormatInt(v.n, 10)
	case vText:
		return v.s
	case vBool:
		return boolStr(v.n)
	}
	return ""
}

func compareVals(op string, l, r val) val {
	if l.k == vEmpty && r.k == vEmpty {
		l = val{k: vNum}
		r = val{k: vNum}
	} else if l.k == vEmpty {
		switch r.k {
		case vNum:
			l = val{k: vNum}
		case vBool:
			l = val{k: vBool}
		default:
			l = val{k: vText}
		}
	} else if r.k == vEmpty {
		switch l.k {
		case vNum:
			r = val{k: vNum}
		case vBool:
			r = val{k: vBool}
		default:
			r = val{k: vText}
		}
	}
	if l.k != r.k {
		return errv("#VALUE!")
	}
	c := 0
	if l.k == vNum || l.k == vBool {
		if l.n < r.n {
			c = -1
		} else if l.n > r.n {
			c = 1
		}
	} else {
		c = strings.Compare(l.s, r.s)
	}
	res := false
	switch op {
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
	return boolv(res)
}

type acc struct {
	total, mn, mx int64
	count         int
}

func (a *acc) add(v val) {
	if v.k != vNum {
		return
	}
	if a.count == 0 || v.n < a.mn {
		a.mn = v.n
	}
	if a.count == 0 || v.n > a.mx {
		a.mx = v.n
	}
	a.total += v.n
	a.count++
}

func evalNode(n *node) val {
	switch n.kind {
	case nNum:
		return val{k: vNum, n: n.num}
	case nStr:
		return val{k: vText, s: n.str}
	case nBool:
		return val{k: vBool, n: n.num}
	case nRef:
		return valueAt(n.col, n.row)
	case nErr:
		return errv("#REF!")
	case nNot:
		v := evalNode(n.kids[0])
		if v.k == vErr {
			return v
		}
		if v.k == vText {
			return errv("#VALUE!")
		}
		if v.k == vEmpty || v.n == 0 {
			return boolv(true)
		}
		return boolv(false)
	case nNeg:
		v := evalNode(n.kids[0])
		if v.k == vErr {
			return v
		}
		if v.k == vText {
			return errv("#VALUE!")
		}
		return val{k: vNum, n: -v.n}
	case nBin:
		l := evalNode(n.kids[0])
		r := evalNode(n.kids[1])
		if l.k == vErr {
			return l
		}
		if r.k == vErr {
			return r
		}
		if n.op == "&" {
			return val{k: vText, s: toText(l) + toText(r)}
		}
		switch n.op {
		case "=", "<>", "<", "<=", ">", ">=":
			return compareVals(n.op, l, r)
		}
		if l.k == vText || r.k == vText {
			return errv("#VALUE!")
		}
		switch n.op {
		case "+":
			return val{k: vNum, n: l.n + r.n}
		case "-":
			return val{k: vNum, n: l.n - r.n}
		case "*":
			return val{k: vNum, n: l.n * r.n}
		case "/":
			if r.n == 0 {
				return errv("#DIV/0!")
			}
			return val{k: vNum, n: l.n / r.n}
		}
	case nIf:
		c := evalNode(n.kids[0])
		if c.k == vErr {
			return c
		}
		if c.k == vText {
			return errv("#VALUE!")
		}
		if (c.k == vNum || c.k == vBool) && c.n != 0 {
			return evalNode(n.kids[1])
		}
		return evalNode(n.kids[2])
	case nFunc:
		var a acc
		for _, k := range n.kids {
			if k.kind == nRange {
				for r := k.r1; r <= k.r2; r++ {
					for c := k.c1; c <= k.c2; c++ {
						v := valueAt(c, r)
						if v.k == vErr {
							return v
						}
						a.add(v)
					}
				}
			} else {
				v := evalNode(k)
				if v.k == vErr {
					return v
				}
				a.add(v)
			}
		}
		switch n.fn {
		case "SUM":
			return val{k: vNum, n: a.total}
		case "COUNT":
			return val{k: vNum, n: int64(a.count)}
		case "MIN":
			if a.count == 0 {
				return val{k: vNum, n: 0}
			}
			return val{k: vNum, n: a.mn}
		case "MAX":
			if a.count == 0 {
				return val{k: vNum, n: 0}
			}
			return val{k: vNum, n: a.mx}
		}
	}
	return val{}
}

func fmtVal(v val) string {
	switch v.k {
	case vNum:
		return strconv.FormatInt(v.n, 10)
	case vText, vErr:
		return v.s
	case vBool:
		return boolStr(v.n)
	}
	return ""
}

func isNumberStr(s string) bool {
	d := s
	if strings.HasPrefix(d, "-") {
		d = d[1:]
	}
	if len(d) < 1 || len(d) > 15 {
		return false
	}
	for i := 0; i < len(d); i++ {
		if !isDigit(d[i]) {
			return false
		}
	}
	return true
}

func doSet(name, content string) {
	c, r, _, _, ok := parseRefWord(name)
	if !ok || len(content) == 0 {
		return
	}
	if content[0] == '=' {
		toks, good := tokenize(content)
		if good {
			_, good = parseFormula(toks)
		}
		if !good {
			out.WriteString("error: bad formula\n")
			return
		}
		rows[r][c] = cell{kind: kFormula, toks: toks}
	} else if strings.EqualFold(content, "true") || strings.EqualFold(content, "false") {
		v := int64(0)
		if strings.EqualFold(content, "true") {
			v = 1
		}
		rows[r][c] = cell{kind: kBool, num: v}
	} else if isNumberStr(content) {
		v, _ := strconv.ParseInt(content, 10, 64)
		rows[r][c] = cell{kind: kNum, num: v}
	} else {
		rows[r][c] = cell{kind: kText, text: content}
	}
	epoch++
}

func handle(line string) {
	if strings.HasPrefix(line, "set ") {
		rest := strings.TrimLeft(line[4:], " ")
		sp := strings.IndexByte(rest, ' ')
		if sp < 0 {
			return
		}
		doSet(rest[:sp], strings.TrimLeft(rest[sp:], " "))
		return
	}
	f := strings.Fields(line)
	if len(f) == 0 {
		return
	}
	switch f[0] {
	case "clear":
		if len(f) < 2 {
			return
		}
		c, r, _, _, ok := parseRefWord(f[1])
		if ok {
			rows[r][c] = cell{}
			epoch++
		}
	case "get":
		if len(f) < 2 {
			return
		}
		c, r, _, _, ok := parseRefWord(f[1])
		if !ok {
			return
		}
		v := valueAt(c, r)
		if v.k == vEmpty {
			out.WriteString("(empty)\n")
		} else {
			out.WriteString(fmtVal(v) + "\n")
		}
	case "formula":
		if len(f) < 2 {
			return
		}
		c, r, _, _, ok := parseRefWord(f[1])
		if !ok {
			return
		}
		cl := &rows[r][c]
		switch cl.kind {
		case kEmpty:
			out.WriteString("(empty)\n")
		case kNum:
			out.WriteString(strconv.FormatInt(cl.num, 10) + "\n")
		case kText:
			out.WriteString(cl.text + "\n")
		case kBool:
			out.WriteString(boolStr(cl.num) + "\n")
		case kFormula:
			out.WriteString(render(cl.toks) + "\n")
		}
	case "show":
		if len(f) < 2 {
			return
		}
		parts := strings.SplitN(f[1], ":", 2)
		if len(parts) < 2 {
			return
		}
		c1, r1, _, _, ok1 := parseRefWord(parts[0])
		c2, r2, _, _, ok2 := parseRefWord(parts[1])
		if !ok1 || !ok2 {
			return
		}
		if c1 > c2 {
			c1, c2 = c2, c1
		}
		if r1 > r2 {
			r1, r2 = r2, r1
		}
		for r := r1; r <= r2; r++ {
			var sb strings.Builder
			for c := c1; c <= c2; c++ {
				if c > c1 {
					sb.WriteByte('|')
				}
				v := valueAt(c, r)
				if v.k != vEmpty {
					sb.WriteString(fmtVal(v))
				}
			}
			sb.WriteByte('\n')
			out.WriteString(sb.String())
		}
	case "copy":
		if len(f) < 3 {
			return
		}
		c1, r1, _, _, ok1 := parseRefWord(f[1])
		c2, r2, _, _, ok2 := parseRefWord(f[2])
		if !ok1 || !ok2 {
			return
		}
		s := rows[r1][c1]
		var nc cell
		switch s.kind {
		case kEmpty:
		case kNum, kText, kBool:
			nc = cell{kind: s.kind, num: s.num, text: s.text}
		case kFormula:
			nc = cell{kind: kFormula, toks: copyAdapt(s.toks, c2-c1, r2-r1)}
		}
		rows[r2][c2] = nc
		epoch++
	case "insert":
		if len(f) < 2 {
			return
		}
		N, err := strconv.Atoi(f[1])
		if err != nil || N < 1 || N > 999 {
			return
		}
		for c := 0; c < 26; c++ {
			if rows[999][c].kind != kEmpty {
				out.WriteString("error: sheet full\n")
				return
			}
		}
		for r := 999; r > N; r-- {
			rows[r] = rows[r-1]
		}
		rows[N] = new([26]cell)
		forEachFormula(func(cl *cell) {
			cl.toks = insertAdapt(cl.toks, N)
		})
		epoch++
	case "delete":
		if len(f) < 2 {
			return
		}
		N, err := strconv.Atoi(f[1])
		if err != nil || N < 1 || N > 999 {
			return
		}
		for r := N; r < 999; r++ {
			rows[r] = rows[r+1]
		}
		rows[999] = new([26]cell)
		forEachFormula(func(cl *cell) {
			cl.toks = deleteAdapt(cl.toks, N)
		})
		epoch++
	}
}

func main() {
	for r := range rows {
		rows[r] = new([26]cell)
	}
	out = bufio.NewWriter(os.Stdout)
	defer out.Flush()
	sc := bufio.NewScanner(os.Stdin)
	sc.Buffer(make([]byte, 1<<16), 1<<22)
	for sc.Scan() {
		line := strings.TrimRight(sc.Text(), "\r")
		handle(line)
	}
}
```