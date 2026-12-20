The crash is in `checkInstr`. It builds the `bad operand` message from `args[0]` before the switch, so it panics on zero-operand instructions such as `read`, `dup` and `add`. The fix builds that message only inside the cases that take an operand. The rest of the file is unchanged.

```go
package main

import (
	"bytes"
	"fmt"
	"io"
	"math"
	"math/big"
	"os"
	"sort"
	"strconv"
	"strings"
)

var arity = map[string]int{
	"push": 1, "pop": 0, "dup": 0, "swap": 0, "over": 0, "rot": 0,
	"add": 0, "sub": 0, "mul": 0, "div": 0, "mod": 0, "neg": 0,
	"eq": 0, "lt": 0, "gt": 0, "not": 0, "depth": 0,
	"load": 1, "store": 1, "loadi": 0, "storei": 0,
	"jmp": 1, "jz": 1, "jnz": 1, "call": 1, "ret": 0,
	"print": 0, "emit": 0, "read": 0, "halt": 0,
}

type instr struct {
	line   int
	op     string
	imm    int64
	label  string
	target int
}

type rec struct {
	no   int
	op   string
	args []string
	err  string
	has  bool
}

func validLabel(s string) bool {
	if s == "" {
		return false
	}
	for i := 0; i < len(s); i++ {
		c := s[i]
		isL := (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || c == '_'
		isD := c >= '0' && c <= '9'
		if i == 0 {
			if !isL {
				return false
			}
		} else if !isL && !isD {
			return false
		}
	}
	return true
}

func isDigits(s string) bool {
	if s == "" {
		return false
	}
	for i := 0; i < len(s); i++ {
		if s[i] < '0' || s[i] > '9' {
			return false
		}
	}
	return true
}

func validInt(s string) bool {
	t := strings.TrimPrefix(s, "-")
	if !isDigits(t) {
		return false
	}
	_, err := strconv.ParseInt(s, 10, 64)
	return err == nil
}

func checkInstr(op string, args []string) string {
	ar, ok := arity[op]
	if !ok {
		return "unknown instruction " + op
	}
	if len(args) != ar {
		return "wrong operand count"
	}
	switch op {
	case "push":
		if !validInt(args[0]) {
			return "bad operand " + args[0]
		}
	case "load", "store":
		if !isDigits(args[0]) {
			return "bad operand " + args[0]
		}
		v, err := strconv.ParseInt(args[0], 10, 64)
		if err != nil || v > 255 {
			return "bad operand " + args[0]
		}
	case "jmp", "jz", "jnz", "call":
		if !validLabel(args[0]) {
			return "bad operand " + args[0]
		}
	}
	return ""
}

func tokenize(raw string) []string {
	s := strings.TrimSuffix(raw, "\r")
	if k := strings.IndexByte(s, ';'); k >= 0 {
		s = s[:k]
	}
	return strings.FieldsFunc(s, func(r rune) bool { return r == ' ' || r == '\t' })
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

func b2i(b bool) int64 {
	if b {
		return 1
	}
	return 0
}

func main() {
	raw, _ := io.ReadAll(os.Stdin)
	lines := strings.Split(string(raw), "\n")
	sep := -1
	for i, l := range lines {
		if strings.TrimSuffix(l, "\r") == "---" {
			sep = i
			break
		}
	}
	var progLines []string
	var dataText string
	if sep < 0 {
		progLines = lines
	} else {
		progLines = lines[:sep]
		dataText = strings.Join(lines[sep+1:], "\n")
	}
	var data []int64
	for _, f := range strings.Fields(dataText) {
		v, err := strconv.ParseInt(f, 10, 64)
		if err == nil {
			data = append(data, v)
		}
	}

	labels := map[string]int{}
	var recs []rec
	for i, raw := range progLines {
		no := i + 1
		toks := tokenize(raw)
		if len(toks) == 0 {
			continue
		}
		r := rec{no: no}
		idx := 0
		if strings.HasSuffix(toks[0], ":") {
			name := toks[0][:len(toks[0])-1]
			idx = 1
			if !validLabel(name) {
				r.err = "bad label"
			} else if _, ok := labels[name]; ok {
				r.err = "duplicate label " + name
			} else {
				labels[name] = no
			}
		}
		if r.err == "" && idx < len(toks) {
			r.op = toks[idx]
			r.args = toks[idx+1:]
			r.has = true
			r.err = checkInstr(r.op, r.args)
		}
		if r.err != "" || r.has {
			recs = append(recs, r)
		}
	}
	// undefined labels
	for i := range recs {
		r := &recs[i]
		if r.err != "" || !r.has {
			continue
		}
		switch r.op {
		case "jmp", "jz", "jnz", "call":
			if _, ok := labels[r.args[0]]; !ok {
				r.err = "undefined label " + r.args[0]
			}
		}
	}
	// errors
	var errBuf bytes.Buffer
	failed := 0
	for _, r := range recs {
		if r.err != "" {
			failed++
			fmt.Fprintf(&errBuf, "error line %d: %s\n", r.no, r.err)
		}
	}
	if failed > 0 {
		errBuf.WriteString(fmt.Sprintf("failed: %d\n", failed))
		os.Stdout.Write(errBuf.Bytes())
		os.Exit(0)
	}

	// build instructions
	var instrs []instr
	for _, r := range recs {
		if !r.has {
			continue
		}
		ins := instr{line: r.no, op: r.op}
		switch r.op {
		case "push":
			ins.imm, _ = strconv.ParseInt(r.args[0], 10, 64)
		case "load", "store":
			v, _ := strconv.ParseInt(r.args[0], 10, 64)
			ins.imm = v
		case "jmp", "jz", "jnz", "call":
			ins.label = r.args[0]
		}
		instrs = append(instrs, ins)
	}
	for i := range instrs {
		switch instrs[i].op {
		case "jmp", "jz", "jnz", "call":
			defLine := labels[instrs[i].label]
			instrs[i].target = sort.Search(len(instrs), func(j int) bool { return instrs[j].line >= defLine })
		}
	}

	// run
	const maxStack = 1000
	var stack []int64
	var calls []int
	var mem [256]int64
	var out bytes.Buffer
	readIdx := 0
	steps := 0
	maxLen := 0
	pc := 0
	errLine := 0
	errMsg := ""
	for {
		if pc >= len(instrs) {
			break
		}
		if steps >= 100000 {
			errLine = instrs[pc].line
			errMsg = "step limit"
			break
		}
		ins := instrs[pc]
		steps++
		next := pc + 1
		msg := ""
		stop := false
		n := len(stack)
		const under = "stack underflow"
		const over = "stack overflow"
		switch ins.op {
		case "push":
			if n+1 > maxStack {
				msg = over
			} else {
				stack = append(stack, ins.imm)
			}
		case "pop":
			if n < 1 {
				msg = under
			} else {
				stack = stack[:n-1]
			}
		case "dup":
			if n < 1 {
				msg = under
			} else if n+1 > maxStack {
				msg = over
			} else {
				stack = append(stack, stack[n-1])
			}
		case "swap":
			if n < 2 {
				msg = under
			} else {
				stack[n-2], stack[n-1] = stack[n-1], stack[n-2]
			}
		case "over":
			if n < 2 {
				msg = under
			} else if n+1 > maxStack {
				msg = over
			} else {
				stack = append(stack, stack[n-2])
			}
		case "rot":
			if n < 3 {
				msg = under
			} else {
				a, b, c := stack[n-3], stack[n-2], stack[n-1]
				stack[n-3], stack[n-2], stack[n-1] = b, c, a
			}
		case "add", "sub", "mul":
			if n < 2 {
				msg = under
			} else {
				r, ok := arith(ins.op, stack[n-2], stack[n-1])
				if !ok {
					msg = "integer overflow"
				} else {
					stack = stack[:n-1]
					stack[n-2] = r
				}
			}
		case "div", "mod":
			if n < 2 {
				msg = under
			} else {
				a, b := stack[n-2], stack[n-1]
				if b == 0 {
					msg = "division by zero"
				} else {
					var r int64
					if a == math.MinInt64 && b == -1 {
						if ins.op == "div" {
							msg = "integer overflow"
						} else {
							r = 0
						}
					} else if ins.op == "div" {
						r = a / b
					} else {
						r = a % b
					}
					if msg == "" {
						stack = stack[:n-1]
						stack[n-2] = r
					}
				}
			}
		case "neg":
			if n < 1 {
				msg = under
			} else if stack[n-1] == math.MinInt64 {
				msg = "integer overflow"
			} else {
				stack[n-1] = -stack[n-1]
			}
		case "eq", "lt", "gt":
			if n < 2 {
				msg = under
			} else {
				a, b := stack[n-2], stack[n-1]
				var r int64
				switch ins.op {
				case "eq":
					r = b2i(a == b)
				case "lt":
					r = b2i(a < b)
				case "gt":
					r = b2i(a > b)
				}
				stack = stack[:n-1]
				stack[n-2] = r
			}
		case "not":
			if n < 1 {
				msg = under
			} else {
				stack[n-1] = b2i(stack[n-1] == 0)
			}
		case "depth":
			if n+1 > maxStack {
				msg = over
			} else {
				stack = append(stack, int64(n))
			}
		case "load":
			if n+1 > maxStack {
				msg = over
			} else {
				stack = append(stack, mem[ins.imm])
			}
		case "store":
			if n < 1 {
				msg = under
			} else {
				mem[ins.imm] = stack[n-1]
				stack = stack[:n-1]
			}
		case "loadi":
			if n < 1 {
				msg = under
			} else {
				k := stack[n-1]
				if k < 0 || k > 255 {
					msg = "bad address"
				} else {
					stack[n-1] = mem[k]
				}
			}
		case "storei":
			if n < 2 {
				msg = under
			} else {
				v := stack[n-2]
				k := stack[n-1]
				if k < 0 || k > 255 {
					msg = "bad address"
				} else {
					mem[k] = v
					stack = stack[:n-2]
				}
			}
		case "jmp":
			next = ins.target
		case "jz":
			if n < 1 {
				msg = under
			} else {
				if stack[n-1] == 0 {
					next = ins.target
				}
				stack = stack[:n-1]
			}
		case "jnz":
			if n < 1 {
				msg = under
			} else {
				if stack[n-1] != 0 {
					next = ins.target
				}
				stack = stack[:n-1]
			}
		case "call":
			if len(calls) >= 100 {
				msg = "call stack overflow"
			} else {
				calls = append(calls, pc+1)
				next = ins.target
			}
		case "ret":
			if len(calls) == 0 {
				msg = "return without call"
			} else {
				next = calls[len(calls)-1]
				calls = calls[:len(calls)-1]
			}
		case "print":
			if n < 1 {
				msg = under
			} else {
				out.WriteString(strconv.FormatInt(stack[n-1], 10))
				out.WriteByte('\n')
				stack = stack[:n-1]
			}
		case "emit":
			if n < 1 {
				msg = under
			} else {
				a := stack[n-1]
				if a == 10 || (a >= 32 && a <= 126) {
					out.WriteByte(byte(a))
					stack = stack[:n-1]
				} else {
					msg = "bad character"
				}
			}
		case "read":
			if readIdx >= len(data) {
				msg = "end of input"
			} else if n+1 > maxStack {
				msg = over
			} else {
				stack = append(stack, data[readIdx])
				readIdx++
			}
		case "halt":
			stop = true
		}
		if msg != "" {
			errLine = ins.line
			errMsg = msg
			break
		}
		if stop {
			break
		}
		pc = next
		if len(stack) > maxLen {
			maxLen = len(stack)
		}
	}

	var final bytes.Buffer
	res := out.Bytes()
	final.Write(res)
	if len(res) > 0 && res[len(res)-1] != '\n' {
		final.WriteByte('\n')
	}
	if errMsg == "" {
		final.WriteString("halted\n")
	} else {
		fmt.Fprintf(&final, "error line %d: %s\n", errLine, errMsg)
	}
	fmt.Fprintf(&final, "steps %d max %d\n", steps, maxLen)
	if len(stack) == 0 {
		final.WriteString("stack: empty\n")
	} else {
		final.WriteString("stack:")
		for _, v := range stack {
			final.WriteString(" ")
			final.WriteString(strconv.FormatInt(v, 10))
		}
		final.WriteString("\n")
	}
	first := true
	for k := 0; k < 256; k++ {
		if mem[k] != 0 {
			if first {
				final.WriteString("memory:")
				first = false
			}
			fmt.Fprintf(&final, " %d=%d", k, mem[k])
		}
	}
	if first {
		final.WriteString("memory: empty\n")
	} else {
		final.WriteString("\n")
	}
	os.Stdout.Write(final.Bytes())
	os.Exit(0)
}
```