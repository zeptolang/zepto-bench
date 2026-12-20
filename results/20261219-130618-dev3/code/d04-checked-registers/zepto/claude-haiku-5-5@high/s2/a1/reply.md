```zepto
# Checked register machine: 26 signed 64-bit registers with trap, wrap and sat overflow modes.

let BMAX: big = big(9223372036854775807)
let BMIN: big = big(-9223372036854775807) - big(1)
let TWO64: big = 18446744073709551616
let MAXI: int = 9223372036854775807

fn ridx(s: str) -> int {
    return ord(s) - 97
}

# Parse a decimal literal exactly, using big arithmetic.
fn pbig(s: str) -> big {
    let neg = s[0] == "-"
    let start = 0
    if neg {
        start = 1
    }
    let v = big(0)
    for i in range(start, len(s)) {
        v = v * big(10) + big(ord(s[i]) - 48)
    }
    if neg {
        return -v
    }
    return v
}

# A register name (single letter) or a literal, as a big.
fn tobig(s: str, regs: [int]) -> big {
    if s.isalpha() {
        return big(regs[ridx(s)])
    }
    return pbig(s)
}

# Reduce an exact value modulo 2^64 into the signed range.
fn wrapbig(r: big) -> int {
    let m = r % TWO64
    if m > BMAX {
        m = m - TWO64
    }
    return int(m)
}

# Result of an overflow-checked operation: none means overflow in trap mode.
fn finish(r: big, mode: str) -> int? {
    if r >= BMIN and r <= BMAX {
        return int(r)
    }
    if mode == "wrap" {
        return wrapbig(r)
    }
    if mode == "sat" {
        if r > BMAX {
            return MAXI
        }
        return int(BMIN)
    }
    return none
}

# Store a checked result; returns 1 if an overflow line was printed, else 0.
fn apply(regs: [int], d: int, r: big, mode: str, lineno: int) -> int {
    let res = finish(r, mode)
    if res == none {
        print(f"line {lineno}: overflow")
        return 1
    }
    regs[d] = res!
    return 0
}

fn main() {
    let regs: [int] = []
    for i in range(26) {
        regs.append(0)
    }
    let mode = "trap"
    let errors = 0
    for n, line in enumerate(read_lines()) {
        if line == "" {
            continue
        }
        let lineno = n + 1
        let p = line.split(" ")
        let cmd = p[0]
        if cmd == "mode" {
            mode = p[1]
        } elif cmd == "set" {
            let d = ridx(p[1])
            regs[d] = int(tobig(p[2], regs))
        } elif cmd == "add" or cmd == "sub" or cmd == "mul" {
            let d = ridx(p[1])
            let a = big(regs[d])
            let b = tobig(p[2], regs)
            let r = big(0)
            if cmd == "add" {
                r = a + b
            } elif cmd == "sub" {
                r = a - b
            } else {
                r = a * b
            }
            errors += apply(regs, d, r, mode, lineno)
        } elif cmd == "div" {
            let d = ridx(p[1])
            let a = big(regs[d])
            let b = tobig(p[2], regs)
            if b == big(0) {
                print(f"line {lineno}: division by zero")
                errors += 1
            } else {
                errors += apply(regs, d, trunc_div(a, b), mode, lineno)
            }
        } elif cmd == "rem" {
            let d = ridx(p[1])
            let a = big(regs[d])
            let b = tobig(p[2], regs)
            if b == big(0) {
                print(f"line {lineno}: division by zero")
                errors += 1
            } else {
                regs[d] = int(trunc_mod(a, b))
            }
        } elif cmd == "neg" {
            let d = ridx(p[1])
            let a = big(regs[d])
            errors += apply(regs, d, -a, mode, lineno)
        } elif cmd == "shl" {
            let d = ridx(p[1])
            let a = big(regs[d])
            let k = int(p[2])
            regs[d] = wrapbig(a << k)
        } elif cmd == "shr" {
            let d = ridx(p[1])
            let a = big(regs[d])
            let k = int(p[2])
            regs[d] = int(a >> k)
        } elif cmd == "and" {
            let d = ridx(p[1])
            let y = int(tobig(p[2], regs))
            regs[d] = regs[d] & y
        } elif cmd == "xor" {
            let d = ridx(p[1])
            let y = int(tobig(p[2], regs))
            regs[d] = regs[d] ^ y
        } elif cmd == "print" {
            print(regs[ridx(p[1])])
        } elif cmd == "hex" {
            let u = big(regs[ridx(p[1])])
            if u < big(0) {
                u = u + TWO64
            }
            print(f"{u:016x}")
        }
    }
    print(f"errors: {errors}")
}
```