This simulator does each arithmetic step in `big` and then checks the result against the 64-bit range. Depending on the mode, it either keeps the old value and reports overflow, wraps the result modulo 2^64, or saturates it. I haven't compiled it, so it relies on the sheet's `big`, `wrap64`, `trunc_div`, `trunc_mod` and `:016x` formatting behaving as documented.

```zepto
struct Machine {
    regs: [int] = []
    mode: str = "trap"
    errors: int = 0
}

let MAXI: int = 9223372036854775807
let MINI: int = -9223372036854775807 - 1

fn value(m: Machine, t: str) -> int {
    let c = ord(t[0])
    if c == 45 or (c >= 48 and c <= 57) {
        return int(t)
    }
    return m.regs[c - 97]
}

fn store(m: Machine, idx: int, r: big, lineno: int) {
    let hi = big(MAXI)
    let lo = big(MINI)
    if r >= lo and r <= hi {
        m.regs[idx] = int(r)
    } else if m.mode == "wrap" {
        m.regs[idx] = wrap64(r)
    } else if m.mode == "sat" {
        if r > hi {
            m.regs[idx] = MAXI
        } else {
            m.regs[idx] = MINI
        }
    } else {
        print(f"line {lineno}: overflow")
        m.errors += 1
    }
}

fn main() {
    let m = Machine()
    for i in range(26) {
        m.regs.append(0)
    }
    let lineno = 0
    for line in read_lines() {
        lineno += 1
        let p = line.split(" ")
        let op = p[0]
        if op == "mode" {
            m.mode = p[1]
        } else if op == "set" {
            let v = value(m, p[2])
            m.regs[ord(p[1]) - 97] = v
        } else if op == "add" {
            let idx = ord(p[1]) - 97
            let a = big(m.regs[idx])
            let b = big(value(m, p[2]))
            store(m, idx, a + b, lineno)
        } else if op == "sub" {
            let idx = ord(p[1]) - 97
            let a = big(m.regs[idx])
            let b = big(value(m, p[2]))
            store(m, idx, a - b, lineno)
        } else if op == "mul" {
            let idx = ord(p[1]) - 97
            let a = big(m.regs[idx])
            let b = big(value(m, p[2]))
            store(m, idx, a * b, lineno)
        } else if op == "div" {
            let idx = ord(p[1]) - 97
            let bi = value(m, p[2])
            if bi == 0 {
                print(f"line {lineno}: division by zero")
                m.errors += 1
            } else {
                let a = big(m.regs[idx])
                store(m, idx, trunc_div(a, big(bi)), lineno)
            }
        } else if op == "rem" {
            let idx = ord(p[1]) - 97
            let bi = value(m, p[2])
            if bi == 0 {
                print(f"line {lineno}: division by zero")
                m.errors += 1
            } else {
                let a = big(m.regs[idx])
                store(m, idx, trunc_mod(a, big(bi)), lineno)
            }
        } else if op == "neg" {
            let idx = ord(p[1]) - 97
            let a = big(m.regs[idx])
            store(m, idx, -a, lineno)
        } else if op == "shl" {
            let idx = ord(p[1]) - 97
            let k = int(p[2])
            let u = (big(m.regs[idx]) << k)
            m.regs[idx] = wrap64(u)
        } else if op == "shr" {
            let idx = ord(p[1]) - 97
            let k = int(p[2])
            m.regs[idx] = m.regs[idx] >> k
        } else if op == "and" {
            let idx = ord(p[1]) - 97
            let v = value(m, p[2])
            m.regs[idx] = m.regs[idx] & v
        } else if op == "xor" {
            let idx = ord(p[1]) - 97
            let v = value(m, p[2])
            m.regs[idx] = m.regs[idx] ^ v
        } else if op == "print" {
            let idx = ord(p[1]) - 97
            print(m.regs[idx])
        } else if op == "hex" {
            let idx = ord(p[1]) - 97
            let u = (big(m.regs[idx]) % (big(1) << 64))
            print(f"{u:016x}")
        }
    }
    print(f"errors: {m.errors}")
}
```