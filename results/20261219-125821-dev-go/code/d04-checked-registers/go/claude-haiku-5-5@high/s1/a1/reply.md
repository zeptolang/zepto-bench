```go
package main

import (
	"bufio"
	"fmt"
	"math/big"
	"os"
	"strconv"
	"strings"
)

var regs [26]int64
var mode = "trap"
var out *bufio.Writer

var maxBig = big.NewInt(0).SetInt64(1<<63 - 1)
var minBig = big.NewInt(0).SetInt64(-1 << 63)
var mask64 = new(big.Int).Sub(new(big.Int).Lsh(big.NewInt(1), 64), big.NewInt(1))

func isReg(tok string) bool {
	return len(tok) == 1 && tok[0] >= 'a' && tok[0] <= 'z'
}

func regIdx(tok string) int {
	return int(tok[0] - 'a')
}

func val(tok string) int64 {
	if isReg(tok) {
		return regs[regIdx(tok)]
	}
	v, _ := strconv.ParseInt(tok, 10, 64)
	return v
}

// clamp converts an exact result according to the current mode.
// Returns value and ok=false when a trap-mode overflow occurred.
func clamp(exact *big.Int) (int64, bool) {
	if exact.Cmp(minBig) >= 0 && exact.Cmp(maxBig) <= 0 {
		return exact.Int64(), true
	}
	switch mode {
	case "trap":
		return 0, false
	case "wrap":
		m := new(big.Int).And(exact, mask64)
		return int64(m.Uint64()), true
	default: // sat
		if exact.Sign() > 0 {
			return 1<<63 - 1, true
		}
		return -1 << 63, true
	}
}

func main() {
	scanner := bufio.NewScanner(os.Stdin)
	scanner.Buffer(make([]byte, 1024*1024), 1024*1024)
	out = bufio.NewWriter(os.Stdout)
	defer out.Flush()

	lineNo := 0
	errs := 0
	overflowMsg := func() {
		errs++
		fmt.Fprintf(out, "line %d: overflow\n", lineNo)
	}
	divZeroMsg := func() {
		errs++
		fmt.Fprintf(out, "line %d: division by zero\n", lineNo)
	}

	for scanner.Scan() {
		lineNo++
		line := strings.TrimRight(scanner.Text(), "\r")
		f := strings.Fields(line)
		if len(f) == 0 {
			continue
		}
		switch f[0] {
		case "mode":
			mode = f[1]
		case "set":
			v := val(f[2])
			regs[regIdx(f[1])] = v
		case "add", "sub", "mul":
			r := regIdx(f[1])
			a := big.NewInt(regs[r])
			b := big.NewInt(val(f[2]))
			exact := new(big.Int)
			switch f[0] {
			case "add":
				exact.Add(a, b)
			case "sub":
				exact.Sub(a, b)
			case "mul":
				exact.Mul(a, b)
			}
			res, ok := clamp(exact)
			if !ok {
				overflowMsg()
			} else {
				regs[r] = res
			}
		case "div", "rem":
			r := regIdx(f[1])
			a := regs[r]
			b := val(f[2])
			if b == 0 {
				divZeroMsg()
				continue
			}
			if f[0] == "rem" {
				if b == -1 {
					regs[r] = 0
				} else {
					regs[r] = a % b
				}
			} else {
				if a == -1<<63 && b == -1 {
					exact := new(big.Int).Neg(minBig)
					res, ok := clamp(exact)
					if !ok {
						overflowMsg()
					} else {
						regs[r] = res
					}
				} else {
					regs[r] = a / b
				}
			}
		case "neg":
			r := regIdx(f[1])
			exact := new(big.Int).Neg(big.NewInt(regs[r]))
			res, ok := clamp(exact)
			if !ok {
				overflowMsg()
			} else {
				regs[r] = res
			}
		case "shl":
			r := regIdx(f[1])
			k, _ := strconv.Atoi(f[2])
			regs[r] = int64(uint64(regs[r]) << uint(k))
		case "shr":
			r := regIdx(f[1])
			k, _ := strconv.Atoi(f[2])
			regs[r] = regs[r] >> uint(k)
		case "and":
			r := regIdx(f[1])
			regs[r] &= val(f[2])
		case "xor":
			r := regIdx(f[1])
			regs[r] ^= val(f[2])
		case "print":
			fmt.Fprintf(out, "%d\n", regs[regIdx(f[1])])
		case "hex":
			fmt.Fprintf(out, "%016x\n", uint64(regs[regIdx(f[1])]))
		}
	}
	fmt.Fprintf(out, "errors: %d\n", errs)
}
```