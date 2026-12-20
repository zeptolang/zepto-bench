```zepto
# Checked register machine: exact arithmetic on big integers,
# then the overflow mode decides what is stored.

let MAXB: big = big(9223372036854775807)
let MINB: big = big(-9223372036854775807) - 1
let TWO64: big = 18446744073709551616
let MAXI: int = 9223372036854775807
let MINI: int = -9223372036854775807 - 1

fn ridx(t: str) -> int {
    return ord(t) - 97
}

fn val(regs: [int], t: str) -> big {
    if ord(t[0]) >= 97 {
        return big(regs[ord(t) - 97])
    }
    return big(int(t))
}

# Stores an exact result into register idx according to the mode.
# Returns 1 if an error line was printed, 0 otherwise.
fn store(regs: [int], idx: int, exact: big, ln: int, mode: str) -> int {
    if exact > MAXB or exact < MINB {
        if mode == "trap" {
            print(f"line {ln}: overflow")
            return 1
        }
        if mode == "wrap" {
            regs[idx] = wrap64(exact)
            return 0
        }
        if exact > MAXB {
            regs[idx] = MAXI
        } else {
            regs[idx] = MINI
        }
        return 0
    }
    regs[idx] = int(exact)
    return 0
}

fn main() {
    let regs: [int] = [0] * 26
    let mode = "trap"
    let errs = 0
    let ln = 0
    for line in read_lines() {
        ln += 1
        let p = line.split()
        if len(p) == 0 {
            continue
        }
        let cmd = p[0]
        if cmd == "mode" {
            mode = p[1]
        } elif cmd == "set" {
            regs[ridx(p[1])] = int(val(regs, p[2]))
        } elif cmd == "add" {
            errs += store(regs, ridx(p[1]), val(regs, p[1]) + val(regs, p[2]), ln, mode)
        } elif cmd == "sub" {
            errs += store(regs, ridx(p[1]), val(regs, p[1]) - val(regs, p[2]), ln, mode)
        } elif cmd == "mul" {
            errs += store(regs, ridx(p[1]), val(regs, p[1]) * val(regs, p[2]), ln, mode)
        } elif cmd == "div" {
            let a = val(regs, p[1])
            let b = val(regs, p[2])
            if b == 0 {
                print(f"line {ln}: division by zero")
                errs += 1
            } else {
                errs += store(regs, ridx(p[1]), trunc_div(a, b), ln, mode)
            }
        } elif cmd == "rem" {
            let a = val(regs, p[1])
            let b = val(regs, p[2])
            if b == 0 {
                print(f"line {ln}: division by zero")
                errs += 1
            } else {
                regs[ridx(p[1])] = int(trunc_mod(a, b))
            }
        } elif cmd == "neg" {
            errs += store(regs, ridx(p[1]), -val(regs, p[1]), ln, mode)
        } elif cmd == "shl" {
            let a = val(regs, p[1])
            let k = int(p[2])
            regs[ridx(p[1])] = wrap64(a << k)
        } elif cmd == "shr" {
            let a = val(regs, p[1])
            let k = int(p[2])
            regs[ridx(p[1])] = wrap64(a >> k)
        } elif cmd == "and" {
            regs[ridx(p[1])] = wrap64(val(regs, p[1]) & val(regs, p[2]))
        } elif cmd == "xor" {
            regs[ridx(p[1])] = wrap64(val(regs, p[1]) ^ val(regs, p[2]))
        } elif cmd == "print" {
            print(regs[ridx(p[1])])
        } elif cmd == "hex" {
            let u = val(regs, p[1])
            if u < 0 {
                u = u + TWO64
            }
            print(f"{u:016x}")
        }
    }
    print(f"errors: {errs}")
}
```