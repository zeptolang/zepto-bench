This simulator computes each arithmetic result exactly in `big`, then applies the current mode to decide what to store. Other than `main.zepto`, I haven't compiled or run it.

```zepto
let MAXB = big(9223372036854775807)
let MINB = -MAXB - 1
let regs: [int] = []
let md = "trap"
let errors = 0

fn reg_of(t: str) -> int {
    return ord(t[0]) - 97
}

fn val(t: str) -> int {
    let c = ord(t[0])
    if c >= 97 {
        return regs[c - 97]
    }
    return int(t)
}

fn store(idx: int, exact: big, ln: int) {
    if exact > MAXB or exact < MINB {
        if md == "trap" {
            print(f"line {ln}: overflow")
            errors += 1
        } elif md == "wrap" {
            regs[idx] = wrap64(exact)
        } else {
            if exact > MAXB {
                regs[idx] = int(MAXB)
            } else {
                regs[idx] = int(MINB)
            }
        }
    } else {
        regs[idx] = int(exact)
    }
}

fn main() {
    for _ in range(26) {
        regs.append(0)
    }
    let lines = read_lines()
    for i, line in enumerate(lines) {
        let ln = i + 1
        let p = line.split(" ")
        let cmd = p[0]
        if cmd == "mode" {
            md = p[1]
        } elif cmd == "set" {
            regs[reg_of(p[1])] = val(p[2])
        } elif cmd == "add" {
            store(reg_of(p[1]), big(val(p[1])) + big(val(p[2])), ln)
        } elif cmd == "sub" {
            store(reg_of(p[1]), big(val(p[1])) - big(val(p[2])), ln)
        } elif cmd == "mul" {
            store(reg_of(p[1]), big(val(p[1])) * big(val(p[2])), ln)
        } elif cmd == "div" {
            let d = val(p[2])
            if d == 0 {
                print(f"line {ln}: division by zero")
                errors += 1
            } else {
                store(reg_of(p[1]), trunc_div(big(val(p[1])), big(d)), ln)
            }
        } elif cmd == "rem" {
            let d = val(p[2])
            if d == 0 {
                print(f"line {ln}: division by zero")
                errors += 1
            } else {
                regs[reg_of(p[1])] = int(trunc_mod(big(val(p[1])), big(d)))
            }
        } elif cmd == "neg" {
            store(reg_of(p[1]), -big(val(p[1])), ln)
        } elif cmd == "shl" {
            let k = int(p[2])
            regs[reg_of(p[1])] = wrap64(big(val(p[1])) << k)
        } elif cmd == "shr" {
            let k = int(p[2])
            regs[reg_of(p[1])] = int(big(val(p[1])) >> k)
        } elif cmd == "and" {
            regs[reg_of(p[1])] = val(p[1]) & val(p[2])
        } elif cmd == "xor" {
            regs[reg_of(p[1])] = val(p[1]) ^ val(p[2])
        } elif cmd == "print" {
            print(val(p[1]))
        } elif cmd == "hex" {
            let u = big(val(p[1])) % (big(1) << 64)
            print(f"{u:016x}")
        }
    }
    print(f"errors: {errors}")
}
```