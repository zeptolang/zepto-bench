```zepto
# Checked registers: 26 int64 registers with trap, wrap and sat overflow modes.

fn wrap_or(e: big, mode: str) -> int? {
    let hi: big = 9223372036854775807
    let lo: big = -9223372036854775807 - 1
    if e >= lo and e <= hi {
        return wrap64(e)
    }
    if mode == "trap" {
        return none
    }
    if mode == "wrap" {
        return wrap64(e)
    }
    if e > hi {
        return 9223372036854775807
    }
    return -9223372036854775807 - 1
}

fn hexs(a: int) -> str {
    let digits = "0123456789abcdef"
    let x = a
    let out = ""
    for i in range(16) {
        let d = x % 16
        x = x // 16
        out = digits[d:d + 1] + out
    }
    return out
}

fn shl64(a: int, k: int) -> int {
    let t: big = a
    for i in range(k) {
        t = t * 2
    }
    return wrap64(t)
}

fn shr64(a: int, k: int) -> int {
    let x = a
    for i in range(k) {
        x = x // 2
    }
    return x
}

fn val(regs: [int], tok: str) -> int {
    if ord(tok[0]) >= 97 {
        return regs[ord(tok) - 97]
    }
    return int(tok)
}

fn main() {
    let regs: [int] = []
    for i in range(26) {
        regs.append(0)
    }
    let mode = "trap"
    let errs = 0
    for i, line in enumerate(read_lines()) {
        let ln = i + 1
        if line.strip() == "" {
            continue
        }
        let p = line.split(" ")
        let op = p[0]
        if op == "mode" {
            mode = p[1]
        } else if op == "set" {
            let r = ord(p[1]) - 97
            regs[r] = val(regs, p[2])
        } else if op == "add" or op == "sub" or op == "mul" {
            let r = ord(p[1]) - 97
            let a = regs[r]
            let b = val(regs, p[2])
            let ea: big = a
            let eb: big = b
            let e: big = 0
            if op == "add" {
                e = ea + eb
            } else if op == "sub" {
                e = ea - eb
            } else {
                e = ea * eb
            }
            let res = wrap_or(e, mode)
            if res == none {
                print(f"line {ln}: overflow")
                errs += 1
            } else {
                regs[r] = res!
            }
        } else if op == "div" or op == "rem" {
            let r = ord(p[1]) - 97
            let a = regs[r]
            let b = val(regs, p[2])
            if b == 0 {
                print(f"line {ln}: division by zero")
                errs += 1
            } else if op == "rem" {
                if b == -1 {
                    regs[r] = 0
                } else {
                    regs[r] = trunc_mod(a, b)
                }
            } else {
                let e: big = 0
                if a == -9223372036854775807 - 1 and b == -1 {
                    let hi: big = 9223372036854775807
                    e = hi + 1
                } else {
                    let q = trunc_div(a, b)
                    e = q
                }
                let res = wrap_or(e, mode)
                if res == none {
                    print(f"line {ln}: overflow")
                    errs += 1
                } else {
                    regs[r] = res!
                }
            }
        } else if op == "neg" {
            let r = ord(p[1]) - 97
            let a = regs[r]
            let ea: big = a
            let e: big = 0
            e = e - ea
            let res = wrap_or(e, mode)
            if res == none {
                print(f"line {ln}: overflow")
                errs += 1
            } else {
                regs[r] = res!
            }
        } else if op == "shl" {
            let r = ord(p[1]) - 97
            let k = int(p[2])
            regs[r] = shl64(regs[r], k)
        } else if op == "shr" {
            let r = ord(p[1]) - 97
            let k = int(p[2])
            regs[r] = shr64(regs[r], k)
        } else if op == "and" {
            let r = ord(p[1]) - 97
            let b = val(regs, p[2])
            regs[r] = regs[r] & b
        } else if op == "xor" {
            let r = ord(p[1]) - 97
            let b = val(regs, p[2])
            regs[r] = regs[r] ^ b
        } else if op == "print" {
            let r = ord(p[1]) - 97
            print(regs[r])
        } else if op == "hex" {
            let r = ord(p[1]) - 97
            print(hexs(regs[r]))
        }
    }
    print(f"errors: {errs}")
}
```