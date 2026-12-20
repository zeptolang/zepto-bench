```zepto
# Checked registers: 26 registers holding 64-bit values, with trap, wrap and sat overflow modes.
# All register values are kept as big integers and range-checked explicitly.

let regs: [big] = []
let mode = "trap"
let errors = 0
let HI = big(9223372036854775807)
let LO = big(-9223372036854775807) - big(1)

fn ri(tok: str) -> int {
    return ord(tok) - 97
}

fn val(tok: str) -> big {
    if tok.isalpha() {
        return regs[ri(tok)]
    }
    return big(int(tok))
}

fn assign(idx: int, v: big, ln: int) {
    if v >= LO and v <= HI {
        regs[idx] = v
    } elif mode == "wrap" {
        regs[idx] = big(wrap64(v))
    } elif mode == "sat" {
        if v > HI { regs[idx] = HI } else { regs[idx] = LO }
    } else {
        print(f"line {ln}: overflow")
        errors += 1
    }
}

fn div_zero(ln: int) {
    print(f"line {ln}: division by zero")
    errors += 1
}

fn main() {
    for i in range(26) {
        regs.append(big(0))
    }
    let ln = 0
    for line in read_lines() {
        ln += 1
        let p = line.split()
        if len(p) == 0 { continue }
        let cmd = p[0]
        if cmd == "mode" {
            mode = p[1]
        } elif cmd == "set" {
            let i = ri(p[1])
            assign(i, val(p[2]), ln)
        } elif cmd == "add" {
            let i = ri(p[1])
            assign(i, regs[i] + val(p[2]), ln)
        } elif cmd == "sub" {
            let i = ri(p[1])
            assign(i, regs[i] - val(p[2]), ln)
        } elif cmd == "mul" {
            let i = ri(p[1])
            assign(i, regs[i] * val(p[2]), ln)
        } elif cmd == "div" {
            let i = ri(p[1])
            let b = val(p[2])
            if b == big(0) {
                div_zero(ln)
            } else {
                let q = trunc_div(regs[i], b)
                assign(i, q, ln)
            }
        } elif cmd == "rem" {
            let i = ri(p[1])
            let b = val(p[2])
            if b == big(0) {
                div_zero(ln)
            } else {
                let r = trunc_mod(regs[i], b)
                assign(i, r, ln)
            }
        } elif cmd == "neg" {
            let i = ri(p[1])
            assign(i, -regs[i], ln)
        } elif cmd == "shl" {
            let i = ri(p[1])
            let k = int(p[2])
            regs[i] = big(wrap64(regs[i] << k))
        } elif cmd == "shr" {
            let i = ri(p[1])
            let k = int(p[2])
            regs[i] = regs[i] >> k
        } elif cmd == "and" {
            let i = ri(p[1])
            regs[i] = regs[i] & val(p[2])
        } elif cmd == "xor" {
            let i = ri(p[1])
            regs[i] = regs[i] ^ val(p[2])
        } elif cmd == "print" {
            let i = ri(p[1])
            print(regs[i])
        } elif cmd == "hex" {
            let i = ri(p[1])
            let m = big(1) << 64
            let u = regs[i] % m
            print(f"{u:016x}")
        }
    }
    print(f"errors: {errors}")
}
```