```go
package main

import (
	"bufio"
	"fmt"
	"math"
	"math/big"
	"os"
	"strconv"
	"strings"
)

var regs [26]int64
var mode = "trap"
var out *bufio.Writer
var errs int

func isReg(s string) bool {
	return len(s) == 1 && s[0] >= 'a' && s[0] <= 'z'
}

func val(s string) int64 {
	if isReg(s) {
		return regs[s[0]-'a']
	}
	v, _ := strconv.ParseInt(s, 10, 64)
	return v
}

func overflowErr(ln int) {
	fmt.Fprintf(out, "line %d: overflow\n", ln)
	errs++
}

// arith performs op ('+', '-', '*', '/') on a and b, storing into register dst.
func arith(op byte, ln int, dst int, a, b int64) {
	exact := new(big.Int)
	A := big.NewInt(a)
	B := big.NewInt(b)
	var native int64
	switch op {
	case '+':
		exact.Add(A, B)
		native = a + b
	case '-':
		exact.Sub(A, B)
		native = a - b
	case '*':
		exact.Mul(A, B)
		native = a * b
	case '/':
		exact.Quo(A, B)
		native = a / b
	}
	if exact.IsInt64() {
		regs[dst] = exact.Int64()
		return
	}
	switch mode {
	case "trap":
		overflowErr(ln)
	case "wrap":
		regs[dst] = native
	case "sat":
		if exact.Sign() > 0 {
			regs[dst] = math.MaxInt64
		} else {
			regs[dst] = math.MinInt64
		}
	}
}

func main() {
	out = bufio.NewWriter(os.Stdout)
	defer out.Flush()

	scanner := bufio.NewScanner(os.Stdin)
	scanner.Buffer(make([]byte, 1024*1024), 1024*1024)
	ln := 0
	for scanner.Scan() {
		ln++
		fields := strings.Fields(scanner.Text())
		if len(fields) == 0 {
			continue
		}
		switch fields[0] {
		case "mode":
			mode = fields[1]
		case "set":
			r := int(fields[1][0] - 'a')
			regs[r] = val(fields[2])
		case "add", "sub", "mul":
			r := int(fields[1][0] - 'a')
			b := val(fields[2])
			a := regs[r]
			var op byte
			switch fields[0] {
			case "add":
				op = '+'
			case "sub":
				op = '-'
			default:
				op = '*'
			}
			arith(op, ln, r, a, b)
		case "div", "rem":
			r := int(fields[1][0] - 'a')
			b := val(fields[2])
			if b == 0 {
				fmt.Fprintf(out, "line %d: division by zero\n", ln)
				errs++
				break
			}
			a := regs[r]
			if fields[0] == "div" {
				arith('/', ln, r, a, b)
			} else {
				regs[r] = a % b
			}
		case "neg":
			r := int(fields[1][0] - 'a')
			arith('-', ln, r, 0, regs[r])
		case "shl":
			r := int(fields[1][0] - 'a')
			k, _ := strconv.Atoi(fields[2])
			regs[r] = int64(uint64(regs[r]) << uint(k))
		case "shr":
			r := int(fields[1][0] - 'a')
			k, _ := strconv.Atoi(fields[2])
			regs[r] = regs[r] >> uint(k)
		case "and":
			r := int(fields[1][0] - 'a')
			regs[r] = regs[r] & val(fields[2])
		case "xor":
			r := int(fields[1][0] - 'a')
			regs[r] = regs[r] ^ val(fields[2])
		case "print":
			r := int(fields[1][0] - 'a')
			fmt.Fprintln(out, regs[r])
		case "hex":
			r := int(fields[1][0] - 'a')
			fmt.Fprintf(out, "%016x\n", uint64(regs[r]))
		}
	}
	fmt.Fprintf(out, "errors: %d\n", errs)
}
```