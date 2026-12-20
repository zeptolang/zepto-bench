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
var two64 *big.Int

func isReg(t string) bool {
	return len(t) == 1 && t[0] >= 'a' && t[0] <= 'z'
}

func val(t string) int64 {
	if isReg(t) {
		return regs[t[0]-'a']
	}
	v, _ := strconv.ParseInt(t, 10, 64)
	return v
}

func store(line int, idx int, x *big.Int) {
	if x.IsInt64() {
		regs[idx] = x.Int64()
		return
	}
	switch mode {
	case "trap":
		fmt.Fprintf(out, "line %d: overflow\n", line)
		errs++
	case "wrap":
		m := new(big.Int).Mod(x, two64)
		u := m.Uint64()
		regs[idx] = int64(u)
	case "sat":
		if x.Sign() > 0 {
			regs[idx] = math.MaxInt64
		} else {
			regs[idx] = math.MinInt64
		}
	}
}

func main() {
	two64 = new(big.Int).Lsh(big.NewInt(1), 64)
	out = bufio.NewWriter(os.Stdout)
	defer out.Flush()

	scanner := bufio.NewScanner(os.Stdin)
	scanner.Buffer(make([]byte, 1<<16), 1<<20)

	line := 0
	for scanner.Scan() {
		line++
		f := strings.Fields(scanner.Text())
		if len(f) == 0 {
			continue
		}
		switch f[0] {
		case "mode":
			mode = f[1]
		case "set":
			idx := int(f[1][0] - 'a')
			regs[idx] = val(f[2])
		case "add", "sub", "mul":
			idx := int(f[1][0] - 'a')
			a := big.NewInt(regs[idx])
			b := big.NewInt(val(f[2]))
			z := new(big.Int)
			switch f[0] {
			case "add":
				z.Add(a, b)
			case "sub":
				z.Sub(a, b)
			case "mul":
				z.Mul(a, b)
			}
			store(line, idx, z)
		case "div", "rem":
			idx := int(f[1][0] - 'a')
			bv := val(f[2])
			if bv == 0 {
				fmt.Fprintf(out, "line %d: division by zero\n", line)
				errs++
				continue
			}
			a := big.NewInt(regs[idx])
			b := big.NewInt(bv)
			z := new(big.Int)
			if f[0] == "div" {
				z.Quo(a, b)
			} else {
				z.Rem(a, b)
			}
			store(line, idx, z)
		case "neg":
			idx := int(f[1][0] - 'a')
			a := big.NewInt(regs[idx])
			z := new(big.Int).Neg(a)
			store(line, idx, z)
		case "shl":
			idx := int(f[1][0] - 'a')
			k, _ := strconv.Atoi(f[2])
			regs[idx] = int64(uint64(regs[idx]) << uint(k))
		case "shr":
			idx := int(f[1][0] - 'a')
			k, _ := strconv.Atoi(f[2])
			regs[idx] = regs[idx] >> uint(k)
		case "and":
			idx := int(f[1][0] - 'a')
			regs[idx] &= val(f[2])
		case "xor":
			idx := int(f[1][0] - 'a')
			regs[idx] ^= val(f[2])
		case "print":
			idx := int(f[1][0] - 'a')
			fmt.Fprintln(out, regs[idx])
		case "hex":
			idx := int(f[1][0] - 'a')
			fmt.Fprintf(out, "%016x\n", uint64(regs[idx]))
		}
	}
	fmt.Fprintf(out, "errors: %d\n", errs)
}
```