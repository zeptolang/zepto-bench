```zepto
# Checked registers: 64-bit register machine with trap, wrap and sat overflow modes.

fn minv() -> int {
    return -9223372036854775807 - 1
}

fn maxv() -> int {
    return 9223372036854775807
}

fn hi_b() -> big {
    return big(9223372036854775807)
}

fn lo_b() -> big {
    return big(-9223372036854775807) - big(1)
}

# Value of an operand: a decimal integer literal or a register (default 0).
fn val(regs: {str: int}, tok: str) -> int {
    return parse_int(tok) ?? regs.get(tok, 0)
}

# Apply overflow policy to an exact result. none means trap overflow.
fn clamp(e: big, mode: str) -> int? {
    if e > hi_b() or e < lo_b() {
        if mode == "trap" {
            return none
        }
        if mode == "wrap" {
            return wrap64(e)
        }
        if e > hi_b() {
            return maxv()
        }
        return minv()
    }
    return wrap64(e)
}

# Left shift of the 64-bit pattern, dropping bits that leave the word.
fn shl_val(a: int, k: int) -> int {
    let p = big(1)
    for i in range(k) {
        p = p * big(2)
    }
    return wrap64(big(a) * p)
}

# Arithmetic right shift (floor division by 2^k).
fn shr_val(a: int, k: int) -> int {
    let p = big(1)
    for i in range(k) {
        p = p * big(2)
    }
    return wrap64(big(a) // p)
}

# 16 lowercase hex digits of the 64-bit pattern.
fn hexs(a: int) -> str {
    let d = "0123456789abcdef"
    let s = ""
    for i in range(16) {
        let n = (a >> (60 - 4 * i)) & 15
        s = s + d[n]
    }
    return s
}

fn main() {
    let regs: {str: int} = {}
    let mode = "trap"
    let errors = 0
    for i, line in enumerate(read_lines()) {
        let ln = i + 1
        let p = line.split(" ")
        let cmd = p[0]
        if cmd == "mode" {
            mode = p[1]
        } elif cmd == "set" {
            regs[p[1]] = val(regs, p[2])
        } elif cmd == "add" or cmd == "sub" or cmd == "mul" {
            let a = big(regs.get(p[1], 0))
            let b = big(val(regs, p[2]))
            let e = big(0)
            if cmd == "add" {
                e = a + b
            } elif cmd == "sub" {
                e = a - b
            } else {
                e = a * b
            }
            let res = clamp(e, mode)
            if res != none {
                regs[p[1]] = res!
            } else {
                print(f"line {ln}: overflow")
                errors += 1
            }
        } elif cmd == "div" {
            let d = val(regs, p[2])
            if d == 0 {
                print(f"line {ln}: division by zero")
                errors += 1
            } else {
                let a = regs.get(p[1], 0)
                let e = big(0)
                if a == minv() and d == -1 {
                    e = hi_b() + big(1)
                } else {
                    e = big(trunc_div(a, d))
                }
                let res = clamp(e, mode)
                if res != none {
                    regs[p[1]] = res!
                } else {
                    print(f"line {ln}: overflow")
                    errors += 1
                }
            }
        } elif cmd == "rem" {
            let d = val(regs, p[2])
            if d == 0 {
                print(f"line {ln}: division by zero")
                errors += 1
            } else {
                let a = regs.get(p[1], 0)
                if d == -1 {
                    regs[p[1]] = 0
                } else {
                    regs[p[1]] = trunc_mod(a, d)
                }
            }
        } elif cmd == "neg" {
            let a = big(regs.get(p[1], 0))
            let e = big(0) - a
            let res = clamp(e, mode)
            if res != none {
                regs[p[1]] = res!
            } else {
                print(f"line {ln}: overflow")
                errors += 1
            }
        } elif cmd == "shl" {
            let k = int(p[2])
            regs[p[1]] = shl_val(regs.get(p[1], 0), k)
        } elif cmd == "shr" {
            let k = int(p[2])
            regs[p[1]] = shr_val(regs.get(p[1], 0), k)
        } elif cmd == "and" {
            let v = regs.get(p[1], 0) & val(regs, p[2])
            regs[p[1]] = v
        } elif cmd == "xor" {
            let v = regs.get(p[1], 0) ^ val(regs, p[2])
            regs[p[1]] = v
        } elif cmd == "print" {
            print(regs.get(p[1], 0))
        } elif cmd == "hex" {
            print(hexs(regs.get(p[1], 0)))
        }
    }
    print(f"errors: {errors}")
}
```