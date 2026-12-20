```go
package main

import (
	"bytes"
	"fmt"
	"io"
	"os"
	"strconv"
	"strings"
)

const maxStack = 1000
const maxCalls = 100
const minI64 = -1 << 63

type instr struct {
	line    int
	name    string
	arg     int64
	k       int
	ref     string
	hasRef  bool
	cref    string
	hasCRef bool
	target  int
}

var (
	stack []int64
	calls []int
	mem   [256]int64
	out   bytes.Buffer
	data  []int64
	dpos  int
)

func b2i(b bool) int64 {
	if b {
		return 1
	}
	return 0
}

func exec(ins *instr, pc int) (string, bool, int) {
	next := pc + 1
	s := stack
	n := len(s)
	switch ins.name {
	case "push":
		if n+1 > maxStack {
			return "stack overflow", false, next
		}
		stack = append(s, ins.arg)
	case "pop":
		if n < 1 {
			return "stack underflow", false, next
		}
		stack = s[:n-1]
	case "dup":
		if n < 1 {
			return "stack underflow", false, next
		}
		if n+1 > maxStack {
			return "stack overflow", false, next
		}
		stack = append(s, s[n-1])
	case "swap":
		if n < 2 {
			return "stack underflow", false, next
		}
		s[n-1], s[n-2] = s[n-2], s[n-1]
	case "over":
		if n < 2 {
			return "stack underflow", false, next
		}
		if n+1 > maxStack {
			return "stack overflow", false, next
		}
		stack = append(s, s[n-2])
	case "rot":
		if n < 3 {
			return "stack underflow", false, next
		}
		a, b, c := s[n-3], s[n-2], s[n-1]
		s[n-3], s[n-2], s[n-1] = b, c, a
	case "add", "sub", "mul", "div", "mod", "eq", "lt", "gt":
		if n < 2 {
			return "stack underflow", false, next
		}
		a, b := s[n-2], s[n-1]
		var r int64
		em := ""
		switch ins.name {
		case "add":
			r = a + b
			if (b > 0 && r < a) || (b < 0 && r > a) {
				em = "integer overflow"
			}
		case "sub":
			r = a - b
			if (b < 0 && r < a) || (b > 0 && r > a) {
				em = "integer overflow"
			}
		case "mul":
			if a == 0 || b == 0 {
				r = 0
			} else {
				if (a == -1 && b == minI64) || (b == -1 && a == minI64) {
					em = "integer overflow"
				} else {
					r = a * b
					if r/b != a {
						em = "integer overflow"
					}
				}
			}
		case "div":
			if b == 0 {
				em = "division by zero"
			} else if a == minI64 && b == -1 {
				em = "integer overflow"
			} else {
				r = a / b
			}
		case "mod":
			if b == 0 {
				em = "division by zero"
			} else {
				r = a % b
			}
		case "eq":
			r = b2i(a == b)
		case "lt":
			r = b2i(a < b)
		case "gt":
			r = b2i(a > b)
		}
		if em != "" {
			return em, false, next
		}
		stack = append(s[:n-2], r)
	case "neg":
		if n < 1 {
			return "stack underflow", false, next
		}
		if s[n-1] == minI64 {
			return "integer overflow", false, next
		}
		s[n-1] = -s[n-1]
	case "not":
		if n < 1 {
			return "stack underflow", false, next
		}
		s[n-1] = b2i(s[n-1] == 0)
	case "depth":
		if n+1 > maxStack {
			return "stack overflow", false, next
		}
		stack = append(s, int64(n))
	case "load":
		if n+1 > maxStack {
			return "stack overflow", false, next
		}
		stack = append(s, mem[ins.k])
	case "store":
		if n < 1 {
			return "stack underflow", false, next
		}
		mem[ins.k] = s[n-1]
		stack = s[:n-1]
	case "loadi":
		if n < 1 {
			return "stack underflow", false, next
		}
		k := s[n-1]
		if k < 0 || k > 255 {
			return "bad address", false, next
		}
		s[n-1] = mem[k]
	case "storei":
		if n < 2 {
			return "stack underflow", false, next
		}
		k := s[n-1]
		if k < 0 || k > 255 {
			return "bad address", false, next
		}
		mem[k] = s[n-2]
		stack = s[:n-2]
	case "jmp":
		next = ins.target
	case "jz":
		if n < 1 {
			return "stack underflow", false, next
		}
		if s[n-1] == 0 {
			next = ins.target
		}
		stack = s[:n-1]
	case "jnz":
		if n < 1 {
			return "stack underflow", false, next
		}
		if s[n-1] != 0 {
			next = ins.target
		}
		stack = s[:n-1]
	case "call":
		if len(calls) >= maxCalls {
			return "call stack overflow", false, next
		}
		calls = append(calls, pc+1)
		next = ins.target
	case "ret":
		if len(calls) == 0 {
			return "return without call", false, next
		}
		last := len(calls) - 1
		next = calls[last]
		calls = calls[:last]
	case "print":
		if n < 1 {
			return "stack underflow", false, next
		}
		out.WriteString(strconv.FormatInt(s[n-1], 10))
		out.WriteByte('\n')
		stack = s[:n-1]
	case "emit":
		if n < 1 {
			return "stack underflow", false, next
		}
		c := s[n-1]
		if !(c == 10 || (c >= 32 && c <= 126)) {
			return "bad character", false, next
		}
		out.WriteByte(byte(c))
		stack = s[:n-1]
	case "read":
		if dpos >= len(data) {
			return "end of input", false, next
		}
		if n+1 > maxStack {
			return "stack overflow", false, next
		}
		stack = append(s, data[dpos])
		dpos++
	case "halt":
		return "", true, next
	}
	return "", false, next
}

func tokenize(s string) []string {
	return strings.FieldsFunc(s, func(r rune) bool { return r == ' ' || r == '\t' })
}

func validLabel(s string) bool {
	if len(s) == 0 {
		return false
	}
	for i := 0; i < len(s); i++ {
		c := s[i]
		letter := (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z')
		digit := c >= '0' && c <= '9'
		if i == 0 {
			if !(letter || c == '_') {
				return false
			}
		} else if !(letter || digit || c == '_') {
			return false
		}
	}
	return true
}

func parseSigned(s string) (int64, bool) {
	t := s
	if strings.HasPrefix(t, "-") {
		t = t[1:]
	}
	if len(t) == 0 {
		return 0, false
	}
	for i := 0; i < len(t); i++ {
		if t[i] < '0' || t[i] > '9' {
			return 0, false
		}
	}
	v, err := strconv.ParseInt(s, 10, 64)
	return v, err == nil
}

func parseCell(s string) (int64, bool) {
	if len(s) == 0 {
		return 0, false
	}
	for i := 0; i < len(s); i++ {
		if s[i] < '0' || s[i] > '9' {
			return 0, false
		}
	}
	v, err := strconv.ParseInt(s, 10, 64)
	if err != nil || v > 255 {
		return 0, false
	}
	return v, true
}

func main() {
	all, _ := io.ReadAll(os.Stdin)
	text := string(all)
	lines := strings.Split(text, "\n")
	sep := -1
	for i, l := range lines {
		if strings.TrimRight(l, "\r") == "---" {
			sep = i
			break
		}
	}
	var progLines []string
	var rest string
	if sep >= 0 {
		progLines = lines[:sep]
		rest = strings.Join(lines[sep+1:], "\n")
	} else {
		progLines = lines
	}
	for _, f := range strings.Fields(rest) {
		v, err := strconv.ParseInt(f, 10, 64)
		if err == nil {
			data = append(data, v)
		}
	}

	n := len(progLines)
	errs := make([]string, n+1)
	setErr := func(ln int, msg string) {
		if errs[ln] == "" {
			errs[ln] = msg
		}
	}
	labels := map[string]int{}
	defined := map[string]bool{}
	consts := map[string]int64{}
	var pending []string
	var instrs []instr

	for i, raw := range progLines {
		ln := i + 1
		s := strings.TrimRight(raw, "\r")
		if j := strings.IndexByte(s, ';'); j >= 0 {
			s = s[:j]
		}
		toks := tokenize(s)
		if len(toks) == 0 {
			continue
		}
		if strings.HasSuffix(toks[0], ":") {
			name := toks[0][:len(toks[0])-1]
			toks = toks[1:]
			if !validLabel(name) {
				setErr(ln, "bad label")
			} else if defined[name] {
				setErr(ln, "duplicate label "+name)
			} else {
				defined[name] = true
				pending = append(pending, name)
			}
		}
		if len(toks) == 0 {
			continue
		}
		if toks[0] == "const" {
			if errs[ln] == "" {
				args := toks[1:]
				cerr := ""
				switch {
				case len(args) != 2:
					cerr = "wrong operand count"
				case !validLabel(args[0]):
					cerr = "bad operand " + args[0]
				default:
					v, ok := parseSigned(args[1])
					if !ok {
						cerr = "bad operand " + args[1]
					} else if _, dup := consts[args[0]]; dup {
						cerr = "duplicate constant " + args[0]
					} else {
						consts[args[0]] = v
					}
				}
				setErr(ln, cerr)
			}
			continue
		}
		for _, p := range pending {
			labels[p] = len(instrs)
		}
		pending = nil
		name := toks[0]
		args := toks[1:]
		ins := instr{line: ln, name: name}
		expect := 0
		known := true
		switch name {
		case "push", "load", "store", "jmp", "jz", "jnz", "call":
			expect = 1
		case "pop", "dup", "swap", "over", "rot", "add", "sub", "mul", "div", "mod",
			"neg", "eq", "lt", "gt", "not", "depth", "loadi", "storei", "ret",
			"print", "emit", "read", "halt":
			expect = 0
		default:
			known = false
		}
		if !known {
			setErr(ln, "unknown instruction "+name)
		} else if len(args) != expect {
			setErr(ln, "wrong operand count")
		} else if expect == 1 {
			a := args[0]
			switch name {
			case "push":
				if validLabel(a) {
					ins.cref = a
					ins.hasCRef = true
				} else if v, ok := parseSigned(a); ok {
					ins.arg = v
				} else {
					setErr(ln, "bad operand "+a)
				}
			case "load", "store":
				if validLabel(a) {
					ins.cref = a
					ins.hasCRef = true
				} else if k, ok := parseCell(a); ok {
					ins.k = int(k)
				} else {
					setErr(ln, "bad operand "+a)
				}
			default:
				if validLabel(a) {
					ins.ref = a
					ins.hasRef = true
				} else {
					setErr(ln, "bad operand "+a)
				}
			}
		}
		instrs = append(instrs, ins)
	}
	for _, p := range pending {
		labels[p] = len(instrs)
	}

	for i := range instrs {
		ins := &instrs[i]
		if ins.hasRef {
			idx, ok := labels[ins.ref]
			if ok {
				ins.target = idx
			} else if errs[ins.line] == "" {
				errs[ins.line] = "undefined label " + ins.ref
			}
		}
		if ins.hasCRef {
			v, ok := consts[ins.cref]
			if !ok {
				if errs[ins.line] == "" {
					errs[ins.line] = "undefined constant " + ins.cref
				}
			} else if ins.name == "load" || ins.name == "store" {
				if v < 0 || v > 255 {
					if errs[ins.line] == "" {
						errs[ins.line] = "bad operand " + ins.cref
					}
				} else {
					ins.k = int(v)
				}
			} else {
				ins.arg = v
			}
		}
	}

	failed := 0
	for ln := 1; ln <= n; ln++ {
		if errs[ln] != "" {
			failed++
			fmt.Printf("error line %d: %s\n", ln, errs[ln])
		}
	}
	if failed > 0 {
		fmt.Printf("failed: %d\n", failed)
		os.Exit(0)
	}

	status := "halted"
	steps := 0
	maxD := 0
	pc := 0
	N := len(instrs)
	for pc < N {
		if steps >= 100000 {
			status = fmt.Sprintf("error line %d: step limit", instrs[pc].line)
			break
		}
		steps++
		msg, halt, next := exec(&instrs[pc], pc)
		if msg != "" {
			status = fmt.Sprintf("error line %d: %s", instrs[pc].line, msg)
			break
		}
		if halt {
			break
		}
		pc = next
		if len(stack) > maxD {
			maxD = len(stack)
		}
	}

	var sb strings.Builder
	res := out.String()
	sb.WriteString(res)
	if len(res) > 0 && res[len(res)-1] != '\n' {
		sb.WriteByte('\n')
	}
	sb.WriteString(status)
	sb.WriteByte('\n')
	sb.WriteString(fmt.Sprintf("steps %d max %d\n", steps, maxD))
	if len(stack) == 0 {
		sb.WriteString("stack: empty\n")
	} else {
		sb.WriteString("stack:")
		for _, v := range stack {
			sb.WriteString(" ")
			sb.WriteString(strconv.FormatInt(v, 10))
		}
		sb.WriteString("\n")
	}
	any := false
	var mb strings.Builder
	for k := 0; k < 256; k++ {
		if mem[k] != 0 {
			any = true
			mb.WriteString(" ")
			mb.WriteString(strconv.Itoa(k))
			mb.WriteString("=")
			mb.WriteString(strconv.FormatInt(mem[k], 10))
		}
	}
	if !any {
		sb.WriteString("memory: empty\n")
	} else {
		sb.WriteString("memory:")
		sb.WriteString(mb.String())
		sb.WriteString("\n")
	}
	fmt.Print(sb.String())
	os.Exit(0)
}
```