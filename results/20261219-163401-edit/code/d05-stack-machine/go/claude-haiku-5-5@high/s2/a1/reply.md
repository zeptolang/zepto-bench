```go
package main

import (
	"fmt"
	"io"
	"math"
	"os"
	"strconv"
	"strings"
)

type instr struct {
	line  int
	name  string
	arg   int64
	label string
}

var nargsOf = map[string]int{
	"push": 1, "pop": 0, "dup": 0, "swap": 0, "over": 0, "rot": 0,
	"add": 0, "sub": 0, "mul": 0, "div": 0, "mod": 0, "neg": 0,
	"eq": 0, "lt": 0, "gt": 0, "not": 0, "depth": 0,
	"load": 1, "store": 1, "loadi": 0, "storei": 0,
	"jmp": 1, "jz": 1, "jnz": 1, "call": 1, "ret": 0,
	"print": 0, "emit": 0, "read": 0, "halt": 0,
}

type pline struct {
	no       int
	hasLabel bool
	label    string
	toks     []string
}

func validLabel(s string) bool {
	if len(s) == 0 {
		return false
	}
	for i := 0; i < len(s); i++ {
		c := s[i]
		isAlpha := (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || c == '_'
		isDig := c >= '0' && c <= '9'
		if i == 0 {
			if !isAlpha {
				return false
			}
		} else if !isAlpha && !isDig {
			return false
		}
	}
	return true
}

func isDigits(s string) bool {
	if len(s) == 0 {
		return false
	}
	for i := 0; i < len(s); i++ {
		if s[i] < '0' || s[i] > '9' {
			return false
		}
	}
	return true
}

// parseIntLit accepts an optional leading '-' followed by digits, in int64 range.
func parseIntLit(x string) (int64, bool) {
	t := x
	if strings.HasPrefix(t, "-") {
		t = t[1:]
	}
	if !isDigits(t) {
		return 0, false
	}
	v, err := strconv.ParseInt(x, 10, 64)
	if err != nil {
		return 0, false
	}
	return v, true
}

func isConstLine(p pline) bool {
	return len(p.toks) > 0 && p.toks[0] == "const"
}

func checkInstr(toks []string, defined map[string]bool, consts map[string]int64) string {
	name := toks[0]
	n, ok := nargsOf[name]
	if !ok {
		return "unknown instruction " + name
	}
	ops := toks[1:]
	if len(ops) != n {
		return "wrong operand count"
	}
	if n == 0 {
		return ""
	}
	x := ops[0]
	bad := "bad operand " + x
	switch name {
	case "push":
		if validLabel(x) {
			if _, ok := consts[x]; !ok {
				return "undefined constant " + x
			}
			return ""
		}
		if _, ok := parseIntLit(x); !ok {
			return bad
		}
	case "load", "store":
		if validLabel(x) {
			v, ok := consts[x]
			if !ok {
				return "undefined constant " + x
			}
			if v < 0 || v > 255 {
				return bad
			}
			return ""
		}
		if !isDigits(x) {
			return bad
		}
		v, err := strconv.ParseInt(x, 10, 64)
		if err != nil || v > 255 {
			return bad
		}
	default:
		if !validLabel(x) {
			return bad
		}
		if !defined[x] {
			return "undefined label " + x
		}
	}
	return ""
}

func main() {
	raw, _ := io.ReadAll(os.Stdin)
	lines := strings.Split(string(raw), "\n")
	progEnd := len(lines)
	inStart := len(lines)
	for i, l := range lines {
		if strings.TrimRight(l, "\r") == "---" {
			progEnd = i
			inStart = i + 1
			break
		}
	}
	var input []int64
	for i := inStart; i < len(lines); i++ {
		for _, tok := range strings.Fields(lines[i]) {
			if v, err := strconv.ParseInt(tok, 10, 64); err == nil {
				input = append(input, v)
			}
		}
	}
	var plines []pline
	for i := 0; i < progEnd; i++ {
		l := strings.TrimRight(lines[i], "\r")
		if k := strings.IndexByte(l, ';'); k >= 0 {
			l = l[:k]
		}
		toks := strings.FieldsFunc(l, func(r rune) bool { return r == ' ' || r == '\t' })
		p := pline{no: i + 1}
		if len(toks) > 0 && strings.HasSuffix(toks[0], ":") {
			p.hasLabel = true
			p.label = toks[0][:len(toks[0])-1]
			toks = toks[1:]
		}
		p.toks = toks
		plines = append(plines, p)
	}

	// Pass A: label definitions and label-related errors.
	lblErr := make([]string, len(plines))
	defined := map[string]bool{}
	for i, p := range plines {
		if p.hasLabel {
			if !validLabel(p.label) {
				lblErr[i] = "bad label"
			} else if defined[p.label] {
				lblErr[i] = "duplicate label " + p.label
			} else {
				defined[p.label] = true
			}
		}
	}

	// Pass A2: constant definitions.
	consts := map[string]int64{}
	constErr := make([]string, len(plines))
	for i, p := range plines {
		if !isConstLine(p) || lblErr[i] != "" {
			continue
		}
		args := p.toks[1:]
		if len(args) != 2 {
			constErr[i] = "wrong operand count"
			continue
		}
		if !validLabel(args[0]) {
			constErr[i] = "bad operand " + args[0]
			continue
		}
		v, ok := parseIntLit(args[1])
		if !ok {
			constErr[i] = "bad operand " + args[1]
			continue
		}
		if _, dup := consts[args[0]]; dup {
			constErr[i] = "duplicate constant " + args[0]
			continue
		}
		consts[args[0]] = v
	}

	// Pass B: full error check.
	var errSb strings.Builder
	nbad := 0
	for i, p := range plines {
		msg := ""
		if lblErr[i] != "" {
			msg = lblErr[i]
		} else if isConstLine(p) {
			msg = constErr[i]
		} else if len(p.toks) > 0 {
			msg = checkInstr(p.toks, defined, consts)
		}
		if msg != "" {
			errSb.WriteString(fmt.Sprintf("error line %d: %s\n", p.no, msg))
			nbad++
		}
	}
	if nbad > 0 {
		errSb.WriteString(fmt.Sprintf("failed: %d\n", nbad))
		os.Stdout.WriteString(errSb.String())
		return
	}

	// Build program.
	labelIdx := map[string]int{}
	var prog []instr
	var pending []string
	for _, p := range plines {
		if p.hasLabel {
			pending = append(pending, p.label)
		}
		if len(p.toks) == 0 || isConstLine(p) {
			continue
		}
		idx := len(prog)
		for _, l := range pending {
			labelIdx[l] = idx
		}
		pending = nil
		in := instr{line: p.no, name: p.toks[0]}
		switch in.name {
		case "push", "load", "store":
			if validLabel(p.toks[1]) {
				in.arg = consts[p.toks[1]]
			} else {
				in.arg, _ = strconv.ParseInt(p.toks[1], 10, 64)
			}
		case "jmp", "jz", "jnz", "call":
			in.label = p.toks[1]
		}
		prog = append(prog, in)
	}
	for _, l := range pending {
		labelIdx[l] = len(prog)
	}

	// Run.
	var stack []int64
	var calls []int
	var mem [256]int64
	var out []byte
	steps, maxD, inPos := 0, 0, 0
	status := "halted"
	pc := 0
	for {
		if pc >= len(prog) {
			break
		}
		in := prog[pc]
		if steps >= 100000 {
			status = fmt.Sprintf("error line %d: step limit", in.line)
			break
		}
		steps++
		sp := len(stack)
		next := pc + 1
		msg := ""
		stop := false
		switch in.name {
		case "push":
			if sp+1 > 1000 {
				msg = "stack overflow"
				break
			}
			stack = append(stack, in.arg)
		case "pop":
			if sp < 1 {
				msg = "stack underflow"
				break
			}
			stack = stack[:sp-1]
		case "dup":
			if sp < 1 {
				msg = "stack underflow"
				break
			}
			if sp+1 > 1000 {
				msg = "stack overflow"
				break
			}
			stack = append(stack, stack[sp-1])
		case "swap":
			if sp < 2 {
				msg = "stack underflow"
				break
			}
			stack[sp-1], stack[sp-2] = stack[sp-2], stack[sp-1]
		case "over":
			if sp < 2 {
				msg = "stack underflow"
				break
			}
			if sp+1 > 1000 {
				msg = "stack overflow"
				break
			}
			stack = append(stack, stack[sp-2])
		case "rot":
			if sp < 3 {
				msg = "stack underflow"
				break
			}
			a, b, c := stack[sp-3], stack[sp-2], stack[sp-1]
			stack[sp-3], stack[sp-2], stack[sp-1] = b, c, a
		case "add", "sub", "mul", "div", "mod":
			if sp < 2 {
				msg = "stack underflow"
				break
			}
			a, b := stack[sp-2], stack[sp-1]
			var r int64
			switch in.name {
			case "add":
				r = a + b
				if (a >= 0 && b >= 0 && r < 0) || (a < 0 && b < 0 && r >= 0) {
					msg = "integer overflow"
				}
			case "sub":
				r = a - b
				if (a >= 0 && b < 0 && r < 0) || (a < 0 && b > 0 && r >= 0) {
					msg = "integer overflow"
				}
			case "mul":
				r = a * b
				if a != 0 && (r/a != b || (a == -1 && b == math.MinInt64)) {
					msg = "integer overflow"
				}
			case "div":
				if b == 0 {
					msg = "division by zero"
					break
				}
				if a == math.MinInt64 && b == -1 {
					msg = "integer overflow"
					break
				}
				r = a / b
			case "mod":
				if b == 0 {
					msg = "division by zero"
					break
				}
				if b == -1 {
					r = 0
				} else {
					r = a % b
				}
			}
			if msg == "" {
				stack = stack[:sp-1]
				stack[sp-2] = r
			}
		case "neg":
			if sp < 1 {
				msg = "stack underflow"
				break
			}
			if stack[sp-1] == math.MinInt64 {
				msg = "integer overflow"
				break
			}
			stack[sp-1] = -stack[sp-1]
		case "eq", "lt", "gt":
			if sp < 2 {
				msg = "stack underflow"
				break
			}
			a, b := stack[sp-2], stack[sp-1]
			var r int64
			switch in.name {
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
			stack = stack[:sp-1]
			stack[sp-2] = r
		case "not":
			if sp < 1 {
				msg = "stack underflow"
				break
			}
			var r int64
			if stack[sp-1] == 0 {
				r = 1
			}
			stack[sp-1] = r
		case "depth":
			if sp+1 > 1000 {
				msg = "stack overflow"
				break
			}
			stack = append(stack, int64(sp))
		case "load":
			if sp+1 > 1000 {
				msg = "stack overflow"
				break
			}
			stack = append(stack, mem[in.arg])
		case "store":
			if sp < 1 {
				msg = "stack underflow"
				break
			}
			mem[in.arg] = stack[sp-1]
			stack = stack[:sp-1]
		case "loadi":
			if sp < 1 {
				msg = "stack underflow"
				break
			}
			k := stack[sp-1]
			if k < 0 || k > 255 {
				msg = "bad address"
				break
			}
			stack[sp-1] = mem[k]
		case "storei":
			if sp < 2 {
				msg = "stack underflow"
				break
			}
			k := stack[sp-1]
			if k < 0 || k > 255 {
				msg = "bad address"
				break
			}
			mem[k] = stack[sp-2]
			stack = stack[:sp-2]
		case "jmp":
			next = labelIdx[in.label]
		case "jz":
			if sp < 1 {
				msg = "stack underflow"
				break
			}
			v := stack[sp-1]
			stack = stack[:sp-1]
			if v == 0 {
				next = labelIdx[in.label]
			}
		case "jnz":
			if sp < 1 {
				msg = "stack underflow"
				break
			}
			v := stack[sp-1]
			stack = stack[:sp-1]
			if v != 0 {
				next = labelIdx[in.label]
			}
		case "call":
			if len(calls) >= 100 {
				msg = "call stack overflow"
				break
			}
			calls = append(calls, pc+1)
			next = labelIdx[in.label]
		case "ret":
			if len(calls) == 0 {
				msg = "return without call"
				break
			}
			next = calls[len(calls)-1]
			calls = calls[:len(calls)-1]
		case "print":
			if sp < 1 {
				msg = "stack underflow"
				break
			}
			v := stack[sp-1]
			out = append(out, strconv.FormatInt(v, 10)...)
			out = append(out, '\n')
			stack = stack[:sp-1]
		case "emit":
			if sp < 1 {
				msg = "stack underflow"
				break
			}
			v := stack[sp-1]
			if !(v == 10 || (v >= 32 && v <= 126)) {
				msg = "bad character"
				break
			}
			out = append(out, byte(v))
			stack = stack[:sp-1]
		case "read":
			if inPos >= len(input) {
				msg = "end of input"
				break
			}
			if sp+1 > 1000 {
				msg = "stack overflow"
				break
			}
			stack = append(stack, input[inPos])
			inPos++
		case "halt":
			stop = true
		}
		if msg != "" {
			status = fmt.Sprintf("error line %d: %s", in.line, msg)
			break
		}
		if stop {
			break
		}
		pc = next
		if len(stack) > maxD {
			maxD = len(stack)
		}
	}

	if len(out) > 0 && out[len(out)-1] != '\n' {
		out = append(out, '\n')
	}
	var sb strings.Builder
	sb.Write(out)
	sb.WriteString(status + "\n")
	sb.WriteString(fmt.Sprintf("steps %d max %d\n", steps, maxD))
	if len(stack) == 0 {
		sb.WriteString("stack: empty\n")
	} else {
		parts := make([]string, len(stack))
		for i, v := range stack {
			parts[i] = strconv.FormatInt(v, 10)
		}
		sb.WriteString("stack: " + strings.Join(parts, " ") + "\n")
	}
	var mparts []string
	for k := 0; k < 256; k++ {
		if mem[k] != 0 {
			mparts = append(mparts, fmt.Sprintf("%d=%d", k, mem[k]))
		}
	}
	if len(mparts) == 0 {
		sb.WriteString("memory: empty\n")
	} else {
		sb.WriteString("memory: " + strings.Join(mparts, " ") + "\n")
	}
	os.Stdout.WriteString(sb.String())
}
```