```zepto
# Checked registers: 26 signed 64-bit registers with trap, wrap and sat overflow modes.
# Exact results are computed with big integers and then settled into the register.

let MAXV = 9223372036854775807
let MINV = -9223372036854775807 - 1
let BMAX: big = big(MAXV)
let BMIN: big = big(MINV)
let TWO64: big = BMAX * 2 + 2

# Reduce any big value modulo 2^64 into the signed range MIN..MAX.
fn wrap_big(r: big) -> int {
    let m = r % TWO64
    if m > BMAX {
        return int(m - TWO64)
    }
    return int(m)
}

# Store an exact result into register index r, handling overflow by mode.
# Returns 1 if an error line was printed, 0 otherwise.
fn store(exact: big, mode: str, r: int, regs: [int], n: int) -> int {
    if exact >= BMIN and exact <= BMAX {
        regs[r] = int(exact)
        return 0
    }
    if mode == "trap" {
        print(f"line {n}: overflow")
        return 1
    }
    if mode == "wrap" {
        regs[r] = wrap_big(exact)
    } else {
        if exact > BMAX {
            regs[r] = MAXV
        } else {
            regs[r] = MINV
        }
    }
    return 0
}

fn ri(tok: str) -> int {
    return ord(tok) - 97
}

# Operand as big (register or literal).
fn bval(tok: str, regs: [int]) -> big {
    if tok.isalpha() {
        return big(regs[ri(tok)])
    }
    return big(int(tok))
}

# Operand as int (register or literal, always fits).
fn ival(tok: str, regs: [int]) -> int {
    if tok.isalpha() {
        return regs[ri(tok)]
    }
    return int(tok)
}

fn main() {
    let regs: [int] = [0] * 26
    let mode = "trap"
    let errors = 0
    let lines = read_lines()
    for i in range(len(lines)) {
        let n = i + 1
        let p = lines[i].split()
        if len(p) == 0 {
            continue
        }
        let cmd = p[0]
        if cmd == "mode" {
            mode = p[1]
        } elif cmd == "print" {
            print(regs[ri(p[1])])
        } elif cmd == "hex" {
            let u = big(regs[ri(p[1])]) % TWO64
            let base32 = big(2) ** 32
            let hi = int(u // base32)
            let lo = int(u % base32)
            print(f"{hi:08x}{lo:08x}")
        } elif cmd == "set" {
            let r = ri(p[1])
            regs[r] = ival(p[2], regs)
        } elif cmd == "add" {
            let r = ri(p[1])
            let exact = big(regs[r]) + bval(p[2], regs)
            errors += store(exact, mode, r, regs, n)
        } elif cmd == "sub" {
            let r = ri(p[1])
            let exact = big(regs[r]) - bval(p[2], regs)
            errors += store(exact, mode, r, regs, n)
        } elif cmd == "mul" {
            let r = ri(p[1])
            let exact = big(regs[r]) * bval(p[2], regs)
            errors += store(exact, mode, r, regs, n)
        } elif cmd == "div" {
            let r = ri(p[1])
            let b = bval(p[2], regs)
            if b == 0 {
                print(f"line {n}: division by zero")
                errors += 1
            } else {
                let exact = trunc_div(big(regs[r]), b)
                errors += store(exact, mode, r, regs, n)
            }
        } elif cmd == "rem" {
            let r = ri(p[1])
            let b = bval(p[2], regs)
            if b == 0 {
                print(f"line {n}: division by zero")
                errors += 1
            } else {
                regs[r] = int(trunc_mod(big(regs[r]), b))
            }
        } elif cmd == "neg" {
            let r = ri(p[1])
            let exact = -big(regs[r])
            errors += store(exact, mode, r, regs, n)
        } elif cmd == "shl" {
            let r = ri(p[1])
            let k = int(p[2])
            regs[r] = wrap_big(big(regs[r]) * (big(2) ** k))
        } elif cmd == "shr" {
            let r = ri(p[1])
            let k = int(p[2])
            regs[r] = int(big(regs[r]) // (big(2) ** k))
        } elif cmd == "and" {
            let r = ri(p[1])
            regs[r] = regs[r] & ival(p[2], regs)
        } elif cmd == "xor" {
            let r = ri(p[1])
            regs[r] = regs[r] ^ ival(p[2], regs)
        }
    }
    print(f"errors: {errors}")
}
```