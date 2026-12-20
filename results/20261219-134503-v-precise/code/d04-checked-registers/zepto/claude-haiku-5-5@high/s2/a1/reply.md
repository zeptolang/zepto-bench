```zepto
let regs: [int] = [0] * 26
let mode = "trap"
let errors = 0
let LO = big(-9223372036854775807) - big(1)
let HI = big(9223372036854775807)
let TWO64 = big(18446744073709551616)

fn reg(name: str) -> int {
    return ord(name) - ord("a")
}

fn val(tok: str) -> big {
    if tok.isalpha() {
        return big(regs[reg(tok)])
    }
    return big(int(tok))
}

fn ival(tok: str) -> int {
    if tok.isalpha() {
        return regs[reg(tok)]
    }
    return int(tok)
}

fn put(i: int, res: big, lineno: int) {
    if res >= LO and res <= HI {
        regs[i] = int(res)
        return
    }
    if mode == "trap" {
        print(f"line {lineno}: overflow")
        errors += 1
    } elif mode == "wrap" {
        regs[i] = wrap64(res)
    } elif res > HI {
        regs[i] = int(HI)
    } else {
        regs[i] = int(LO)
    }
}

fn div_zero(lineno: int) {
    print(f"line {lineno}: division by zero")
    errors += 1
}

fn main() {
    for n, line in enumerate(read_lines()) {
        let lineno = n + 1
        let p = line.split(" ")
        let cmd = p[0]
        if cmd == "mode" {
            mode = p[1]
        } elif cmd == "set" {
            put(reg(p[1]), val(p[2]), lineno)
        } elif cmd == "add" {
            put(reg(p[1]), val(p[1]) + val(p[2]), lineno)
        } elif cmd == "sub" {
            put(reg(p[1]), val(p[1]) - val(p[2]), lineno)
        } elif cmd == "mul" {
            put(reg(p[1]), val(p[1]) * val(p[2]), lineno)
        } elif cmd == "div" {
            let b = val(p[2])
            if b == big(0) {
                div_zero(lineno)
            } else {
                put(reg(p[1]), trunc_div(val(p[1]), b), lineno)
            }
        } elif cmd == "rem" {
            let b = val(p[2])
            if b == big(0) {
                div_zero(lineno)
            } else {
                put(reg(p[1]), trunc_mod(val(p[1]), b), lineno)
            }
        } elif cmd == "neg" {
            put(reg(p[1]), -val(p[1]), lineno)
        } elif cmd == "shl" {
            let i = reg(p[1])
            let k = int(p[2])
            let m = (val(p[1]) << k) % TWO64
            regs[i] = wrap64(m)
        } elif cmd == "shr" {
            let i = reg(p[1])
            let k = int(p[2])
            regs[i] = int(val(p[1]) >> k)
        } elif cmd == "and" {
            let i = reg(p[1])
            regs[i] = regs[i] & ival(p[2])
        } elif cmd == "xor" {
            let i = reg(p[1])
            regs[i] = regs[i] ^ ival(p[2])
        } elif cmd == "print" {
            print(regs[reg(p[1])])
        } elif cmd == "hex" {
            let u = val(p[1])
            if u < big(0) {
                u = u + TWO64
            }
            print(f"{u:016x}")
        }
    }
    print(f"errors: {errors}")
}
```