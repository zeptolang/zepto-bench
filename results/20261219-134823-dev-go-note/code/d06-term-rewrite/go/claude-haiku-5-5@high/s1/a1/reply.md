## Approach

- **Terms** are atoms or lists. Parsing is recursive over the token stream, and it returns the first syntax error in reading order.
- **Matching** is deterministic. A sequence variable can only be the last element of a list, so each list pattern consumes a fixed prefix and binds the rest. Repeated variables are checked for structural equality.
- **Rewriting** searches the term in preorder. At each node it tries the built-in reduction first, then rules in increasing number. The first applicable node gets the replacement, and the step ends there. Terms are immutable, so the path is rebuilt on the way back up.
- **`eval`/`trace`** loop up to 300 steps. They stop when a result exceeds size 1000, or when no step applies.
- **Errors** are checked in the order given in the spec: bad variable across all arguments, then syntax, then the rule-specific checks, then the term-variable check.

I have not compiled or run the program.

```go
package main

import (
	"bufio"
	"fmt"
	"math/big"
	"os"
	"sort"
	"strconv"
	"strings"
)

type Term struct {
	atom   string
	isList bool
	elems  []*Term
}

func (t *Term) String() string {
	if !t.isList {
		return t.atom
	}
	var sb strings.Builder
	sb.WriteByte('(')
	for i, e := range t.elems {
		if i > 0 {
			sb.WriteByte(' ')
		}
		sb.WriteString(e.String())
	}
	sb.WriteByte(')')
	return sb.String()
}

type Rule struct {
	num  int
	L, R *Term
}

var rules []Rule
var nextNum = 1

func tokenize(s string) []string {
	var toks []string
	start := -1
	for i := 0; i < len(s); i++ {
		c := s[i]
		if c == ' ' || c == '\t' || c == '\r' || c == '(' || c == ')' {
			if start >= 0 {
				toks = append(toks, s[start:i])
				start = -1
			}
			if c == '(' || c == ')' {
				toks = append(toks, s[i:i+1])
			}
		} else if start < 0 {
			start = i
		}
	}
	if start >= 0 {
		toks = append(toks, s[start:])
	}
	return toks
}

func validVar(s string) bool {
	name := s[1:]
	if strings.HasPrefix(s, "?*") {
		name = s[2:]
	}
	if len(name) == 0 {
		return false
	}
	for i := 0; i < len(name); i++ {
		c := name[i]
		if !((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9')) {
			return false
		}
	}
	return true
}

type parser struct {
	toks []string
	pos  int
}

func (p *parser) term() (*Term, string) {
	if p.pos >= len(p.toks) {
		return nil, "unexpected end"
	}
	tok := p.toks[p.pos]
	if tok == ")" {
		return nil, "unexpected )"
	}
	p.pos++
	if tok != "(" {
		return &Term{atom: tok}, ""
	}
	lst := &Term{isList: true, elems: []*Term{}}
	for {
		if p.pos >= len(p.toks) {
			return nil, "unexpected end"
		}
		if p.toks[p.pos] == ")" {
			p.pos++
			return lst, ""
		}
		e, err := p.term()
		if err != "" {
			return nil, err
		}
		lst.elems = append(lst.elems, e)
	}
}

func isVarAtom(t *Term) bool {
	return !t.isList && len(t.atom) > 0 && t.atom[0] == '?'
}

func isSeqVar(t *Term) bool {
	return isVarAtom(t) && strings.HasPrefix(t.atom, "?*")
}

func misplacedIn(t *Term) string {
	n := len(t.elems)
	for i, e := range t.elems {
		if isSeqVar(e) {
			if i == n-1 {
				continue
			}
			return e.atom
		}
		if e.isList {
			if r := misplacedIn(e); r != "" {
				return r
			}
		}
	}
	return ""
}

func misplacedPattern(p *Term) string {
	if isSeqVar(p) {
		return p.atom
	}
	if p.isList {
		return misplacedIn(p)
	}
	return ""
}

func firstVar(t *Term, skip map[string]bool) string {
	if !t.isList {
		if isVarAtom(t) && !skip[t.atom] {
			return t.atom
		}
		return ""
	}
	for _, e := range t.elems {
		if r := firstVar(e, skip); r != "" {
			return r
		}
	}
	return ""
}

func collectVars(t *Term, set map[string]bool) {
	if !t.isList {
		if isVarAtom(t) {
			set[t.atom] = true
		}
		return
	}
	for _, e := range t.elems {
		collectVars(e, set)
	}
}

type binds struct {
	single map[string]*Term
	seq    map[string][]*Term
}

func newBinds() *binds {
	return &binds{single: map[string]*Term{}, seq: map[string][]*Term{}}
}

func termEq(a, b *Term) bool {
	if a.isList != b.isList {
		return false
	}
	if !a.isList {
		return a.atom == b.atom
	}
	if len(a.elems) != len(b.elems) {
		return false
	}
	for i := range a.elems {
		if !termEq(a.elems[i], b.elems[i]) {
			return false
		}
	}
	return true
}

func seqEq(a, b []*Term) bool {
	if len(a) != len(b) {
		return false
	}
	for i := range a {
		if !termEq(a[i], b[i]) {
			return false
		}
	}
	return true
}

func matchPat(p, t *Term, bs *binds) bool {
	if p.isList {
		if !t.isList {
			return false
		}
		n := len(p.elems)
		if n > 0 && isSeqVar(p.elems[n-1]) {
			k := n - 1
			if len(t.elems) < k {
				return false
			}
			for i := 0; i < k; i++ {
				if !matchPat(p.elems[i], t.elems[i], bs) {
					return false
				}
			}
			rest := t.elems[k:]
			name := p.elems[k].atom
			if prev, ok := bs.seq[name]; ok {
				return seqEq(prev, rest)
			}
			bs.seq[name] = rest
			return true
		}
		if len(t.elems) != n {
			return false
		}
		for i := range p.elems {
			if !matchPat(p.elems[i], t.elems[i], bs) {
				return false
			}
		}
		return true
	}
	if isSeqVar(p) {
		return false
	}
	if isVarAtom(p) {
		if prev, ok := bs.single[p.atom]; ok {
			return termEq(prev, t)
		}
		bs.single[p.atom] = t
		return true
	}
	return !t.isList && t.atom == p.atom
}

func subst(r *Term, bs *binds) *Term {
	if !r.isList {
		if isVarAtom(r) {
			return bs.single[r.atom]
		}
		return r
	}
	elems := make([]*Term, 0, len(r.elems))
	for _, e := range r.elems {
		if isSeqVar(e) {
			elems = append(elems, bs.seq[e.atom]...)
		} else {
			elems = append(elems, subst(e, bs))
		}
	}
	return &Term{isList: true, elems: elems}
}

func size(t *Term) int {
	if !t.isList {
		return 1
	}
	s := 1
	for _, e := range t.elems {
		s += size(e)
	}
	return s
}

func intVal(t *Term) (int64, bool) {
	if t.isList {
		return 0, false
	}
	s := t.atom
	if s == "0" {
		return 0, true
	}
	body := s
	if strings.HasPrefix(s, "-") {
		body = s[1:]
	}
	if len(body) == 0 || body[0] < '1' || body[0] > '9' {
		return 0, false
	}
	for i := 0; i < len(body); i++ {
		if body[i] < '0' || body[i] > '9' {
			return 0, false
		}
	}
	v, err := strconv.ParseInt(s, 10, 64)
	if err != nil {
		return 0, false
	}
	return v, true
}

func builtin(t *Term) (*Term, bool) {
	if !t.isList || len(t.elems) != 3 {
		return nil, false
	}
	h := t.elems[0]
	if h.isList {
		return nil, false
	}
	op := h.atom
	if op != "+" && op != "-" && op != "*" && op != "<" {
		return nil, false
	}
	a, ok1 := intVal(t.elems[1])
	b, ok2 := intVal(t.elems[2])
	if !ok1 || !ok2 {
		return nil, false
	}
	if op == "<" {
		if a < b {
			return &Term{atom: "true"}, true
		}
		return &Term{atom: "false"}, true
	}
	x := big.NewInt(a)
	y := big.NewInt(b)
	r := new(big.Int)
	switch op {
	case "+":
		r.Add(x, y)
	case "-":
		r.Sub(x, y)
	case "*":
		r.Mul(x, y)
	}
	if !r.IsInt64() {
		return nil, false
	}
	return &Term{atom: r.String()}, true
}

func stepAt(t *Term) (*Term, int, bool) {
	if r, ok := builtin(t); ok {
		return r, 0, true
	}
	for _, ru := range rules {
		bs := newBinds()
		if matchPat(ru.L, t, bs) {
			return subst(ru.R, bs), ru.num, true
		}
	}
	if t.isList {
		for i, e := range t.elems {
			if r, n, ok := stepAt(e); ok {
				ne := make([]*Term, len(t.elems))
				copy(ne, t.elems)
				ne[i] = r
				return &Term{isList: true, elems: ne}, n, true
			}
		}
	}
	return nil, 0, false
}

func runEval(T *Term, trace bool, out *bufio.Writer) {
	t := T
	n := 0
	for {
		r, rn, ok := stepAt(t)
		if !ok {
			fmt.Fprintf(out, "%d: %s\n", n, t.String())
			return
		}
		if n == 300 {
			fmt.Fprintf(out, "no normal form after 300 steps\n")
			return
		}
		n++
		if size(r) > 1000 {
			fmt.Fprintf(out, "too large after %d steps\n", n)
			return
		}
		if trace {
			if rn == 0 {
				fmt.Fprintf(out, "builtin %s\n", r.String())
			} else {
				fmt.Fprintf(out, "#%d %s\n", rn, r.String())
			}
		}
		t = r
	}
}

func errOut(out *bufio.Writer, msg string) {
	fmt.Fprintf(out, "error: %s\n", msg)
}

func process(line string, out *bufio.Writer) {
	toks := tokenize(line)
	if len(toks) == 0 {
		return
	}
	cmd := toks[0]
	args := toks[1:]
	for _, a := range args {
		if strings.HasPrefix(a, "?") && !validVar(a) {
			errOut(out, "bad variable "+a)
			return
		}
	}
	switch cmd {
	case "rule":
		p := &parser{toks: args}
		L, e := p.term()
		if e != "" {
			errOut(out, e)
			return
		}
		if p.pos >= len(args) || args[p.pos] != "=>" {
			errOut(out, "expected =>")
			return
		}
		p.pos++
		R, e2 := p.term()
		if e2 != "" {
			errOut(out, e2)
			return
		}
		if p.pos < len(args) {
			errOut(out, "trailing input")
			return
		}
		if isVarAtom(L) {
			errOut(out, "bad left side")
			return
		}
		if x := misplacedPattern(L); x != "" {
			errOut(out, "misplaced sequence variable "+x)
			return
		}
		if isSeqVar(R) {
			errOut(out, "misplaced sequence variable "+R.atom)
			return
		}
		bound := map[string]bool{}
		collectVars(L, bound)
		if x := firstVar(R, bound); x != "" {
			errOut(out, "unbound variable "+x)
			return
		}
		rules = append(rules, Rule{num: nextNum, L: L, R: R})
		fmt.Fprintf(out, "rule %d\n", nextNum)
		nextNum++
	case "drop":
		arg := ""
		if len(args) > 0 {
			arg = args[0]
		}
		n, err := strconv.Atoi(arg)
		idx := -1
		if err == nil {
			for i := range rules {
				if rules[i].num == n {
					idx = i
					break
				}
			}
		}
		if idx < 0 {
			fmt.Fprintf(out, "error: no rule %s\n", arg)
		} else {
			rules = append(rules[:idx], rules[idx+1:]...)
			fmt.Fprintf(out, "dropped %d\n", n)
		}
	case "rules":
		if len(rules) == 0 {
			fmt.Fprintf(out, "no rules\n")
			return
		}
		for _, r := range rules {
			fmt.Fprintf(out, "%d: %s => %s\n", r.num, r.L.String(), r.R.String())
		}
	case "match":
		p := &parser{toks: args}
		P, e := p.term()
		if e != "" {
			errOut(out, e)
			return
		}
		T, e2 := p.term()
		if e2 != "" {
			errOut(out, e2)
			return
		}
		if p.pos < len(args) {
			errOut(out, "trailing input")
			return
		}
		if x := misplacedPattern(P); x != "" {
			errOut(out, "misplaced sequence variable "+x)
			return
		}
		if x := firstVar(T, nil); x != "" {
			errOut(out, "variable in term "+x)
			return
		}
		bs := newBinds()
		if !matchPat(P, T, bs) {
			fmt.Fprintf(out, "no match\n")
			return
		}
		set := map[string]bool{}
		collectVars(P, set)
		names := make([]string, 0, len(set))
		for k := range set {
			names = append(names, k)
		}
		sort.Strings(names)
		var sb strings.Builder
		sb.WriteString("match")
		for _, nm := range names {
			if strings.HasPrefix(nm, "?*") {
				sb.WriteString(" " + nm + "=[")
				for i, e := range bs.seq[nm] {
					if i > 0 {
						sb.WriteByte(' ')
					}
					sb.WriteString(e.String())
				}
				sb.WriteString("]")
			} else {
				sb.WriteString(" " + nm + "=" + bs.single[nm].String())
			}
		}
		sb.WriteByte('\n')
		out.WriteString(sb.String())
	case "eval", "trace":
		p := &parser{toks: args}
		T, e := p.term()
		if e != "" {
			errOut(out, e)
			return
		}
		if p.pos < len(args) {
			errOut(out, "trailing input")
			return
		}
		if x := firstVar(T, nil); x != "" {
			errOut(out, "variable in term "+x)
			return
		}
		runEval(T, cmd == "trace", out)
	}
}

func main() {
	out := bufio.NewWriter(os.Stdout)
	defer out.Flush()
	sc := bufio.NewScanner(os.Stdin)
	sc.Buffer(make([]byte, 1<<20), 1<<30)
	for sc.Scan() {
		process(sc.Text(), out)
	}
}
```