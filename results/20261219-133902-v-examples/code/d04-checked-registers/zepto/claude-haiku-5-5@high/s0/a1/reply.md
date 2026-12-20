```zepto
# Checked registers: a register machine with trap, wrap and saturating modes.
# Exact arithmetic uses big; bit operations work on 64-bit two's complement
# patterns expressed as arrays of 64 bits.

let MAXV = 9223372036854775807
let MINV = -9223372036854775807 - 1

# Brings an exact result into the 64-bit range according to the mode.
# Returns none only for an overflow in trap mode.
fn settle(r: big, mode: str) -> int? {
    let hi: big = MAXV
    let lo: big = MINV
    if r > hi or r < lo {
        if mode == "trap" { return none }
        if mode == "sat" {
            if r > hi { return MAXV }
            return MINV
        }
    }
    return wrap64(r)
}

fn arith(op: str, a: int, b: int, mode: str) -> int? {
    let ba: big = a
    let bb: big = b
    if op == "add" { return settle(ba + bb, mode) }
    if op == "sub" { return settle(ba - bb, mode) }
    if op == "mul" { return settle(ba * bb, mode) }
    if op == "neg" { return settle(-ba, mode) }
    if op == "div" {
        if b == -1 and a == MINV { return settle(-ba, mode) }
        return trunc_div(a, b)
    }
    # rem
    if b == -1 { return 0 }
    return trunc_mod(a, b)
}

fn ridx(t: str) -> int {
    return ord(t) - 97
}

fn val(t: str, regs: [int]) -> int {
    if ord(t[0]) >= 97 {
        return regs[ord(t) - 97]
    }
    return int(t)
}

fn store(regs: [int], ri: int, res: int?, ln: int) -> int {
    if res == none {
        print(f"line {ln}: overflow")
        return 1
    }
    regs[ri] = res!
    return 0
}

fn powers() -> [int] {
    let p: [int] = [1]
    for i in range(1, 63) {
        p.append(p[i - 1] * 2)
    }
    return p
}

# Bits 0..62 are the low bits; bit 63 is the sign bit.
fn bits_of(a: int, P: [int]) -> [int] {
    let out: [int] = []
    for i in range(63) {
        out.append((a // P[i]) % 2)
    }
    if a < 0 {
        out.append(1)
    } else {
        out.append(0)
    }
    return out
}

fn from_bits(b: [int], P: [int]) -> int {
    let low = 0
    for i in range(63) {
        low += b[i] * P[i]
    }
    if b[63] == 1 {
        return low + MINV
    }
    return low
}

fn bitop(a: int, b: int, P: [int], is_and: bool) -> int {
    let x = bits_of(a, P)
    let y = bits_of(b, P)
    let out: [int] = []
    for i in range(64) {
        if is_and {
            out.append(x[i] * y[i])
        } else {
            out.append((x[i] + y[i]) % 2)
        }
    }
    return from_bits(out, P)
}

fn shift(a: int, k: int, left: bool, P: [int]) -> int {
    let b = bits_of(a, P)
    let out: [int] = [0] * 64
    for i in range(64) {
        if left {
            if i - k >= 0 {
                out[i] = b[i - k]
            }
        } else {
            if i + k <= 63 {
                out[i] = b[i + k]
            } else {
                out[i] = b[63]
            }
        }
    }
    return from_bits(out, P)
}

fn hexstr(a: int, P: [int]) -> str {
    let b = bits_of(a, P)
    let digits = "0123456789abcdef"
    let s = ""
    for t in range(16) {
        let j = 15 - t
        let d = b[4 * j] + 2 * b[4 * j + 1] + 4 * b[4 * j + 2] + 8 * b[4 * j + 3]
        s = s + digits[d]
    }
    return s
}

fn main() {
    let P = powers()
    let regs: [int] = [0] * 26
    let mode = "trap"
    let errors = 0
    for idx, line in enumerate(read_lines()) {
        let ln = idx + 1
        let parts = line.split(" ")
        match parts[0] {
            "mode" => { mode = parts[1] }
            "set" => { regs[ridx(parts[1])] = val(parts[2], regs) }
            "add" => {
                let ri = ridx(parts[1])
                errors += store(regs, ri, arith("add", regs[ri], val(parts[2], regs), mode), ln)
            }
            "sub" => {
                let ri = ridx(parts[1])
                errors += store(regs, ri, arith("sub", regs[ri], val(parts[2], regs), mode), ln)
            }
            "mul" => {
                let ri = ridx(parts[1])
                errors += store(regs, ri, arith("mul", regs[ri], val(parts[2], regs), mode), ln)
            }
            "div" => {
                let ri = ridx(parts[1])
                let b = val(parts[2], regs)
                if b == 0 {
                    print(f"line {ln}: division by zero")
                    errors += 1
                } else {
                    errors += store(regs, ri, arith("div", regs[ri], b, mode), ln)
                }
            }
            "rem" => {
                let ri = ridx(parts[1])
                let b = val(parts[2], regs)
                if b == 0 {
                    print(f"line {ln}: division by zero")
                    errors += 1
                } else {
                    errors += store(regs, ri, arith("rem", regs[ri], b, mode), ln)
                }
            }
            "neg" => {
                let ri = ridx(parts[1])
                errors += store(regs, ri, arith("neg", regs[ri], 0, mode), ln)
            }
            "shl" => {
                let ri = ridx(parts[1])
                regs[ri] = shift(regs[ri], int(parts[2]), true, P)
            }
            "shr" => {
                let ri = ridx(parts[1])
                regs[ri] = shift(regs[ri], int(parts[2]), false, P)
            }
            "and" => {
                let ri = ridx(parts[1])
                regs[ri] = bitop(regs[ri], val(parts[2], regs), P, true)
            }
            "xor" => {
                let ri = ridx(parts[1])
                regs[ri] = bitop(regs[ri], val(parts[2], regs), P, false)
            }
            "print" => { print(regs[ridx(parts[1])]) }
            "hex" => { print(hexstr(regs[ridx(parts[1])], P)) }
            _ => {}
        }
    }
    print(f"errors: {errors}")
}
```