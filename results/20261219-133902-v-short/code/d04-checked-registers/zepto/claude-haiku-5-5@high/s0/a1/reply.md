```zepto
# Checked registers: 26 signed 64-bit registers with trap / wrap / sat overflow modes.

fn ri(s: str) -> int {
    return ord(s) - 97
}

# Read an operand: a register name (a letter) or a decimal integer literal.
fn opnd(regs: [int], x: str) -> int {
    if ord(x[0:1]) >= 97 {
        return regs[ord(x) - 97]
    }
    return int(x)
}

# Truncated (toward zero) integer division on exact big values.
fn tdiv(a: big, b: big) -> big {
    let q = a // b
    if a % b != 0 and (a < 0) != (b < 0) {
        q = q + 1
    }
    return q
}

# Store an exact result into a register according to the mode.
# Returns true when an overflow error line was printed.
fn store(regs: [int], idx: int, exact: big, mode: str, ln: int) -> bool {
    let hi: big = 9223372036854775807
    let lo: big = -9223372036854775807 - 1
    if exact > hi or exact < lo {
        if mode == "wrap" {
            regs[idx] = wrap64(exact)
            return false
        }
        if mode == "sat" {
            if exact > hi {
                regs[idx] = 9223372036854775807
            } else {
                regs[idx] = -9223372036854775807 - 1
            }
            return false
        }
        print(f"line {ln}: overflow")
        return true
    }
    regs[idx] = wrap64(exact)
    return false
}

# 16 lowercase hex digits of the 64-bit two's complement pattern.
# Floor division by 16 is an arithmetic shift, so 16 nibbles cover all 64 bits.
fn hexs(v: int) -> str {
    let digits = "0123456789abcdef"
    let out = ""
    let x = v
    for k in range(16) {
        let d = x % 16
        out = digits[d:d + 1] + out
        x = x // 16
    }
    return out
}

fn main() {
    let regs: [int] = []
    for k in range(26) {
        regs.append(0)
    }
    let mode = "trap"
    let errors = 0

    for i, line in enumerate(read_lines()) {
        let ln = i + 1
        if line != "" {
            let p = line.split(" ")
            let cmd = p[0]
            if cmd == "mode" {
                mode = p[1]
            } elif cmd == "set" {
                let r = ri(p[1])
                regs[r] = opnd(regs, p[2])
            } elif cmd == "add" {
                let r = ri(p[1])
                let a: big = regs[r]
                let b: big = opnd(regs, p[2])
                let res: big = a + b
                if store(regs, r, res, mode, ln) {
                    errors += 1
                }
            } elif cmd == "sub" {
                let r = ri(p[1])
                let a: big = regs[r]
                let b: big = opnd(regs, p[2])
                let res: big = a - b
                if store(regs, r, res, mode, ln) {
                    errors += 1
                }
            } elif cmd == "mul" {
                let r = ri(p[1])
                let a: big = regs[r]
                let b: big = opnd(regs, p[2])
                let res: big = a * b
                if store(regs, r, res, mode, ln) {
                    errors += 1
                }
            } elif cmd == "div" {
                let r = ri(p[1])
                let b: big = opnd(regs, p[2])
                if b == 0 {
                    print(f"line {ln}: division by zero")
                    errors += 1
                } else {
                    let a: big = regs[r]
                    if store(regs, r, tdiv(a, b), mode, ln) {
                        errors += 1
                    }
                }
            } elif cmd == "rem" {
                let r = ri(p[1])
                let b: big = opnd(regs, p[2])
                if b == 0 {
                    print(f"line {ln}: division by zero")
                    errors += 1
                } else {
                    let a: big = regs[r]
                    let q = tdiv(a, b)
                    let res: big = a - b * q
                    regs[r] = wrap64(res)
                }
            } elif cmd == "neg" {
                let r = ri(p[1])
                let a: big = regs[r]
                let res: big = 0 - a
                if store(regs, r, res, mode, ln) {
                    errors += 1
                }
            } elif cmd == "shl" {
                let r = ri(p[1])
                let k = int(p[2])
                let pw: big = 1
                for j in range(k) {
                    pw = pw * 2
                }
                let a: big = regs[r]
                regs[r] = wrap64(a * pw)
            } elif cmd == "shr" {
                let r = ri(p[1])
                let k = int(p[2])
                let pw: big = 1
                for j in range(k) {
                    pw = pw * 2
                }
                let a: big = regs[r]
                regs[r] = wrap64(a // pw)
            } elif cmd == "and" {
                let r = ri(p[1])
                regs[r] = regs[r] & opnd(regs, p[2])
            } elif cmd == "xor" {
                let r = ri(p[1])
                regs[r] = regs[r] ^ opnd(regs, p[2])
            } elif cmd == "print" {
                print(regs[ri(p[1])])
            } elif cmd == "hex" {
                print(hexs(regs[ri(p[1])]))
            }
        }
    }

    print(f"errors: {errors}")
}
```