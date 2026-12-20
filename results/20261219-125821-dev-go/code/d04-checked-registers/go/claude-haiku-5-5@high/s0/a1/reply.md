```go
package main

import (
	"bufio"
	"fmt"
	"math"
	"os"
	"strconv"
	"strings"
)

type result struct {
	v   int64
	ovf bool
	pos bool
}

var regs [26]int64
var mode = "trap"
var out *bufio.Writer
var errCount int

func val(tok string) int64 {
	if len(tok) == 1 && tok[0] >= 'a' && tok[0] <= 'z' {
		return regs[tok[0]-'a']
	}
	n, _ := strconv.ParseInt(tok, 10, 64)
	return n
}

func reg(tok string) int {
	return int(tok[0] - 'a')
}

func applyResult(lineNo int, r int, res result) {
	if !res.ovf {
		regs[r] = res.v
		return
	}
	switch mode {
	case "trap":
		fmt.Fprintf(out, "line %d: overflow\n", lineNo)
		errCount++
	case "wrap":
		regs[r] = res.v
	case "sat":
		if res.pos {
			regs[r] = math.MaxInt64
		} else {
			regs[r] = math.MinInt64
		}
	}
}

func divZero(lineNo int) {
	fmt.Fprintf(out, "line %d: division by zero\n", lineNo)
	errCount++
}

func main() {
	out = bufio.NewWriterSize(os.Stdout, 1<<16)
	defer out.Flush()

	scanner := bufio.NewScanner(os.Stdin)
	scanner.Buffer(make([]byte, 1<<20), 1<<24)
	lineNo := 0
	for scanner.Scan() {
		lineNo++
		fields := strings.Fields(scanner.Text())
		if len(fields) == 0 {
			continue
		}
		switch fields[0] {
		case "mode":
			mode = fields[1]
		case "set":
			r := reg(fields[1])
			regs[r] = val(fields[2])
		case "add":
			r := reg(fields[1])
			a := regs[r]
			b := val(fields[2])
			s := a + b
			ovf := (a >= 0 && b >= 0 && s < 0) || (a < 0 && b < 0 && s >= 0)
			applyResult(lineNo, r, result{s, ovf, a >= 0})
		case "sub":
			r := reg(fields[1])
			a := regs[r]
			b := val(fields[2])
			d := a - b
			ovf := (a >= 0 && b < 0 && d < 0) || (a < 0 && b >= 0 && d >= 0)
			applyResult(lineNo, r, result{d, ovf, a >= 0})
		case "mul":
			r := reg(fields[1])
			a := regs[r]
			b := val(fields[2])
			p := a * b
			ovf := false
			if a != 0 && b != 0 {
				if (a == -1 && b == math.MinInt64) || (b == -1 && a == math.MinInt64) {
					ovf = true
				} else if p/b != a {
					ovf = true
				}
			}
			applyResult(lineNo, r, result{p, ovf, (a < 0) == (b < 0)})
		case "div":
			r := reg(fields[1])
			a := regs[r]
			b := val(fields[2])
			if b == 0 {
				divZero(lineNo)
				break
			}
			if a == math.MinInt64 && b == -1 {
				applyResult(lineNo, r, result{math.MinInt64, true, true})
			} else {
				applyResult(lineNo, r, result{a / b, false, false})
			}
		case "rem":
			r := reg(fields[1])
			a := regs[r]
			b := val(fields[2])
			if b == 0 {
				divZero(lineNo)
				break
			}
			if b == -1 {
				regs[r] = 0
			} else {
				regs[r] = a % b
			}
		case "neg":
			r := reg(fields[1])
			a := regs[r]
			if a == math.MinInt64 {
				applyResult(lineNo, r, result{math.MinInt64, true, true})
			} else {
				applyResult(lineNo, r, result{-a, false, false})
			}
		case "shl":
			r := reg(fields[1])
			k, _ := strconv.Atoi(fields[2])
			regs[r] = int64(uint64(regs[r]) << uint(k))
		case "shr":
			r := reg(fields[1])
			k, _ := strconv.Atoi(fields[2])
			regs[r] = regs[r] >> uint(k)
		case "and":
			r := reg(fields[1])
			regs[r] = regs[r] & val(fields[2])
		case "xor":
			r := reg(fields[1])
			regs[r] = regs[r] ^ val(fields[2])
		case "print":
			r := reg(fields[1])
			fmt.Fprintf(out, "%d\n", regs[r])
		case "hex":
			r := reg(fields[1])
			fmt.Fprintf(out, "%016x\n", uint64(regs[r]))
		}
	}
	fmt.Fprintf(out, "errors: %d\n", errCount)
}
```