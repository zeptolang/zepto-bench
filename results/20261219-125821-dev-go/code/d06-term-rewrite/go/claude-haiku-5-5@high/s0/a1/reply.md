```go
package main

import (
	"bufio"
	"errors"
	"fmt"
	"math/big"
	"os"
	"sort"
	"strconv"
	"strings"
)

const (
	kNone = iota
	kSingle
	kSeq
	kBad
)

type Term struct {
	list  bool
	atom  string
	elems []*Term
}

type rule struct {
	num  int
	L, R *Term
}

var rules []rule
var nextNum = 1

func atomT(s string) *Term { return &Term{atom: s} }

func allName(s string) bool {
	if len(s) == 0 {
		return false
	}
	for i := 0; i < len(s); i++ {
		c := s[i]
		if !((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9')) {
			return false
		}
	}
	return true
}

func varKind(s string) int {
	if len(s) == 0 || s[0] != '?' {
		return kNone
	}
	if len(s) >= 2 && s[1] == '*' {
		if allName(s[2:]) {
			return kSeq
		}
		return kBad
	}
	if allName(s[1:]) {
		return kSingle
	}
	return kBad
}

func isSep(c byte) bool {
	return c == ' ' || c == '\t' || c == '\r' || c == '\n' || c == '(' || c == ')'
}

func tokenize(s string) []string {
	var toks []string
	i := 0
	for i < len(s) {
		c := s[i]
		if c == ' ' || c == '\t' || c == '\r' || c == '\n' {
			i++
			continue
		}
		if c == '(' || c == ')' {
			toks = append(toks, string(c))
			i++
			continue
		}
		j := i
		for j < len(s) && !isSep(s[j]) {
			j++
		}
		toks = append(toks, s[i:j])
		i = j
	}
	return toks
}

func writeTerm(sb *strings.Builder, t *Term) {
	if !t.list {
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

func size(t *Term) int {
	if !t.list {
		return 1
	}
	s := 1
	for _, e := range t.elems {
		s += size(e)
	}
	return s
}

func equal(a, b *Term) bool {
	if a.list != b.list {
		return false
	}
	if !a.list {
		return a.atom == b.atom
	}
	if len(a.elems) != len(b.elems) {
		return false
	}
	for i := range a.elems {
		if !equal(a.elems[i], b.elems[i]) {
			return false
		}
	}
	return true
}

func equalSeq(a, b []*Term) bool {
	if len(a) != len(b) {
		return false
	}
	for i := range a {
		if !equal(a[i], b[i]) {
			return false
		}
	}
	return true
}

type parser struct {
	toks []string
	pos  int
}

func (p *parser) term() (*Term, error) {
	if p.pos >= len(p.toks) {
		return nil, errors.New("unexpected end")
	}
	t := p.toks[p.pos]
	if t == ")" {
		return nil, errors.New("unexpected )")
	}
	p.pos++
	if t == "(" {
		lst := &Term{list: true, elems: []*Term{}}
		for {
			if p.pos >= len(p.toks) {
				return nil, errors.New("unexpected end")
			}
			if p.toks[p.pos] == ")" {
				p.pos++
				break
			}
			e, err := p.term()
			if err != nil {
				return nil, err
			}
			lst.elems = append(lst.elems, e)
		}
		return lst, nil
	}
	return atomT(t), nil
}

// misplaced finds the first misplaced sequence variable.
func misplaced(t *Term, allowed bool, rhs bool) (string, bool) {
	if t.list {
		for i, e := range t.elems {
			ok := rhs || i == len(t.elems)-1
			if name, bad := misplaced(e, ok, rhs); bad {
				return name, true
			}
		}
		return "", false
	}
	if varKind(t.atom) == kSeq && !allowed {
		return t.atom, true
	}
	return "", false
}

func collect(t *Term, singles, seqs map[string]bool) {
	if !t.list {
		switch varKind(t.atom) {
		case kSingle:
			singles[t.atom] = true
		case kSeq:
			seqs[t.atom] = true
		}
		return
	}
	for _, e := range t.elems {
		collect(e, singles, seqs)
	}
}

func firstUnbound(t *Term, singles, seqs map[string]bool) (string, bool) {
	if !t.list {
		k := varKind(t.atom)
		if (k == kSingle && !singles[t.atom]) || (k == kSeq && !seqs[t.atom]) {
			return t.atom, true
		}
		return "", false
	}
	for _, e := range t.elems {
		if x, ok := firstUnbound(e, singles, seqs); ok {
			return x, true
		}
	}
	return "", false
}

func firstVar(t *Term) (string, bool) {
	if !t.list {
		if varKind(t.atom) != kNone {
			return t.atom, true
		}
		return "", false
	}
	for _, e := range t.elems {
		if x, ok := firstVar(e); ok {
			return x, true
		}
	}
	return "", false
}

type bindings struct {
	single map[string]*Term
	seq    map[string][]*Term
}

func (b *bindings) match(p, t *Term) bool {
	if !p.list {
		switch varKind(p.atom) {
		case kSingle:
			if old, ok := b.single[p.atom]; ok {
				return equal(old, t)
			}
			if b.single == nil {
				b.single = make(map[string]*Term)
			}
			b.single[p.atom] = t
			return true
		case kSeq:
			return false
		}
		return !t.list && t.atom == p.atom
	}
	if !t.list {
		return false
	}
	n := len(p.elems)
	if n > 0 && !p.elems[n-1].list && varKind(p.elems[n-1].atom) == kSeq {
		k := n - 1
		if len(t.elems) < k {
			return false
		}
		for i := 0; i < k; i++ {
			if !b.match(p.elems[i], t.elems[i]) {
				return false
			}
		}
		rest := t.elems[k:]
		name := p.elems[n-1].atom
		if old, ok := b.seq[name]; ok {
			return equalSeq(old, rest)
		}
		if b.seq == nil {
			b.seq = make(map[string][]*Term)
		}
		b.seq[name] = rest
		return true
	}
	if len(t.elems) != n {
		return false
	}
	for i := range p.elems {
		if !b.match(p.elems[i], t.elems[i]) {
			return false
		}
	}
	return true
}

func subst(r *Term, b *bindings) *Term {
	if !r.list {
		if varKind(r.atom) == kSingle {
			return b.single[r.atom]
		}
		return r
	}
	elems := make([]*Term, 0, len(r.elems))
	for _, e := range r.elems {
		if !e.list && varKind(e.atom) == kSeq {
			elems = append(elems, b.seq[e.atom]...)
		} else {
			elems = append(elems, subst(e, b))
		}
	}
	return &Term{list: true, elems: elems}
}

func isInt(s string) bool {
	if s == "0" {
		return true
	}
	i := 0
	if len(s) > 0 && s[0] == '-' {
		i = 1
	}
	if i >= len(s) {
		return false
	}
	if s[i] < '1' || s[i] > '9' {
		return false
	}
	for j := i + 1; j < len(s); j++ {
		if s[j] < '0' || s[j] > '9' {
			return false
		}
	}
	_, err := strconv.ParseInt(s, 10, 64)
	return err == nil
}

func builtin(t *Term) (*Term, bool) {
	if len(t.elems) != 3 {
		return nil, false
	}
	h := t.elems[0]
	if h.list {
		return nil, false
	}
	a, b := t.elems[1], t.elems[2]
	if a.list || b.list {
		return nil, false
	}
	if !isInt(a.atom) || !isInt(b.atom) {
		return nil, false
	}
	x, _ := new(big.Int).SetString(a.atom, 10)
	y, _ := new(big.Int).SetString(b.atom, 10)
	var r *big.Int
	switch h.atom {
	case "+":
		r = new(big.Int).Add(x, y)
	case "-":
		r = new(big.Int).Sub(x, y)
	case "*":
		r = new(big.Int).Mul(x, y)
	case "<":
		if x.Cmp(y) < 0 {
			return atomT("true"), true
		}
		return atomT("false"), true
	default:
		return nil, false
	}
	if !r.IsInt64() {
		return nil, false
	}
	return atomT(r.String()), true
}

func applyAt(t *Term) (*Term, string, bool) {
	if t.list {
		if r, ok := builtin(t); ok {
			return r, "builtin", true
		}
	}
	for i := range rules {
		b := &bindings{}
		if b.match(rules[i].L, t) {
			return subst(rules[i].R, b), "#" + strconv.Itoa(rules[i].num), true
		}
	}
	return nil, "", false
}

func step(t *Term) (*Term, string, bool) {
	if r, w, ok := applyAt(t); ok {
		return r, w, true
	}
	if t.list {
		for i, e := range t.elems {
			if ne, w, ok := step(e); ok {
				elems := make([]*Term, len(t.elems))
				copy(elems, t.elems)
				elems[i] = ne
				return &Term{list: true, elems: elems}, w, true
			}
		}
	}
	return nil, "", false
}

func run(T *Term, traceMode bool, out *bufio.Writer) {
	cur := T
	n := 0
	for {
		next, what, ok := step(cur)
		if !ok {
			fmt.Fprintf(out, "%d: %s\n", n, str(cur))
			return
		}
		n++
		if size(next) > 1000 {
			fmt.Fprintf(out, "too large after %d steps\n", n)
			return
		}
		cur = next
		if traceMode {
			fmt.Fprintf(out, "%s %s\n", what, str(cur))
		}
		if n == 300 {
			if _, _, ok2 := step(cur); ok2 {
				fmt.Fprintf(out, "no normal form after 300 steps\n")
			} else {
				fmt.Fprintf(out, "%d: %s\n", n, str(cur))
			}
			return
		}
	}
}

func badVar(args []string) (string, bool) {
	for _, a := range args {
		if varKind(a) == kBad {
			return a, true
		}
	}
	return "", false
}

func process(line string, out *bufio.Writer) {
	toks := tokenize(line)
	if len(toks) == 0 {
		return
	}
	cmd := toks[0]
	args := toks[1:]
	fail := func(msg string) {
		fmt.Fprintf(out, "error: %s\n", msg)
	}
	switch cmd {
	case "rule":
		if x, bad := badVar(args); bad {
			fail("bad variable " + x)
			return
		}
		p := &parser{toks: args}
		L, err := p.term()
		if err != nil {
			fail(err.Error())
			return
		}
		if p.pos >= len(args) || args[p.pos] != "=>" {
			fail("expected =>")
			return
		}
		p.pos++
		R, err := p.term()
		if err != nil {
			fail(err.Error())
			return
		}
		if p.pos < len(args) {
			fail("trailing input")
			return
		}
		if !L.list && varKind(L.atom) != kNone {
			fail("bad left side")
			return
		}
		if name, bad := misplaced(L, false, false); bad {
			fail("misplaced sequence variable " + name)
			return
		}
		if name, bad := misplaced(R, false, true); bad {
			fail("misplaced sequence variable " + name)
			return
		}
		singles := map[string]bool{}
		seqs := map[string]bool{}
		collect(L, singles, seqs)
		if name, bad := firstUnbound(R, singles, seqs); bad {
			fail("unbound variable " + name)
			return
		}
		rules = append(rules, rule{num: nextNum, L: L, R: R})
		fmt.Fprintf(out, "rule %d\n", nextNum)
		nextNum++

	case "drop":
		if len(args) == 0 {
			fail("unexpected end")
			return
		}
		n, err := strconv.Atoi(args[0])
		if err != nil {
			fail("no rule " + args[0])
			return
		}
		idx := -1
		for i, r := range rules {
			if r.num == n {
				idx = i
				break
			}
		}
		if idx < 0 {
			fail("no rule " + strconv.Itoa(n))
			return
		}
		rules = append(rules[:idx], rules[idx+1:]...)
		fmt.Fprintf(out, "dropped %d\n", n)

	case "rules":
		if len(rules) == 0 {
			fmt.Fprintln(out, "no rules")
			return
		}
		for _, r := range rules {
			fmt.Fprintf(out, "%d: %s => %s\n", r.num, str(r.L), str(r.R))
		}

	case "match":
		if x, bad := badVar(args); bad {
			fail("bad variable " + x)
			return
		}
		p := &parser{toks: args}
		P, err := p.term()
		if err != nil {
			fail(err.Error())
			return
		}
		T, err := p.term()
		if err != nil {
			fail(err.Error())
			return
		}
		if p.pos < len(args) {
			fail("trailing input")
			return
		}
		if name, bad := misplaced(P, false, false); bad {
			fail("misplaced sequence variable " + name)
			return
		}
		if x, bad := firstVar(T); bad {
			fail("variable in term " + x)
			return
		}
		b := &bindings{}
		if !b.match(P, T) {
			fmt.Fprintln(out, "no match")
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
			sb.WriteByte(' ')
			if strings.HasPrefix(k, "?*") {
				sb.WriteString(k)
				sb.WriteString("=[")
				for i, e := range b.seq[k] {
					if i > 0 {
						sb.WriteByte(' ')
					}
					writeTerm(&sb, e)
				}
				sb.WriteByte(']')
			} else {
				sb.WriteString(k)
				sb.WriteByte('=')
				writeTerm(&sb, b.single[k])
			}
		}
		fmt.Fprintln(out, sb.String())

	case "eval", "trace":
		if x, bad := badVar(args); bad {
			fail("bad variable " + x)
			return
		}
		p := &parser{toks: args}
		T, err := p.term()
		if err != nil {
			fail(err.Error())
			return
		}
		if p.pos < len(args) {
			fail("trailing input")
			return
		}
		if x, bad := firstVar(T); bad {
			fail("variable in term " + x)
			return
		}
		run(T, cmd == "trace", out)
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
	out.Flush()
}
```