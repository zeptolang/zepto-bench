```zepto
# Checked register machine: 26 signed 64-bit registers with trap/wrap/sat overflow modes.

let BMAX: big = big(9223372036854775807)
let BMIN: big = big(-9223372036854775807) - 1
let MAXI: int = 9223372036854775807
let MINI: int = -9223372036854775807 - 1

fn ri(tok: str) -> int {
    return ord(tok) - 97
}

fn val(tok: str, regs: [int]) -> int {
    if tok.isalpha() {
        return regs[ord(tok) - 97]
    }
    return int(tok)
}

fn finish(regs: [int], r: int, exact: big, mode: str, ln: int, errs: [int]) {
    if exact >= BMIN and exact <= BMAX {
        regs[r] = int(exact)
    } elif mode == "trap" {
        print(f"line {ln}: overflow")
        errs[0] += 1
    } elif mode == "wrap" {
        regs[r] = wrap64(exact)
    } else {
        if exact > BMAX {
            regs[r] = MAXI
        } else {
            regs[r] = MINI
        }
    }
}

fn zerr(ln: int, errs: [int]) {
    print(f"line {ln}: division by zero")
    errs[0] += 1
}

fn hexs(v: int) -> str {
    let digits = "0123456789abcdef"
    let s = ""
    for i in range(16) {
        let d = (v >> (60 - 4 * i)) & 15
        s += digits[d]
    }
    return s
}

fn main() {
    let regs = [0] * 26
    let errs = [0]
    let mode = "trap"
    let ln = 0
    for line in read_lines() {
        ln += 1
        let t = line.split()
        if len(t) == 0 {
            continue
        }
        let op = t[0]
        if op == "mode" {
            mode = t[1]
        } elif op == "set" {
            let a = ri(t[1])
            regs[a] = val(t[2], regs)
        } elif op == "add" {
            let a = ri(t[1])
            let x = val(t[2], regs)
            finish(regs, a, big(regs[a]) + big(x), mode, ln, errs)
        } elif op == "sub" {
            let a = ri(t[1])
            let x = val(t[2], regs)
            finish(regs, a, big(regs[a]) - big(x), mode, ln, errs)
        } elif op == "mul" {
            let a = ri(t[1])
            let x = val(t[2], regs)
            finish(regs, a, big(regs[a]) * big(x), mode, ln, errs)
        } elif op == "div" {
            let a = ri(t[1])
            let x = val(t[2], regs)
            if x == 0 {
                zerr(ln, errs)
            } else {
                finish(regs, a, trunc_div(big(regs[a]), big(x)), mode, ln, errs)
            }
        } elif op == "rem" {
            let a = ri(t[1])
            let x = val(t[2], regs)
            if x == 0 {
                zerr(ln, errs)
            } else {
                regs[a] = int(trunc_mod(big(regs[a]), big(x)))
            }
        } elif op == "neg" {
            let a = ri(t[1])
            finish(regs, a, -big(regs[a]), mode, ln, errs)
        } elif op == "shl" {
            let a = ri(t[1])
            let k = int(t[2])
            regs[a] = wrap64(big(regs[a]) << k)
        } elif op == "shr" {
            let a = ri(t[1])
            let k = int(t[2])
            regs[a] = int(big(regs[a]) >> k)
        } elif op == "and" {
            let a = ri(t[1])
            let x = val(t[2], regs)
            regs[a] = regs[a] & x
        } elif op == "xor" {
            let a = ri(t[1])
            let x = val(t[2], regs)
            regs[a] = regs[a] ^ x
        } elif op == "print" {
            let a = ri(t[1])
            print(regs[a])
        } elif op == "hex" {
            let a = ri(t[1])
            print(hexs(regs[a]))
        }
    }
    print(f"errors: {errs[0]}")
}
```