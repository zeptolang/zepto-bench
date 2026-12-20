```go
package main

import (
	"fmt"
	"io"
	"math/big"
	"os"
	"strconv"
	"strings"
)

const maxStack = 1000

type instr struct {
	num  int
	name string
	args []string
}

type prec struct {
	num int
	msg string
	in  *instr
}

type rinstr struct {
	op     string
	line   int
	val    int64
	target int
}

type vm struct {
	stack []int64
	calls []int
	mem   [256]int64
	input []int64
	inPos int
	out   []byte
	pc    int
}

func isLetter(c byte) bool { return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') }
func isDigit(c byte) bool  { return c >= '0' && c <= '9' }

func validLabel(s string) bool {
	if len(s) == 0 {
		return false
	}
	if !(isLetter(s[0]) || s[0] == '_') {
		return false
	}
	for i := 1; i < len(s); i++ {
		c := s[i]
		if !(isLetter(c) || isDigit(c) || c == '_') {
			return false
		}
	}
	return true
}

func splitTokens(s string) []string {
	return strings.FieldsFunc(s, func(r rune) bool { return r == ' ' || r == '\t' })
}

func parseSigned(s string) (int64, bool) {
	t := s
	if len(t) > 0 && t[0] == '-' {
		t = t[1:]
	}
	if len(t) == 0 {
		return 0, false
	}
	for i := 0; i < len(t); i++ {
		if !isDigit(t[i]) {
			return 0, false
		}
	}
	v, err := strconv.ParseInt(s, 10, 64)
	if err != nil {
		return 0, false
	}
	return v, true
}

func parseCell(s string) (int64, bool) {
	if len(s) == 0 {
		return 0, false
	}
	for i := 0; i < len(s); i++ {
		if !isDigit(s[i]) {
			return 0, false
		}
	}
	v, err := strconv.ParseInt(s, 10, 64)
	if err != nil || v > 255 {
		return 0, false
	}
	return v, true
}

var knownOne = map[string]bool{"push": true, "load": true, "store": true, "jmp": true, "jz": true, "jnz": true, "call": true}
var knownZero = map[string]bool{
	"pop": true, "dup": true, "swap": true, "over": true, "rot": true,
	"add": true, "sub": true, "mul": true, "div": true, "mod": true, "neg": true,
	"eq": true, "lt": true, "gt": true, "not": true, "depth": true,
	"loadi": true, "storei": true, "ret": true, "print": true, "emit": true,
	"read": true, "halt": true,
}

func checkInstr(in *instr, labelIdx map[string]int) string {
	name := in.name
	if !knownOne[name] && !knownZero[name] {
		return "unknown instruction " + name
	}
	nargs := 0
	if knownOne[name] {
		nargs = 1
	}
	if len(in.args) != nargs {
		return "wrong operand count"
	}
	if nargs == 0 {
		return ""
	}
	a := in.args[0]
	switch name {
	case "push":
		if _, ok := parseSigned(a); !ok {
			return "bad operand " + a
		}
	case "load", "store":
		if _, ok := parseCell(a); !ok {
			return "bad operand " + a
		}
	case "jmp", "jz", "jnz", "call":
		if !validLabel(a) {
			return "bad operand " + a
		}
		if _, ok := labelIdx[a]; !ok {
			return "undefined label " + a
		}
	}
	return ""
}

func arith(op string, a, b int64) (int64, bool) {
	x := big.NewInt(a)
	y := big.NewInt(b)
	z := new(big.Int)
	switch op {
	case "add":
		z.Add(x, y)
	case "sub":
		z.Sub(x, y)
	case "mul":
		z.Mul(x, y)
	}
	if !z.IsInt64() {
		return 0, false
	}
	return z.Int64(), true
}

func (m *vm) exec(in *rinstr) (string, bool) {
	const uf = "stack underflow"
	const of = "stack overflow"
	n := len(m.stack)
	s := m.stack
	next := m.pc + 1
	switch in.op {
	case "push":
		if n+1 > maxStack {
			return of, false
		}
		m.stack = append(s, in.val)
	case "pop":
		if n < 1 {
			return uf, false
		}
		m.stack = s[:n-1]
	case "dup":
		if n < 1 {
			return uf, false
		}
		if n+1 > maxStack {
			return of, false
		}
		m.stack = append(s, s[n-1])
	case "swap":
		if n < 2 {
			return uf, false
		}
		s[n-2], s[n-1] = s[n-1], s[n-2]
	case "over":
		if n < 2 {
			return uf, false
		}
		if n+1 > maxStack {
			return of, false
		}
		m.stack = append(s, s[n-2])
	case "rot":
		if n < 3 {
			return uf, false
		}
		x, y, z := s[n-3], s[n-2], s[n-1]
		s[n-3], s[n-2], s[n-1] = y, z, x
	case "add", "sub", "mul":
		if n < 2 {
			return uf, false
		}
		r, ok := arith(in.op, s[n-2], s[n-1])
		if !ok {
			return "integer overflow", false
		}
		s[n-2] = r
		m.stack = s[:n-1]
	case "div", "mod":
		if n < 2 {
			return uf, false
		}
		a, b := s[n-2], s[n-1]
		if b == 0 {
			return "division by zero", false
		}
		var r int64
		if in.op == "div" {
			if a == -1<<63 && b == -1 {
				return "integer overflow", false
			}
			r = a / b
		} else {
			if b == -1 {
				r = 0
			} else {
				r = a % b
			}
		}
		s[n-2] = r
		m.stack = s[:n-1]
	case "neg":
		if n < 1 {
			return uf, false
		}
		if s[n-1] == -1<<63 {
			return "integer overflow", false
		}
		s[n-1] = -s[n-1]
	case "eq", "lt", "gt":
		if n < 2 {
			return uf, false
		}
		a, b := s[n-2], s[n-1]
		var r int64
		switch in.op {
		case "eq":
			if a == b {
				r = 1
			}
		case "lt":
			if a < b {
				r = 1
			}
		case "gt":
			if a > b {
				r = 1
			}
		}
		s[n-2] = r
		m.stack = s[:n-1]
	case "not":
		if n < 1 {
			return uf, false
		}
		if s[n-1] == 0 {
			s[n-1] = 1
		} else {
			s[n-1] = 0
		}
	case "depth":
		if n+1 > maxStack {
			return of, false
		}
		m.stack = append(s, int64(n))
	case "load":
		if n+1 > maxStack {
			return of, false
		}
		m.stack = append(s, m.mem[in.val])
	case "store":
		if n < 1 {
			return uf, false
		}
		m.mem[in.val] = s[n-1]
		m.stack = s[:n-1]
	case "loadi":
		if n < 1 {
			return uf, false
		}
		k := s[n-1]
		if k < 0 || k > 255 {
			return "bad address", false
		}
		s[n-1] = m.mem[k]
	case "storei":
		if n < 2 {
			return uf, false
		}
		k := s[n-1]
		if k < 0 || k > 255 {
			return "bad address", false
		}
		m.mem[k] = s[n-2]
		m.stack = s[:n-2]
	case "jmp":
		next = in.target
	case "jz", "jnz":
		if n < 1 {
			return uf, false
		}
		a := s[n-1]
		m.stack = s[:n-1]
		if (a == 0) == (in.op == "jz") {
			next = in.target
		}
	case "call":
		if len(m.calls) >= 100 {
			return "call stack overflow", false
		}
		m.calls = append(m.calls, m.pc+1)
		next = in.target
	case "ret":
		if len(m.calls) == 0 {
			return "return without call", false
		}
		next = m.calls[len(m.calls)-1]
		m.calls = m.calls[:len(m.calls)-1]
	case "print":
		if n < 1 {
			return uf, false
		}
		m.out = strconv.AppendInt(m.out, s[n-1], 10)
		m.out = append(m.out, '\n')
		m.stack = s[:n-1]
	case "emit":
		if n < 1 {
			return uf, false
		}
		a := s[n-1]
		if !(a == 10 || (a >= 32 && a <= 126)) {
			return "bad character", false
		}
		m.out = append(m.out, byte(a))
		m.stack = s[:n-1]
	case "read":
		if m.inPos >= len(m.input) {
			return "end of input", false
		}
		if n+1 > maxStack {
			return of, false
		}
		m.stack = append(s, m.input[m.inPos])
		m.inPos++
	case "halt":
		return "", true
	}
	m.pc = next
	return "", false
}

func main() {
	data, _ := io.ReadAll(os.Stdin)
	lines := strings.Split(string(data), "\n")
	sep := -1
	for i, l := range lines {
		if l == "---" {
			sep = i
			break
		}
	}
	var progLines []string
	var inputText string
	if sep < 0 {
		progLines = lines
	} else {
		progLines = lines[:sep]
		inputText = strings.Join(lines[sep+1:], "\n")
	}

	var input []int64
	for _, f := range strings.Fields(inputText) {
		v, err := strconv.ParseInt(f, 10, 64)
		if err == nil {
			input = append(input, v)
		}
	}

	// Pass 1: labels and instructions.
	seen := map[string]bool{}
	labelIdx := map[string]int{}
	var pending []string
	var instrs []*instr
	var recs []prec
	for i, raw := range progLines {
		num := i + 1
		s := raw
		if k := strings.IndexByte(s, ';'); k >= 0 {
			s = s[:k]
		}
		toks := splitTokens(s)
		msg := ""
		hasLabel := false
		label := ""
		if len(toks) > 0 && strings.HasSuffix(toks[0], ":") {
			hasLabel = true
			label = toks[0][:len(toks[0])-1]
			toks = toks[1:]
		}
		if hasLabel {
			if !validLabel(label) {
				msg = "bad label"
			} else if seen[label] {
				msg = "duplicate label " + label
			} else {
				seen[label] = true
				pending = append(pending, label)
			}
		}
		var in *instr
		if len(toks) > 0 {
			idx := len(instrs)
			for _, p := range pending {
				labelIdx[p] = idx
			}
			pending = nil
			in = &instr{num: num, name: toks[0], args: toks[1:]}
			instrs = append(instrs, in)
		}
		recs = append(recs, prec{num: num, msg: msg, in: in})
	}
	for _, p := range pending {
		labelIdx[p] = len(instrs)
	}

	// Pass 2: errors.
	var errs []string
	for _, r := range recs {
		msg := r.msg
		if msg == "" && r.in != nil {
			msg = checkInstr(r.in, labelIdx)
		}
		if msg != "" {
			errs = append(errs, fmt.Sprintf("error line %d: %s", r.num, msg))
		}
	}
	if len(errs) > 0 {
		var sb strings.Builder
		for _, e := range errs {
			sb.WriteString(e)
			sb.WriteByte('\n')
		}
		sb.WriteString(fmt.Sprintf("failed: %d\n", len(errs)))
		fmt.Print(sb.String())
		os.Exit(0)
	}

	// Build runtime program.
	prog := make([]rinstr, 0, len(instrs))
	for _, in := range instrs {
		r := rinstr{op: in.name, line: in.num}
		switch in.name {
		case "push":
			v, _ := parseSigned(in.args[0])
			r.val = v
		case "load", "store":
			v, _ := parseCell(in.args[0])
			r.val = v
		case "jmp", "jz", "jnz", "call":
			r.target = labelIdx[in.args[0]]
		}
		prog = append(prog, r)
	}

	m := &vm{input: input}
	steps := 0
	maxDepth := 0
	status := "halted"
	for {
		if m.pc >= len(prog) {
			break
		}
		in := &prog[m.pc]
		if steps >= 100000 {
			status = fmt.Sprintf("error line %d: step limit", in.line)
			break
		}
		steps++
		msg, halt := m.exec(in)
		if len(m.stack) > maxDepth {
			maxDepth = len(m.stack)
		}
		if halt {
			break
		}
		if msg != "" {
			status = fmt.Sprintf("error line %d: %s", in.line, msg)
			break
		}
	}

	var sb strings.Builder
	sb.Write(m.out)
	if len(m.out) > 0 && m.out[len(m.out)-1] != '\n' {
		sb.WriteByte('\n')
	}
	sb.WriteString(status)
	sb.WriteByte('\n')
	sb.WriteString(fmt.Sprintf("steps %d max %d\n", steps, maxDepth))
	if len(m.stack) == 0 {
		sb.WriteString("stack: empty\n")
	} else {
		sb.WriteString("stack:")
		for _, v := range m.stack {
			sb.WriteByte(' ')
			sb.WriteString(strconv.FormatInt(v, 10))
		}
		sb.WriteByte('\n')
	}
	any := false
	for k := 0; k < 256; k++ {
		if m.mem[k] != 0 {
			if !any {
				sb.WriteString("memory:")
				any = true
			}
			sb.WriteString(fmt.Sprintf(" %d=%d", k, m.mem[k]))
		}
	}
	if !any {
		sb.WriteString("memory: empty")
	}
	sb.WriteByte('\n')
	fmt.Print(sb.String())
	os.Exit(0)
}
```