```zepto
# Checked registers: a register machine with trap, wrap and saturating overflow modes.
# Exact results are computed in big and then fitted into 64 bits.

let MAXI = 9223372036854775807
let MINI = -9223372036854775807 - 1
let BMAX: big = MAXI
let BMIN: big = MINI

# Register index for a letter a..z.
fn ri(tok: str) -> int {
    return ord(tok) - 97
}

# An operand: a register or a decimal integer.
fn value(tok: str, regs: [int]) -> int {
    if tok[0].isdigit() or tok[0] == "-" {
        return int(tok)
    }
    return regs[ord(tok) - 97]
}

# Fit an exact result into 64 bits according to the mode. none means trap.
fn fit(r: big, mode: str) -> int? {
    if r >= BMIN and r <= BMAX {
        return wrap64(r)
    }
    if mode == "wrap" {
        return wrap64(r)
    }
    if mode == "sat" {
        if r > BMAX {
            return MAXI
        }
        return MINI
    }
    return none
}

# add, sub, mul computed exactly, then fitted.
fn arith(op: str, a: int, b: int, mode: str) -> int? {
    let x: big = a
    let y: big = b
    let r: big = 0
    match op {
        "add" => { r = x + y }
        "sub" => { r = x - y }
        _ => { r = x * y }
    }
    return fit(r, mode)
}

# Truncated division (b is nonzero here).
fn divide(a: int, b: int, mode: str) -> int? {
    if a == MINI and b == -1 {
        if mode == "wrap" {
            return MINI
        }
        if mode == "sat" {
            return MAXI
        }
        return none
    }
    return trunc_div(a, b)
}

# Truncated remainder (b is nonzero here). Never overflows.
fn remainder(a: int, b: int) -> int {
    if b == -1 {
        return 0
    }
    return trunc_mod(a, b)
}

# Shift the 64-bit pattern left, dropping bits that leave the word.
fn shift_left(a: int, k: int) -> int {
    let x: big = a
    let p: big = 1
    for i in range(k) {
        p = p + p
    }
    return wrap64(x * p)
}

# Print the 64-bit pattern as 16 lowercase hex digits.
fn hex16(v: int) -> str {
    let s = ""
    let x = v
    for i in range(16) {
        let d = x & 15
        s = "0123456789abcdef"[d] + s
        x = x >> 4
    }
    return s
}

# Store a result if it exists; returns true when it was an overflow.
fn put(regs: [int], idx: int, v: int?) -> bool {
    if v == none {
        return true
    }
    regs[idx] = v!
    return false
}

fn main() {
    let regs: [int] = [0] * 26
    let mode = "trap"
    let errs = 0
    for i, line in enumerate(read_lines()) {
        let ln = i + 1
        let p = line.split(" ")
        match p[0] {
            "mode" => { mode = p[1] }
            "set" => { regs[ri(p[1])] = value(p[2], regs) }
            "add" | "sub" | "mul" => {
                let r = ri(p[1])
                let v = arith(p[0], regs[r], value(p[2], regs), mode)
                if put(regs, r, v) {
                    errs += 1
                    print(f"line {ln}: overflow")
                }
            }
            "div" => {
                let r = ri(p[1])
                let b = value(p[2], regs)
                if b == 0 {
                    errs += 1
                    print(f"line {ln}: division by zero")
                } else {
                    let v = divide(regs[r], b, mode)
                    if put(regs, r, v) {
                        errs += 1
                        print(f"line {ln}: overflow")
                    }
                }
            }
            "rem" => {
                let r = ri(p[1])
                let b = value(p[2], regs)
                if b == 0 {
                    errs += 1
                    print(f"line {ln}: division by zero")
                } else {
                    regs[r] = remainder(regs[r], b)
                }
            }
            "neg" => {
                let r = ri(p[1])
                let v = arith("sub", 0, regs[r], mode)
                if put(regs, r, v) {
                    errs += 1
                    print(f"line {ln}: overflow")
                }
            }
            "shl" => {
                let r = ri(p[1])
                regs[r] = shift_left(regs[r], int(p[2]))
            }
            "shr" => {
                let r = ri(p[1])
                regs[r] = regs[r] >> int(p[2])
            }
            "and" => {
                let r = ri(p[1])
                regs[r] = regs[r] & value(p[2], regs)
            }
            "xor" => {
                let r = ri(p[1])
                regs[r] = regs[r] ^ value(p[2], regs)
            }
            "print" => { print(regs[ri(p[1])]) }
            "hex" => { print(hex16(regs[ri(p[1])])) }
            _ => { }
        }
    }
    print(f"errors: {errs}")
}
```