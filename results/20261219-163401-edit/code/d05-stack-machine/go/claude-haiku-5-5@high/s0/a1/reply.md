```go
package main

import (
	"bytes"
	"fmt"
	"io"
	"math"
	"os"
	"strconv"
	"strings"
)

const maxStack = 1000
const maxCalls = 100
const maxSteps = 100000

type line struct {
	no       int
	hasLabel bool
	label    string
	labelOK  bool
	hasInstr bool
	name     string
	ops      []string
}

type instr struct {
	line   int
	op     string
	val    int64
	target int
}

var oneOp = map[string]bool{
	"push": true, "load": true, "store": true, "jmp": true,
	"jz": true, "jnz": true, "call": true,
}

var noOp = map[string]bool{
	"pop": true, "dup": true, "swap": true, "over": true, "rot": true,
	"add": true, "sub": true, "mul": true, "div": true, "mod": true,
	"neg": true, "eq": true, "lt": true, "gt": true, "not": true,
	"depth": true, "loadi": true, "storei": true, "ret": true,
	"print": true, "emit": true, "read": true, "halt": true,
}

type machine struct {
	stack []int64
	calls []int
	mem   [256]int64
	in    []int64
	inPos int
	out   bytes.Buffer
}

func isLetter(c byte) bool {
	return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || c == '_'
}

func isDigit(c byte) bool {
	return c >= '0' && c <= '9'
}

func isValidLabel(s string) bool {
	if s == "" || !isLetter(s[0]) {
		return false
	}
	for i := 1; i < len(s); i++ {
		if !isLetter(s[i]) && !isDigit(s[i]) {
			return false
		}
	}
	return true
}

func allDigits(s string) bool {
	if s == "" {
		return false
	}
	for i := 0; i < len(s); i++ {
		if !isDigit(s[i]) {
			return false
		}
	}
	return true
}

func parseSigned(s string) (int64, bool) {
	t := strings.TrimPrefix(s, "-")
	if !allDigits(t) {
		return 0, false
	}
	v, err := strconv.ParseInt(s, 10, 64)
	return v, err == nil
}

func checkInstr(ln line, labels map[string]int, consts map[string]int64) (instr, string) {
	ins := instr{line: ln.no, op: ln.name}
	name := ln.name
	if oneOp[name] {
		if len(ln.ops) != 1 {
			return ins, "wrong operand count"
		}
	} else if noOp[name] {
		if len(ln.ops) != 0 {
			return ins, "wrong operand count"
		}
	} else {
		return ins, "unknown instruction " + name
	}
	switch name {
	case "push":
		o := ln.ops[0]
		if isValidLabel(o) {
			v, ok := consts[o]
			if !ok {
				return ins, "undefined constant " + o
			}
			ins.val = v
		} else {
			v, ok := parseSigned(o)
			if !ok {
				return ins, "bad operand " + o
			}
			ins.val = v
		}
	case "load", "store":
		o := ln.ops[0]
		if isValidLabel(o) {
			v, ok := consts[o]
			if !ok {
				return ins, "undefined constant " + o
			}
			if v < 0 || v > 255 {
				return ins, "bad operand " + o
			}
			ins.val = v
		} else {
			if !allDigits(o) {
				return ins, "bad operand " + o
			}
			v, err := strconv.ParseInt(o, 10, 64)
			if err != nil || v > 255 {
				return ins, "bad operand " + o
			}
			ins.val = v
		}
	case "jmp", "jz", "jnz", "call":
		o := ln.ops[0]
		if !isValidLabel(o) {
			return ins, "bad operand " + o
		}
		t, ok := labels[o]
		if !ok {
			return ins, "undefined label " + o
		}
		ins.target = t
	}
	return ins, ""
}

func (m *machine) exec(ins instr, pc int) (int, string, bool) {
	s := m.stack
	n := len(s)
	next := pc + 1
	const under = "stack underflow"
	pushv := func(v int64) string {
		if len(m.stack) >= maxStack {
			return "stack overflow"
		}
		m.stack = append(m.stack, v)
		return ""
	}
	switch ins.op {
	case "push":
		if msg := pushv(ins.val); msg != "" {
			return pc, msg, false
		}
	case "pop":
		if n < 1 {
			return pc, under, false
		}
		m.stack = s[:n-1]
	case "dup":
		if n < 1 {
			return pc, under, false
		}
		if msg := pushv(s[n-1]); msg != "" {
			return pc, msg, false
		}
	case "swap":
		if n < 2 {
			return pc, under, false
		}
		s[n-1], s[n-2] = s[n-2], s[n-1]
	case "over":
		if n < 2 {
			return pc, under, false
		}
		if msg := pushv(s[n-2]); msg != "" {
			return pc, msg, false
		}
	case "rot":
		if n < 3 {
			return pc, under, false
		}
		a, b, c := s[n-3], s[n-2], s[n-1]
		s[n-3], s[n-2], s[n-1] = b, c, a
	case "add", "sub", "mul", "div", "mod", "eq", "lt", "gt":
		if n < 2 {
			return pc, under, false
		}
		a, b := s[n-2], s[n-1]
		var r int64
		switch ins.op {
		case "add":
			if (b > 0 && a > math.MaxInt64-b) || (b < 0 && a < math.MinInt64-b) {
				return pc, "integer overflow", false
			}
			r = a + b
		case "sub":
			if (b < 0 && a > math.MaxInt64+b) || (b > 0 && a < math.MinInt64+b) {
				return pc, "integer overflow", false
			}
			r = a - b
		case "mul":
			if a == 0 || b == 0 {
				r = 0
			} else {
				if (a == -1 && b == math.MinInt64) || (b == -1 && a == math.MinInt64) {
					return pc, "integer overflow", false
				}
				r = a * b
				if r/b != a {
					return pc, "integer overflow", false
				}
			}
		case "div":
			if b == 0 {
				return pc, "division by zero", false
			}
			if a == math.MinInt64 && b == -1 {
				return pc, "integer overflow", false
			}
			r = a / b
		case "mod":
			if b == 0 {
				return pc, "division by zero", false
			}
			if b == -1 {
				r = 0
			} else {
				r = a % b
			}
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
		m.stack = append(s[:n-2], r)
	case "neg":
		if n < 1 {
			return pc, under, false
		}
		a := s[n-1]
		if a == math.MinInt64 {
			return pc, "integer overflow", false
		}
		s[n-1] = -a
	case "not":
		if n < 1 {
			return pc, under, false
		}
		if s[n-1] == 0 {
			s[n-1] = 1
		} else {
			s[n-1] = 0
		}
	case "depth":
		if msg := pushv(int64(n)); msg != "" {
			return pc, msg, false
		}
	case "load":
		if msg := pushv(m.mem[ins.val]); msg != "" {
			return pc, msg, false
		}
	case "store":
		if n < 1 {
			return pc, under, false
		}
		m.mem[ins.val] = s[n-1]
		m.stack = s[:n-1]
	case "loadi":
		if n < 1 {
			return pc, under, false
		}
		k := s[n-1]
		if k < 0 || k > 255 {
			return pc, "bad address", false
		}
		s[n-1] = m.mem[k]
	case "storei":
		if n < 2 {
			return pc, under, false
		}
		k := s[n-1]
		if k < 0 || k > 255 {
			return pc, "bad address", false
		}
		m.mem[k] = s[n-2]
		m.stack = s[:n-2]
	case "jmp":
		next = ins.target
	case "jz", "jnz":
		if n < 1 {
			return pc, under, false
		}
		a := s[n-1]
		m.stack = s[:n-1]
		if ins.op == "jz" && a == 0 {
			next = ins.target
		}
		if ins.op == "jnz" && a != 0 {
			next = ins.target
		}
	case "call":
		if len(m.calls) >= maxCalls {
			return pc, "call stack overflow", false
		}
		m.calls = append(m.calls, pc+1)
		next = ins.target
	case "ret":
		if len(m.calls) == 0 {
			return pc, "return without call", false
		}
		top := len(m.calls) - 1
		next = m.calls[top]
		m.calls = m.calls[:top]
	case "print":
		if n < 1 {
			return pc, under, false
		}
		m.out.WriteString(strconv.FormatInt(s[n-1], 10))
		m.out.WriteByte('\n')
		m.stack = s[:n-1]
	case "emit":
		if n < 1 {
			return pc, under, false
		}
		a := s[n-1]
		if !(a == 10 || (a >= 32 && a <= 126)) {
			return pc, "bad character", false
		}
		m.out.WriteByte(byte(a))
		m.stack = s[:n-1]
	case "read":
		if m.inPos >= len(m.in) {
			return pc, "end of input", false
		}
		if msg := pushv(m.in[m.inPos]); msg != "" {
			return pc, msg, false
		}
		m.inPos++
	case "halt":
		return next, "", true
	}
	return next, "", false
}

func main() {
	data, _ := io.ReadAll(os.Stdin)
	rawLines := strings.Split(string(data), "\n")
	sep := -1
	for i, l := range rawLines {
		if strings.TrimRight(l, "\r") == "---" {
			sep = i
			break
		}
	}
	progLines := rawLines
	var rest []string
	if sep >= 0 {
		progLines = rawLines[:sep]
		rest = rawLines[sep+1:]
	}

	var lines []line
	for i, raw := range progLines {
		s := strings.TrimRight(raw, "\r")
		if idx := strings.IndexByte(s, ';'); idx >= 0 {
			s = s[:idx]
		}
		toks := strings.FieldsFunc(s, func(r rune) bool { return r == ' ' || r == '\t' })
		ln := line{no: i + 1}
		if len(toks) > 0 && strings.HasSuffix(toks[0], ":") {
			ln.hasLabel = true
			ln.label = toks[0][:len(toks[0])-1]
			ln.labelOK = isValidLabel(ln.label)
			toks = toks[1:]
		}
		if len(toks) > 0 {
			ln.hasInstr = true
			ln.name = toks[0]
			ln.ops = toks[1:]
		}
		lines = append(lines, ln)
	}

	// Pass 1: label definitions, constant definitions, and their errors.
	labels := map[string]int{}
	seen := map[string]bool{}
	consts := map[string]int64{}
	count := 0
	labelErr := make([]string, len(lines))
	constErr := make([]string, len(lines))
	for i, ln := range lines {
		if ln.hasLabel {
			if !ln.labelOK {
				labelErr[i] = "bad label"
			} else if seen[ln.label] {
				labelErr[i] = "duplicate label " + ln.label
			} else {
				seen[ln.label] = true
				labels[ln.label] = count
			}
		}
		if ln.hasInstr && ln.name == "const" {
			if labelErr[i] == "" {
				if len(ln.ops) != 2 {
					constErr[i] = "wrong operand count"
				} else if !isValidLabel(ln.ops[0]) {
					constErr[i] = "bad operand " + ln.ops[0]
				} else if v, ok := parseSigned(ln.ops[1]); !ok {
					constErr[i] = "bad operand " + ln.ops[1]
				} else if _, dup := consts[ln.ops[0]]; dup {
					constErr[i] = "duplicate constant " + ln.ops[0]
				} else {
					consts[ln.ops[0]] = v
				}
			}
		} else if ln.hasInstr {
			count++
		}
	}

	// Pass 2: instruction errors.
	var errs []string
	var prog []instr
	for i, ln := range lines {
		msg := labelErr[i]
		var ins instr
		if msg == "" && ln.hasInstr {
			if ln.name == "const" {
				msg = constErr[i]
			} else {
				ins, msg = checkInstr(ln, labels, consts)
			}
		}
		if msg != "" {
			errs = append(errs, fmt.Sprintf("error line %d: %s", ln.no, msg))
		} else if ln.hasInstr && ln.name != "const" {
			prog = append(prog, ins)
		}
	}

	if len(errs) > 0 {
		var sb strings.Builder
		for _, e := range errs {
			sb.WriteString(e)
			sb.WriteString("\n")
		}
		sb.WriteString(fmt.Sprintf("failed: %d\n", len(errs)))
		os.Stdout.WriteString(sb.String())
		os.Exit(0)
	}

	m := &machine{}
	for _, f := range strings.Fields(strings.Join(rest, " ")) {
		if v, err := strconv.ParseInt(f, 10, 64); err == nil {
			m.in = append(m.in, v)
		}
	}

	steps := 0
	maxDepth := 0
	pc := 0
	status := "halted"
	for pc < len(prog) {
		if steps >= maxSteps {
			status = fmt.Sprintf("error line %d: step limit", prog[pc].line)
			break
		}
		ins := prog[pc]
		steps++
		next, msg, halt := m.exec(ins, pc)
		if msg != "" {
			status = fmt.Sprintf("error line %d: %s", ins.line, msg)
			break
		}
		if halt {
			break
		}
		pc = next
		if len(m.stack) > maxDepth {
			maxDepth = len(m.stack)
		}
	}

	var final bytes.Buffer
	final.Write(m.out.Bytes())
	if m.out.Len() > 0 && m.out.Bytes()[m.out.Len()-1] != '\n' {
		final.WriteByte('\n')
	}
	final.WriteString(status + "\n")
	final.WriteString(fmt.Sprintf("steps %d max %d\n", steps, maxDepth))

	var sb strings.Builder
	sb.WriteString("stack:")
	if len(m.stack) == 0 {
		sb.WriteString(" empty")
	} else {
		for _, v := range m.stack {
			sb.WriteString(" " + strconv.FormatInt(v, 10))
		}
	}
	final.WriteString(sb.String() + "\n")

	var mb strings.Builder
	mb.WriteString("memory:")
	any := false
	for k := 0; k < 256; k++ {
		if m.mem[k] != 0 {
			any = true
			mb.WriteString(fmt.Sprintf(" %d=%d", k, m.mem[k]))
		}
	}
	if !any {
		mb.WriteString(" empty")
	}
	final.WriteString(mb.String() + "\n")

	os.Stdout.Write(final.Bytes())
	os.Exit(0)
}
```