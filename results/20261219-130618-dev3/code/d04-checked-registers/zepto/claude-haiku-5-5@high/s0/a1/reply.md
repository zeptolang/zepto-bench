```zepto
# Checked registers: a 26-register machine with trap, wrap and sat overflow modes.
# Exact results are computed with big integers, then fitted into the 64-bit range.

let MAXB = big(9223372036854775807)
let MINB = -MAXB - 1
let TWO64 = 18446744073709551616

fn reg_idx(tok: str) -> int {
    return ord(tok) - 97
}

fn operand(regs: [int], tok: str) -> int {
    if tok.isalpha() {
        return regs[ord(tok) - 97]
    }
    return int(tok)
}

# Returns the stored value, or none when the mode is trap and the result overflows.
fn fit(exact: big, mode: str) -> int? {
    if exact >= MINB and exact <= MAXB {
        return int(exact)
    }
    if mode == "wrap" {
        return wrap64(exact)
    }
    if mode == "sat" {
        if exact > MAXB {
            return 9223372036854775807
        }
        return -9223372036854775807 - 1
    }
    return none
}

fn main() {
    let regs: [int] = []
    for i in range(26) {
        regs.append(0)
    }
    let mode = "trap"
    let errors = 0
    let lines = read_lines()

    for idx in range(len(lines)) {
        let ln = idx + 1
        let parts = lines[idx].strip().split(" ")
        let op = parts[0]

        if op == "mode" {
            mode = parts[1]
        } elif op == "print" {
            print(regs[reg_idx(parts[1])])
        } elif op == "hex" {
            let u = big(regs[reg_idx(parts[1])])
            if u < 0 {
                u = u + TWO64
            }
            print(f"{u:016x}")
        } elif op == "set" {
            let r = reg_idx(parts[1])
            regs[r] = operand(regs, parts[2])
        } elif op == "add" or op == "sub" or op == "mul" or op == "div" or op == "rem" {
            let r = reg_idx(parts[1])
            let bv = operand(regs, parts[2])
            if bv == 0 and (op == "div" or op == "rem") {
                print(f"line {ln}: division by zero")
                errors += 1
            } else {
                let a = big(regs[r])
                let b = big(bv)
                let exact = big(0)
                if op == "add" {
                    exact = a + b
                } elif op == "sub" {
                    exact = a - b
                } elif op == "mul" {
                    exact = a * b
                } elif op == "div" {
                    exact = trunc_div(a, b)
                } else {
                    exact = trunc_mod(a, b)
                }
                let v = fit(exact, mode)
                if v == none {
                    print(f"line {ln}: overflow")
                    errors += 1
                } else {
                    regs[r] = v!
                }
            }
        } elif op == "neg" {
            let r = reg_idx(parts[1])
            let exact = -big(regs[r])
            let v = fit(exact, mode)
            if v == none {
                print(f"line {ln}: overflow")
                errors += 1
            } else {
                regs[r] = v!
            }
        } elif op == "shl" {
            let r = reg_idx(parts[1])
            let k = int(parts[2])
            regs[r] = wrap64(big(regs[r]) << k)
        } elif op == "shr" {
            let r = reg_idx(parts[1])
            let k = int(parts[2])
            regs[r] = regs[r] >> k
        } elif op == "and" {
            let r = reg_idx(parts[1])
            regs[r] = regs[r] & operand(regs, parts[2])
        } elif op == "xor" {
            let r = reg_idx(parts[1])
            regs[r] = regs[r] ^ operand(regs, parts[2])
        }
    }

    print(f"errors: {errors}")
}
```