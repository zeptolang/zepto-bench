```zepto
# Checked registers: a register machine with trap, wrap and saturating overflow modes.

fn ri(t: str) -> int {
    return ord(t) - 97
}

# Operand: a register name (starts with a lowercase letter) or a decimal integer.
fn val(regs: [int], t: str) -> big {
    if t[0] >= "a" {
        return big(regs[ord(t) - 97])
    }
    return big(int(t))
}

# Store an exact result into register idx, applying the overflow mode.
# Returns 1 if an error line was printed, 0 otherwise.
fn apply(res: big, ln: int, mode: str, regs: [int], idx: int) -> int {
    let lo = big(-9223372036854775807) - 1
    let hi = big(9223372036854775807)
    if res >= lo and res <= hi {
        regs[idx] = int(res)
        return 0
    }
    if mode == "trap" {
        print(f"line {ln}: overflow")
        return 1
    }
    if mode == "wrap" {
        regs[idx] = wrap64(res)
        return 0
    }
    if res > hi {
        regs[idx] = 9223372036854775807
    } else {
        regs[idx] = -9223372036854775807 - 1
    }
    return 0
}

fn main() {
    let regs: [int] = []
    for _ in range(26) {
        regs.append(0)
    }
    let two64 = big(2) ** 64
    let two63 = big(2) ** 63
    let mode = "trap"
    let errors = 0
    let ln = 0

    for line in read_lines() {
        ln += 1
        if line == "" {
            continue
        }
        let p = line.split(" ")
        let cmd = p[0]
        if cmd == "mode" {
            mode = p[1]
        } elif cmd == "print" {
            print(regs[ri(p[1])])
        } elif cmd == "hex" {
            let u = big(regs[ri(p[1])]) % two64
            print(f"{u:016x}")
        } elif cmd == "neg" {
            let i = ri(p[1])
            errors += apply(big(0) - big(regs[i]), ln, mode, regs, i)
        } elif cmd == "set" {
            let i = ri(p[1])
            errors += apply(val(regs, p[2]), ln, mode, regs, i)
        } elif cmd == "add" {
            let i = ri(p[1])
            let res = big(regs[i]) + val(regs, p[2])
            errors += apply(res, ln, mode, regs, i)
        } elif cmd == "sub" {
            let i = ri(p[1])
            let res = big(regs[i]) - val(regs, p[2])
            errors += apply(res, ln, mode, regs, i)
        } elif cmd == "mul" {
            let i = ri(p[1])
            let res = big(regs[i]) * val(regs, p[2])
            errors += apply(res, ln, mode, regs, i)
        } elif cmd == "div" or cmd == "rem" {
            let i = ri(p[1])
            let b = val(regs, p[2])
            if b == big(0) {
                print(f"line {ln}: division by zero")
                errors += 1
            } elif cmd == "div" {
                errors += apply(trunc_div(big(regs[i]), b), ln, mode, regs, i)
            } else {
                errors += apply(trunc_mod(big(regs[i]), b), ln, mode, regs, i)
            }
        } elif cmd == "shl" {
            let i = ri(p[1])
            let k = int(p[2])
            let u = big(regs[i]) % two64
            let s = (u * (big(2) ** k)) % two64
            if s >= two63 {
                s = s - two64
            }
            errors += apply(s, ln, mode, regs, i)
        } elif cmd == "shr" {
            let i = ri(p[1])
            let k = int(p[2])
            let res = big(regs[i]) // (big(2) ** k)
            errors += apply(res, ln, mode, regs, i)
        } elif cmd == "and" {
            let i = ri(p[1])
            let res = big(regs[i]) & val(regs, p[2])
            errors += apply(res, ln, mode, regs, i)
        } elif cmd == "xor" {
            let i = ri(p[1])
            let res = big(regs[i]) ^ val(regs, p[2])
            errors += apply(res, ln, mode, regs, i)
        }
    }
    print(f"errors: {errors}")
}
```