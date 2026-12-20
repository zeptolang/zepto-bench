```zepto
# Checked register machine: 26 signed 64-bit registers with trap, wrap and sat overflow modes.

fn idx(s: str) -> int {
    return ord(s) - 97
}

fn val(s: str, regs: [int]) -> int {
    if s.isalpha() {
        return regs[ord(s) - 97]
    }
    return int(s)
}

# Reduce any big value modulo 2^64 into the signed 64-bit range.
fn wrapb(b: big) -> int {
    let m = big(1) << 64
    let h = big(1) << 63
    let u = b % m
    if u >= h {
        u = u - m
    }
    return int(u)
}

# Decide the result of an exact value b according to the mode.
# Returns none when the mode is trap and the value overflows.
fn finish(b: big, mode: str) -> int? {
    let hi = big(9223372036854775807)
    let lo = big(-9223372036854775807) - big(1)
    if b >= lo and b <= hi {
        return int(b)
    }
    if mode == "wrap" {
        return wrapb(b)
    }
    if mode == "sat" {
        if b > hi {
            return 9223372036854775807
        }
        return -9223372036854775807 - 1
    }
    return none
}

fn compute(op: str, a: int, x: int) -> big {
    let ba = big(a)
    let bx = big(x)
    if op == "add" {
        return ba + bx
    }
    if op == "sub" {
        return ba - bx
    }
    if op == "mul" {
        return ba * bx
    }
    if op == "div" {
        return trunc_div(ba, bx)
    }
    return big(0) - ba
}

fn hexstr(v: int) -> str {
    let u = big(v)
    if u < big(0) {
        u = u + (big(1) << 64)
    }
    return f"{u:016x}"
}

fn main() {
    let regs: [int] = [0] * 26
    let mode = "trap"
    let errs = 0
    let lineno = 0
    for line in read_lines() {
        lineno += 1
        if line.strip() == "" {
            continue
        }
        let p = line.split(" ")
        let cmd = p[0]
        if cmd == "mode" {
            mode = p[1]
        } elif cmd == "set" {
            let i = idx(p[1])
            regs[i] = val(p[2], regs)
        } elif cmd == "print" {
            print(regs[idx(p[1])])
        } elif cmd == "hex" {
            print(hexstr(regs[idx(p[1])]))
        } elif cmd == "shl" {
            let i = idx(p[1])
            let k = int(p[2])
            regs[i] = wrapb(big(regs[i]) << k)
        } elif cmd == "shr" {
            let i = idx(p[1])
            let k = int(p[2])
            regs[i] = int(big(regs[i]) // (big(1) << k))
        } elif cmd == "and" {
            let i = idx(p[1])
            let x = val(p[2], regs)
            regs[i] = regs[i] & x
        } elif cmd == "xor" {
            let i = idx(p[1])
            let x = val(p[2], regs)
            regs[i] = regs[i] ^ x
        } elif cmd == "rem" {
            let i = idx(p[1])
            let x = val(p[2], regs)
            if x == 0 {
                print(f"line {lineno}: division by zero")
                errs += 1
            } else {
                regs[i] = int(trunc_mod(big(regs[i]), big(x)))
            }
        } elif cmd == "add" or cmd == "sub" or cmd == "mul" or cmd == "div" or cmd == "neg" {
            let i = idx(p[1])
            let a = regs[i]
            let x = 0
            if cmd != "neg" {
                x = val(p[2], regs)
            }
            if cmd == "div" and x == 0 {
                print(f"line {lineno}: division by zero")
                errs += 1
            } else {
                let b = compute(cmd, a, x)
                let r = finish(b, mode)
                if r == none {
                    print(f"line {lineno}: overflow")
                    errs += 1
                } else {
                    regs[i] = r!
                }
            }
        }
    }
    print(f"errors: {errs}")
}
```