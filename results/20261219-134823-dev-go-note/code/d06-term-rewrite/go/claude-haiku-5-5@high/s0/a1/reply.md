This is a single-file Go program. I haven't compiled or run it. The parser, matcher, rewriter and command handling follow the spec as written.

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
	isList bool
	atom   string
	elems  []*Term
}

type perr string

type Rule struct {
	num  int
	L, R *Term
}

var rules []Rule
var nextNum = 1
var out *bufio.Writer

func tokenize(line string) []string {
	var toks []string
	var buf []byte
	flush := func() {
		if len(buf) > 0 {
			toks = append(toks, string(buf))
			buf = buf[:0]
		}
	}
	for i := 0; i < len(line); i++ {
		c := line[i]
		switch {
		case c == ' ' || c == '\t' || c == '\r':
			flush()
		case c == '(':
			flush()
			toks = append(toks, "(")
		case c == ')':
			flush()
			toks = append(toks, ")")
		default:
			buf = append(buf, c)
		}
	}
	flush()
	return toks
}

type parser struct {
	toks []string
	pos  int
}

func (p *parser) term() *Term {
	if p.pos >= len(p.toks) {
		panic(perr("unexpected end"))
	}
	t := p.toks[p.pos]
	if t == ")" {
		panic(perr("unexpected )"))
	}
	p.pos++
	if t == "(" {
		elems := []*Term{}
		for {
			if p.pos >= len(p.toks) {
				panic(perr("unexpected end"))
			}
			if p.toks[p.pos] == ")" {
				p.pos++
				break
			}
			elems = append(elems, p.term())
		}
		return &Term{isList: true, elems: elems}
	}
	return &Term{atom: t}
}

func (p *parser) end() {
	if p.pos < len(p.toks) {
		panic(perr("trailing input"))
	}
}

func validVar(s string) bool {
	if len(s) < 2 || s[0] != '?' {
		return false
	}
	name := s[1:]
	if name[0] == '*' {
		name = name[1:]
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

func isVar(s string) bool    { return len(s) > 0 && s[0] == '?' }
func isSeqVar(s string) bool { return len(s) > 1 && s[0] == '?' && s[1] == '*' }

func checkVars(args []string) {
	for _, a := range args {
		if strings.HasPrefix(a, "?") && !validVar(a) {
			panic(perr("bad variable " + a))
		}
	}
}

func intOf(t *Term) (*big.Int, bool) {
	if t.isList {
		return nil, false
	}
	s := t.atom
	body := s
	if strings.HasPrefix(s, "-") {
		body = s[1:]
	}
	if body == "0" {
		if s == "0" {
			return big.NewInt(0), true
		}
		return nil, false
	}
	if len(body) == 0 || body[0] < '1' || body[0] > '9' {
		return nil, false
	}
	for i := 1; i < len(body); i++ {
		if body[i] < '0' || body[i] > '9' {
			return nil, false
		}
	}
	v, ok := new(big.Int).SetString(s, 10)
	if !ok || !v.IsInt64() {
		return nil, false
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
	a, ok1 := intOf(t.elems[1])
	b, ok2 := intOf(t.elems[2])
	if !ok1 || !ok2 {
		return nil, false
	}
	if op == "<" {
		if a.Cmp(b) < 0 {
			return &Term{atom: "true"}, true
		}
		return &Term{atom: "false"}, true
	}
	var c *big.Int
	switch op {
	case "+":
		c = new(big.Int).Add(a, b)
	case "-":
		c = new(big.Int).Sub(a, b)
	default:
		c = new(big.Int).Mul(a, b)
	}
	if !c.IsInt64() {
		return nil, false
	}
	return &Term{atom: c.String()}, true
}

type bindings struct {
	single map[string]*Term
	seq    map[string][]*Term
}

func newBindings() *bindings {
	return &bindings{single: map[string]*Term{}, seq: map[string][]*Term{}}
}

func eq(a, b *Term) bool {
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
		if !eq(a.elems[i], b.elems[i]) {
			return false
		}
	}
	return true
}

func matchPat(p, t *Term, b *bindings) bool {
	if !p.isList {
		if !isVar(p.atom) {
			return !t.isList && t.atom == p.atom
		}
		if isSeqVar(p.atom) {
			return false
		}
		if old, ok := b.single[p.atom]; ok {
			return eq(old, t)
		}
		b.single[p.atom] = t
		return true
	}
	if !t.isList {
		return false
	}
	n := len(p.elems)
	if n > 0 && !p.elems[n-1].isList && isSeqVar(p.elems[n-1].atom) {
		k := n - 1
		if len(t.elems) < k {
			return false
		}
		for i := 0; i < k; i++ {
			if !matchPat(p.elems[i], t.elems[i], b) {
				return false
			}
		}
		rest := t.elems[k:]
		name := p.elems[n-1].atom
		if old, ok := b.seq[name]; ok {
			if len(old) != len(rest) {
				return false
			}
			for i := range old {
				if !eq(old[i], rest[i]) {
					return false
				}
			}
			return true
		}
		b.seq[name] = rest
		return true
	}
	if len(t.elems) != n {
		return false
	}
	for i := range p.elems {
		if !matchPat(p.elems[i], t.elems[i], b) {
			return false
		}
	}
	return true
}

func build(r *Term, b *bindings) *Term {
	if !r.isList {
		if isVar(r.atom) {
			return b.single[r.atom]
		}
		return r
	}
	elems := make([]*Term, 0, len(r.elems))
	for _, e := range r.elems {
		if !e.isList && isSeqVar(e.atom) {
			elems = append(elems, b.seq[e.atom]...)
		} else {
			elems = append(elems, build(e, b))
		}
	}
	return &Term{isList: true, elems: elems}
}

func stepAt(t *Term) (*Term, string, bool) {
	if r, ok := builtin(t); ok {
		return r, "builtin", true
	}
	for _, ru := range rules {
		b := newBindings()
		if matchPat(ru.L, t, b) {
			return build(ru.R, b), "#" + strconv.Itoa(ru.num), true
		}
	}
	if t.isList {
		for i, e := range t.elems {
			if ne, info, ok := stepAt(e); ok {
				elems := make([]*Term, len(t.elems))
				copy(elems, t.elems)
				elems[i] = ne
				return &Term{isList: true, elems: elems}, info, true
			}
		}
	}
	return nil, "", false
}

// patMis returns the first misplaced sequence variable in a pattern.
func patMis(t *Term, allowed bool) string {
	if !t.isList {
		if isSeqVar(t.atom) && !allowed {
			return t.atom
		}
		return ""
	}
	n := len(t.elems)
	for i, e := range t.elems {
		if r := patMis(e, i == n-1); r != "" {
			return r
		}
	}
	return ""
}

// rhsMis returns the first misplaced sequence variable in a right side.
func rhsMis(t *Term, allowed bool) string {
	if !t.isList {
		if isSeqVar(t.atom) && !allowed {
			return t.atom
		}
		return ""
	}
	for _, e := range t.elems {
		if r := rhsMis(e, true); r != "" {
			return r
		}
	}
	return ""
}

func findVar(t *Term) string {
	if !t.isList {
		if isVar(t.atom) {
			return t.atom
		}
		return ""
	}
	for _, e := range t.elems {
		if r := findVar(e); r != "" {
			return r
		}
	}
	return ""
}

func findUnbound(t *Term, set map[string]bool) string {
	if !t.isList {
		if isVar(t.atom) && !set[t.atom] {
			return t.atom
		}
		return ""
	}
	for _, e := range t.elems {
		if r := findUnbound(e, set); r != "" {
			return r
		}
	}
	return ""
}

func collect(t *Term, set map[string]bool) {
	if !t.isList {
		if isVar(t.atom) {
			set[t.atom] = true
		}
		return
	}
	for _, e := range t.elems {
		collect(e, set)
	}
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

func writeTerm(sb *strings.Builder, t *Term) {
	if !t.isList {
		sb.WriteString(t.atom)
		return
	}
	sb.WriteByte('(')
	for i, e := range t.elems {
		if i > 0 {
			sb.WriteByte(' ')
		}
		writeTerm(sb, e)
	}
	sb.WriteByte(')')
}

func str(t *Term) string {
	var sb strings.Builder
	writeTerm(&sb, t)
	return sb.String()
}

func evaluate(T *Term, trace bool) {
	cur := T
	for n := 0; n < 300; n++ {
		next, info, ok := stepAt(cur)
		if !ok {
			fmt.Fprintf(out, "%d: %s\n", n, str(cur))
			return
		}
		cur = next
		if size(cur) > 1000 {
			fmt.Fprintf(out, "too large after %d steps\n", n+1)
			return
		}
		if trace {
			fmt.Fprintf(out, "%s %s\n", info, str(cur))
		}
	}
	if _, _, ok := stepAt(cur); !ok {
		fmt.Fprintf(out, "300: %s\n", str(cur))
		return
	}
	fmt.Fprintf(out, "no normal form after 300 steps\n")
}

func cmdRule(args []string) {
	checkVars(args)
	p := &parser{toks: args}
	L := p.term()
	if p.pos >= len(args) || args[p.pos] != "=>" {
		panic(perr("expected =>"))
	}
	p.pos++
	R := p.term()
	p.end()
	if !L.isList && isVar(L.atom) {
		panic(perr("bad left side"))
	}
	if m := patMis(L, false); m != "" {
		panic(perr("misplaced sequence variable " + m))
	}
	if m := rhsMis(R, false); m != "" {
		panic(perr("misplaced sequence variable " + m))
	}
	set := map[string]bool{}
	collect(L, set)
	if u := findUnbound(R, set); u != "" {
		panic(perr("unbound variable " + u))
	}
	rules = append(rules, Rule{num: nextNum, L: L, R: R})
	fmt.Fprintf(out, "rule %d\n", nextNum)
	nextNum++
}

func cmdDrop(args []string) {
	n, err := strconv.Atoi(args[0])
	if err != nil {
		fmt.Fprintf(out, "error: no rule %s\n", args[0])
		return
	}
	for i, ru := range rules {
		if ru.num == n {
			rules = append(rules[:i], rules[i+1:]...)
			fmt.Fprintf(out, "dropped %d\n", n)
			return
		}
	}
	fmt.Fprintf(out, "error: no rule %d\n", n)
}

func cmdRules() {
	if len(rules) == 0 {
		fmt.Fprintf(out, "no rules\n")
		return
	}
	for _, ru := range rules {
		fmt.Fprintf(out, "%d: %s => %s\n", ru.num, str(ru.L), str(ru.R))
	}
}

func cmdMatch(args []string) {
	checkVars(args)
	p := &parser{toks: args}
	P := p.term()
	T := p.term()
	p.end()
	if m := patMis(P, false); m != "" {
		panic(perr("misplaced sequence variable " + m))
	}
	if v := findVar(T); v != "" {
		panic(perr("variable in term " + v))
	}
	b := newBindings()
	if !matchPat(P, T, b) {
		fmt.Fprintf(out, "no match\n")
		return
	}
	keys := []string{}
	for k := range b.single {
		keys = append(keys, k)
	}
	for k := range b.seq {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	var sb strings.Builder
	sb.WriteString("match")
	for _, k := range keys {
		if isSeqVar(k) {
			sb.WriteString(" " + k + "=[")
			for i, e := range b.seq[k] {
				if i > 0 {
					sb.WriteByte(' ')
				}
				writeTerm(&sb, e)
			}
			sb.WriteString("]")
		} else {
			sb.WriteString(" " + k + "=")
			writeTerm(&sb, b.single[k])
		}
	}
	sb.WriteString("\n")
	out.WriteString(sb.String())
}

func cmdEval(args []string, trace bool) {
	checkVars(args)
	p := &parser{toks: args}
	T := p.term()
	p.end()
	if v := findVar(T); v != "" {
		panic(perr("variable in term " + v))
	}
	evaluate(T, trace)
}

func dispatch(cmd string, args []string) {
	defer func() {
		if r := recover(); r != nil {
			if e, ok := r.(perr); ok {
				fmt.Fprintf(out, "error: %s\n", string(e))
				return
			}
			panic(r)
		}
	}()
	switch cmd {
	case "rule":
		cmdRule(args)
	case "drop":
		cmdDrop(args)
	case "rules":
		cmdRules()
	case "match":
		cmdMatch(args)
	case "eval":
		cmdEval(args, false)
	case "trace":
		cmdEval(args, true)
	}
}

func main() {
	out = bufio.NewWriter(os.Stdout)
	defer out.Flush()
	sc := bufio.NewScanner(os.Stdin)
	sc.Buffer(make([]byte, 1<<20), 1<<28)
	for sc.Scan() {
		toks := tokenize(sc.Text())
		if len(toks) == 0 {
			continue
		}
		dispatch(toks[0], toks[1:])
	}
}
```