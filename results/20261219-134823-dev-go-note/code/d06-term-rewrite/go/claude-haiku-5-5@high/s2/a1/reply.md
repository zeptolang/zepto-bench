This is a single-file Go program. It parses terms and commands, matches patterns with single and sequence variables, applies built-in reductions before rules, and implements `eval` and `trace` with the 300-step and size-1000 limits. I have not compiled or run it.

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

type Term struct {
	List  bool
	Atom  string
	Elems []*Term
}

type rule struct {
	id   int
	L, R *Term
}

type binds struct {
	single map[string]*Term
	seq    map[string][]*Term
}

func newBinds() *binds {
	return &binds{single: map[string]*Term{}, seq: map[string][]*Term{}}
}

func isVarAtom(s string) bool { return len(s) > 0 && s[0] == '?' }
func isSeqAtom(s string) bool { return len(s) > 1 && s[0] == '?' && s[1] == '*' }
func isVar(t *Term) bool      { return !t.List && isVarAtom(t.Atom) && !isSeqAtom(t.Atom) }
func isSeqVar(t *Term) bool   { return !t.List && isSeqAtom(t.Atom) }

func validVar(s string) bool {
	name := s[1:]
	if strings.HasPrefix(s, "?*") {
		name = s[2:]
	}
	if name == "" {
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

func tokenize(line string) []string {
	var toks []string
	var cur strings.Builder
	flush := func() {
		if cur.Len() > 0 {
			toks = append(toks, cur.String())
			cur.Reset()
		}
	}
	for i := 0; i < len(line); i++ {
		c := line[i]
		if c == ' ' {
			flush()
		} else if c == '(' {
			flush()
			toks = append(toks, "(")
		} else if c == ')' {
			flush()
			toks = append(toks, ")")
		} else {
			cur.WriteByte(c)
		}
	}
	flush()
	return toks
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
		lst := &Term{List: true, Elems: []*Term{}}
		for {
			if p.pos >= len(p.toks) {
				return nil, errors.New("unexpected end")
			}
			if p.toks[p.pos] == ")" {
				p.pos++
				return lst, nil
			}
			e, err := p.term()
			if err != nil {
				return nil, err
			}
			lst.Elems = append(lst.Elems, e)
		}
	}
	return &Term{Atom: t}, nil
}

func writeTerm(sb *strings.Builder, t *Term) {
	if !t.List {
		sb.WriteString(t.Atom)
		return
	}
	sb.WriteByte('(')
	for i, e := range t.Elems {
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

func joinTerms(ts []*Term) string {
	parts := make([]string, len(ts))
	for i, t := range ts {
		parts[i] = str(t)
	}
	return strings.Join(parts, " ")
}

func size(t *Term) int {
	if !t.List {
		return 1
	}
	s := 1
	for _, e := range t.Elems {
		s += size(e)
	}
	return s
}

func termEq(a, b *Term) bool {
	if a.List != b.List {
		return false
	}
	if !a.List {
		return a.Atom == b.Atom
	}
	if len(a.Elems) != len(b.Elems) {
		return false
	}
	for i := range a.Elems {
		if !termEq(a.Elems[i], b.Elems[i]) {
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

func matchPat(p, t *Term, b *binds) bool {
	if !p.List {
		if isVar(p) {
			if old, ok := b.single[p.Atom]; ok {
				return termEq(old, t)
			}
			b.single[p.Atom] = t
			return true
		}
		return !t.List && t.Atom == p.Atom
	}
	if !t.List {
		return false
	}
	n := len(p.Elems)
	if n > 0 && isSeqVar(p.Elems[n-1]) {
		k := n - 1
		if len(t.Elems) < k {
			return false
		}
		for i := 0; i < k; i++ {
			if !matchPat(p.Elems[i], t.Elems[i], b) {
				return false
			}
		}
		seq := t.Elems[k:]
		name := p.Elems[n-1].Atom
		if old, ok := b.seq[name]; ok {
			return seqEq(old, seq)
		}
		b.seq[name] = seq
		return true
	}
	if len(t.Elems) != n {
		return false
	}
	for i := 0; i < n; i++ {
		if !matchPat(p.Elems[i], t.Elems[i], b) {
			return false
		}
	}
	return true
}

func inst(r *Term, b *binds) *Term {
	if !r.List {
		if isVar(r) {
			return b.single[r.Atom]
		}
		return r
	}
	out := &Term{List: true, Elems: make([]*Term, 0, len(r.Elems))}
	for _, e := range r.Elems {
		if isSeqVar(e) {
			out.Elems = append(out.Elems, b.seq[e.Atom]...)
		} else {
			out.Elems = append(out.Elems, inst(e, b))
		}
	}
	return out
}

func intVal(t *Term) (int64, bool) {
	if t.List {
		return 0, false
	}
	s := t.Atom
	if s == "0" {
		return 0, true
	}
	i := 0
	if len(s) > 0 && s[0] == '-' {
		i = 1
	}
	if len(s) <= i {
		return 0, false
	}
	if s[i] < '1' || s[i] > '9' {
		return 0, false
	}
	for j := i; j < len(s); j++ {
		if s[j] < '0' || s[j] > '9' {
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
	if !t.List || len(t.Elems) != 3 {
		return nil, false
	}
	h := t.Elems[0]
	if h.List {
		return nil, false
	}
	a, ok1 := intVal(t.Elems[1])
	b, ok2 := intVal(t.Elems[2])
	if !ok1 || !ok2 {
		return nil, false
	}
	switch h.Atom {
	case "+", "-", "*":
		x := big.NewInt(a)
		y := big.NewInt(b)
		r := new(big.Int)
		switch h.Atom {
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
		return &Term{Atom: r.String()}, true
	case "<":
		if a < b {
			return &Term{Atom: "true"}, true
		}
		return &Term{Atom: "false"}, true
	}
	return nil, false
}

func stepAt(t *Term, rules []rule) (*Term, int, bool) {
	if nt, ok := builtin(t); ok {
		return nt, 0, true
	}
	for _, r := range rules {
		b := newBinds()
		if matchPat(r.L, t, b) {
			return inst(r.R, b), r.id, true
		}
	}
	if t.List {
		for i, e := range t.Elems {
			if ne, via, ok := stepAt(e, rules); ok {
				elems := make([]*Term, len(t.Elems))
				copy(elems, t.Elems)
				elems[i] = ne
				return &Term{List: true, Elems: elems}, via, true
			}
		}
	}
	return nil, 0, false
}

// misplaced returns the first misplaced sequence variable in pre-order, or "".
func misplaced(t *Term, allowed, pattern bool) string {
	if !t.List {
		if isSeqVar(t) && !allowed {
			return t.Atom
		}
		return ""
	}
	n := len(t.Elems)
	for i, e := range t.Elems {
		a := !pattern || i == n-1
		if m := misplaced(e, a, pattern); m != "" {
			return m
		}
	}
	return ""
}

// firstVar returns the first variable atom (pre-order) satisfying pred, or "".
func firstVar(t *Term, pred func(string) bool) string {
	if !t.List {
		if isVarAtom(t.Atom) && pred(t.Atom) {
			return t.Atom
		}
		return ""
	}
	for _, e := range t.Elems {
		if r := firstVar(e, pred); r != "" {
			return r
		}
	}
	return ""
}

func collectVars(t *Term, set map[string]bool) {
	if !t.List {
		if isVarAtom(t.Atom) {
			set[t.Atom] = true
		}
		return
	}
	for _, e := range t.Elems {
		collectVars(e, set)
	}
}

func checkVars(args []string) error {
	for _, a := range args {
		if isVarAtom(a) && !validVar(a) {
			return fmt.Errorf("bad variable %s", a)
		}
	}
	return nil
}

func fail(out *bufio.Writer, err error) {
	fmt.Fprintf(out, "error: %s\n", err.Error())
}

func anyVar(string) bool { return true }

func runEval(out *bufio.Writer, T *Term, rules []rule, tr bool) {
	term := T
	steps := 0
	for {
		nt, via, ok := stepAt(term, rules)
		if !ok {
			fmt.Fprintf(out, "%d: %s\n", steps, str(term))
			return
		}
		if steps == 300 {
			fmt.Fprintln(out, "no normal form after 300 steps")
			return
		}
		steps++
		if size(nt) > 1000 {
			fmt.Fprintf(out, "too large after %d steps\n", steps)
			return
		}
		if tr {
			if via == 0 {
				fmt.Fprintf(out, "builtin %s\n", str(nt))
			} else {
				fmt.Fprintf(out, "#%d %s\n", via, str(nt))
			}
		}
		term = nt
	}
}

func main() {
	out := bufio.NewWriter(os.Stdout)
	defer out.Flush()
	sc := bufio.NewScanner(os.Stdin)
	sc.Buffer(make([]byte, 1<<20), 1<<26)
	var rules []rule
	nextID := 1
	for sc.Scan() {
		line := strings.TrimRight(sc.Text(), "\r")
		toks := tokenize(line)
		if len(toks) == 0 {
			continue
		}
		cmd, args := toks[0], toks[1:]
		switch cmd {
		case "rule":
			if err := checkVars(args); err != nil {
				fail(out, err)
				continue
			}
			p := &parser{toks: args}
			L, err := p.term()
			if err != nil {
				fail(out, err)
				continue
			}
			if p.pos >= len(args) || args[p.pos] != "=>" {
				fail(out, errors.New("expected =>"))
				continue
			}
			p.pos++
			R, err := p.term()
			if err != nil {
				fail(out, err)
				continue
			}
			if p.pos < len(args) {
				fail(out, errors.New("trailing input"))
				continue
			}
			if !L.List && isVarAtom(L.Atom) {
				fail(out, errors.New("bad left side"))
				continue
			}
			if m := misplaced(L, false, true); m != "" {
				fail(out, fmt.Errorf("misplaced sequence variable %s", m))
				continue
			}
			if m := misplaced(R, false, false); m != "" {
				fail(out, fmt.Errorf("misplaced sequence variable %s", m))
				continue
			}
			lset := map[string]bool{}
			collectVars(L, lset)
			if u := firstVar(R, func(s string) bool { return !lset[s] }); u != "" {
				fail(out, fmt.Errorf("unbound variable %s", u))
				continue
			}
			rules = append(rules, rule{id: nextID, L: L, R: R})
			fmt.Fprintf(out, "rule %d\n", nextID)
			nextID++
		case "drop":
			if len(args) == 0 {
				continue
			}
			n, err := strconv.Atoi(args[0])
			if err != nil {
				fmt.Fprintf(out, "error: no rule %s\n", args[0])
				continue
			}
			idx := -1
			for i, r := range rules {
				if r.id == n {
					idx = i
					break
				}
			}
			if idx < 0 {
				fmt.Fprintf(out, "error: no rule %d\n", n)
			} else {
				rules = append(rules[:idx], rules[idx+1:]...)
				fmt.Fprintf(out, "dropped %d\n", n)
			}
		case "rules":
			if len(rules) == 0 {
				fmt.Fprintln(out, "no rules")
			} else {
				for _, r := range rules {
					fmt.Fprintf(out, "%d: %s => %s\n", r.id, str(r.L), str(r.R))
				}
			}
		case "match":
			if err := checkVars(args); err != nil {
				fail(out, err)
				continue
			}
			p := &parser{toks: args}
			P, err := p.term()
			if err != nil {
				fail(out, err)
				continue
			}
			T, err := p.term()
			if err != nil {
				fail(out, err)
				continue
			}
			if p.pos < len(args) {
				fail(out, errors.New("trailing input"))
				continue
			}
			if m := misplaced(P, false, true); m != "" {
				fail(out, fmt.Errorf("misplaced sequence variable %s", m))
				continue
			}
			if v := firstVar(T, anyVar); v != "" {
				fail(out, fmt.Errorf("variable in term %s", v))
				continue
			}
			b := newBinds()
			if !matchPat(P, T, b) {
				fmt.Fprintln(out, "no match")
				continue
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
				sb.WriteString(" ")
				if s, ok := b.seq[k]; ok {
					sb.WriteString(k + "=[" + joinTerms(s) + "]")
				} else {
					sb.WriteString(k + "=" + str(b.single[k]))
				}
			}
			fmt.Fprintln(out, sb.String())
		case "eval", "trace":
			if err := checkVars(args); err != nil {
				fail(out, err)
				continue
			}
			p := &parser{toks: args}
			T, err := p.term()
			if err != nil {
				fail(out, err)
				continue
			}
			if p.pos < len(args) {
				fail(out, errors.New("trailing input"))
				continue
			}
			if v := firstVar(T, anyVar); v != "" {
				fail(out, fmt.Errorf("variable in term %s", v))
				continue
			}
			runEval(out, T, rules, cmd == "trace")
		}
	}
}
```