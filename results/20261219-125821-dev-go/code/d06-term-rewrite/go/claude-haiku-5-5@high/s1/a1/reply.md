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
	isList bool
	atom   string
	elems  []*Term
}

type Rule struct {
	num int
	L   *Term
	R   *Term
}

type binds struct {
	single map[string]*Term
	seq    map[string][]*Term
}

var rules []Rule
var nextNum = 1
var out *bufio.Writer

func isSep(c byte) bool {
	return c == ' ' || c == '\t' || c == '\r' || c == '(' || c == ')'
}

func tokenize(line string) []string {
	var toks []string
	i := 0
	for i < len(line) {
		c := line[i]
		if c == ' ' || c == '\t' || c == '\r' {
			i++
			continue
		}
		if c == '(' || c == ')' {
			toks = append(toks, line[i:i+1])
			i++
			continue
		}
		j := i
		for j < len(line) && !isSep(line[j]) {
			j++
		}
		toks = append(toks, line[i:j])
		i = j
	}
	return toks
}

func isVar(a string) bool    { return len(a) > 0 && a[0] == '?' }
func isSeqVar(a string) bool { return len(a) > 1 && a[0] == '?' && a[1] == '*' }

func validVar(a string) bool {
	if len(a) < 2 || a[0] != '?' {
		return false
	}
	s := a[1:]
	if s[0] == '*' {
		s = s[1:]
	}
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

func checkBadVar(args []string) error {
	for _, a := range args {
		if len(a) > 0 && a[0] == '?' && !validVar(a) {
			return errors.New("bad variable " + a)
		}
	}
	return nil
}

type parser struct {
	toks []string
	pos  int
}

func (p *parser) parseTerm() (*Term, error) {
	if p.pos >= len(p.toks) {
		return nil, errors.New("unexpected end")
	}
	tok := p.toks[p.pos]
	p.pos++
	switch tok {
	case ")":
		return nil, errors.New("unexpected )")
	case "(":
		t := &Term{isList: true, elems: []*Term{}}
		for {
			if p.pos >= len(p.toks) {
				return nil, errors.New("unexpected end")
			}
			if p.toks[p.pos] == ")" {
				p.pos++
				return t, nil
			}
			e, err := p.parseTerm()
			if err != nil {
				return nil, err
			}
			t.elems = append(t.elems, e)
		}
	}
	return &Term{atom: tok}, nil
}

func parseInt(s string) (int64, bool) {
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

// misplacedRec returns the first misplaced sequence variable, or "".
func misplacedRec(t *Term, allowed, pattern bool) string {
	if !t.isList {
		if isSeqVar(t.atom) && !allowed {
			return t.atom
		}
		return ""
	}
	n := len(t.elems)
	for i, e := range t.elems {
		a := true
		if pattern {
			a = i == n-1
		}
		if r := misplacedRec(e, a, pattern); r != "" {
			return r
		}
	}
	return ""
}

func collectVars(t *Term, acc []string) []string {
	if !t.isList {
		if isVar(t.atom) {
			acc = append(acc, t.atom)
		}
		return acc
	}
	for _, e := range t.elems {
		acc = collectVars(e, acc)
	}
	return acc
}

func match(p, t *Term, b *binds) bool {
	if !p.isList {
		if isVar(p.atom) {
			if v, ok := b.single[p.atom]; ok {
				return termEq(v, t)
			}
			if b.single == nil {
				b.single = map[string]*Term{}
			}
			b.single[p.atom] = t
			return true
		}
		return !t.isList && t.atom == p.atom
	}
	n := len(p.elems)
	seqVar := ""
	if n > 0 && !p.elems[n-1].isList && isSeqVar(p.elems[n-1].atom) {
		seqVar = p.elems[n-1].atom
		n--
	}
	if !t.isList {
		return false
	}
	if seqVar == "" {
		if len(t.elems) != n {
			return false
		}
	} else if len(t.elems) < n {
		return false
	}
	for i := 0; i < n; i++ {
		if !match(p.elems[i], t.elems[i], b) {
			return false
		}
	}
	if seqVar == "" {
		return true
	}
	rest := t.elems[n:]
	if prev, ok := b.seq[seqVar]; ok {
		return seqEq(prev, rest)
	}
	if b.seq == nil {
		b.seq = map[string][]*Term{}
	}
	b.seq[seqVar] = rest
	return true
}

func instantiate(r *Term, b *binds) *Term {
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
			elems = append(elems, instantiate(e, b))
		}
	}
	return &Term{isList: true, elems: elems}
}

func builtin(t *Term) (*Term, bool) {
	if !t.isList || len(t.elems) != 3 {
		return nil, false
	}
	op, a, b := t.elems[0], t.elems[1], t.elems[2]
	if op.isList || a.isList || b.isList {
		return nil, false
	}
	x, ok1 := parseInt(a.atom)
	y, ok2 := parseInt(b.atom)
	if !ok1 || !ok2 {
		return nil, false
	}
	bx, by := big.NewInt(x), big.NewInt(y)
	switch op.atom {
	case "+", "-", "*":
		r := new(big.Int)
		switch op.atom {
		case "+":
			r.Add(bx, by)
		case "-":
			r.Sub(bx, by)
		case "*":
			r.Mul(bx, by)
		}
		if !r.IsInt64() {
			return nil, false
		}
		return &Term{atom: r.String()}, true
	case "<":
		if x < y {
			return &Term{atom: "true"}, true
		}
		return &Term{atom: "false"}, true
	}
	return nil, false
}

func step(t *Term) (*Term, bool, string) {
	if r, ok := builtin(t); ok {
		return r, true, "builtin"
	}
	for i := range rules {
		var b binds
		if match(rules[i].L, t, &b) {
			return instantiate(rules[i].R, &b), true, "#" + strconv.Itoa(rules[i].num)
		}
	}
	if t.isList {
		for i, e := range t.elems {
			ne, ok, info := step(e)
			if ok {
				elems := make([]*Term, len(t.elems))
				copy(elems, t.elems)
				elems[i] = ne
				return &Term{isList: true, elems: elems}, true, info
			}
		}
	}
	return nil, false, ""
}

func evalTerm(t *Term, tr bool) {
	cur := t
	n := 0
	for {
		nt, ok, info := step(cur)
		if !ok {
			fmt.Fprintf(out, "%d: %s\n", n, str(cur))
			return
		}
		if n == 300 {
			fmt.Fprintf(out, "no normal form after 300 steps\n")
			return
		}
		n++
		if size(nt) > 1000 {
			fmt.Fprintf(out, "too large after %d steps\n", n)
			return
		}
		if tr {
			fmt.Fprintf(out, "%s %s\n", info, str(nt))
		}
		cur = nt
	}
}

func printErr(err error) {
	fmt.Fprintf(out, "error: %s\n", err.Error())
}

func cmdRule(args []string) {
	if err := checkBadVar(args); err != nil {
		printErr(err)
		return
	}
	p := &parser{toks: args}
	L, err := p.parseTerm()
	if err != nil {
		printErr(err)
		return
	}
	if p.pos >= len(args) || args[p.pos] != "=>" {
		printErr(errors.New("expected =>"))
		return
	}
	p.pos++
	R, err := p.parseTerm()
	if err != nil {
		printErr(err)
		return
	}
	if p.pos < len(args) {
		printErr(errors.New("trailing input"))
		return
	}
	if !L.isList && isVar(L.atom) {
		printErr(errors.New("bad left side"))
		return
	}
	if x := misplacedRec(L, false, true); x != "" {
		printErr(errors.New("misplaced sequence variable " + x))
		return
	}
	if x := misplacedRec(R, false, false); x != "" {
		printErr(errors.New("misplaced sequence variable " + x))
		return
	}
	lv := map[string]bool{}
	for _, v := range collectVars(L, nil) {
		lv[v] = true
	}
	for _, v := range collectVars(R, nil) {
		if !lv[v] {
			printErr(errors.New("unbound variable " + v))
			return
		}
	}
	rules = append(rules, Rule{num: nextNum, L: L, R: R})
	fmt.Fprintf(out, "rule %d\n", nextNum)
	nextNum++
}

func cmdDrop(args []string) {
	if len(args) == 0 {
		fmt.Fprintf(out, "error: no rule \n")
		return
	}
	n, err := strconv.Atoi(args[0])
	if err != nil {
		fmt.Fprintf(out, "error: no rule %s\n", args[0])
		return
	}
	for i := range rules {
		if rules[i].num == n {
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
	for _, r := range rules {
		fmt.Fprintf(out, "%d: %s => %s\n", r.num, str(r.L), str(r.R))
	}
}

func cmdMatch(args []string) {
	if err := checkBadVar(args); err != nil {
		printErr(err)
		return
	}
	p := &parser{toks: args}
	P, err := p.parseTerm()
	if err != nil {
		printErr(err)
		return
	}
	T, err := p.parseTerm()
	if err != nil {
		printErr(err)
		return
	}
	if p.pos < len(args) {
		printErr(errors.New("trailing input"))
		return
	}
	if x := misplacedRec(P, false, true); x != "" {
		printErr(errors.New("misplaced sequence variable " + x))
		return
	}
	if vs := collectVars(T, nil); len(vs) > 0 {
		printErr(errors.New("variable in term " + vs[0]))
		return
	}
	var b binds
	if !match(P, T, &b) {
		fmt.Fprintf(out, "no match\n")
		return
	}
	seen := map[string]bool{}
	var names []string
	for _, v := range collectVars(P, nil) {
		if !seen[v] {
			seen[v] = true
			names = append(names, v)
		}
	}
	sort.Strings(names)
	var sb strings.Builder
	sb.WriteString("match")
	for _, name := range names {
		sb.WriteByte(' ')
		sb.WriteString(name)
		sb.WriteByte('=')
		if isSeqVar(name) {
			sb.WriteByte('[')
			for i, e := range b.seq[name] {
				if i > 0 {
					sb.WriteByte(' ')
				}
				writeTerm(&sb, e)
			}
			sb.WriteByte(']')
		} else {
			writeTerm(&sb, b.single[name])
		}
	}
	sb.WriteByte('\n')
	out.WriteString(sb.String())
}

func cmdEval(args []string, tr bool) {
	if err := checkBadVar(args); err != nil {
		printErr(err)
		return
	}
	p := &parser{toks: args}
	T, err := p.parseTerm()
	if err != nil {
		printErr(err)
		return
	}
	if p.pos < len(args) {
		printErr(errors.New("trailing input"))
		return
	}
	if vs := collectVars(T, nil); len(vs) > 0 {
		printErr(errors.New("variable in term " + vs[0]))
		return
	}
	evalTerm(T, tr)
}

func main() {
	out = bufio.NewWriterSize(os.Stdout, 1<<16)
	defer out.Flush()
	sc := bufio.NewScanner(os.Stdin)
	sc.Buffer(make([]byte, 1<<20), 1<<26)
	for sc.Scan() {
		toks := tokenize(sc.Text())
		if len(toks) == 0 {
			continue
		}
		args := toks[1:]
		switch toks[0] {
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
}
```