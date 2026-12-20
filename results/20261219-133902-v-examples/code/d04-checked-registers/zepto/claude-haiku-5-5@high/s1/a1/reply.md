```zepto
# Checked registers: exact results use big, then the mode decides overflow handling.
let MIN = -9223372036854775807 - 1
let MAX = 9223372036854775807

fn ri(tok: str) -> int {
    return ord(tok[0]) - 97
}

fn val(regs: [int], tok: str) -> int {
    if ord(tok[0]) >= 97 {
        return regs[ord(tok[0]) - 97]
    }
    return int(tok)
}

fn pow2(k: int) -> big {
    let p = big(1)
    for _ in range(k) {
        p = p * 2
    }
    return p
}

fn fit(ex: big, mode: str) -> int? {
    if ex >= MIN and ex <= MAX {
        return wrap64(ex)
    }
    if mode == "wrap" {
        return wrap64(ex)
    }
    if mode == "sat" {
        if ex > 0 {
            return MAX
        }
        return MIN
    }
    return none
}

fn settle(regs: [int], r: int, ex: big, mode: str) -> bool {
    let f = fit(ex, mode)
    if f == none {
        return false
    }
    regs[r] = f ?? 0
    return true
}

fn hexstr(v: int) -> str {
    let out = ""
    for i in range(16) {
        let d = (v >> (60 - 4 * i)) & 15
        out = out + "0123456789abcdef"[d]
    }
    return out
}

fn main() {
    let regs: [int] = []
    for _ in range(26) {
        regs.append(0)
    }
    let mode = "trap"
    let errors = 0
    let lineno = 0
    for line in read_lines() {
        lineno += 1
        let parts = line.strip().split(" ")
        let op = parts[0]
        match op {
            "mode" => {
                mode = parts[1]
            }
            "set" => {
                regs[ri(parts[1])] = val(regs, parts[2])
            }
            "add" => {
                let r = ri(parts[1])
                let ex = big(regs[r]) + big(val(regs, parts[2]))
                if not settle(regs, r, ex, mode) {
                    errors += 1
                    print(f"line {lineno}: overflow")
                }
            }
            "sub" => {
                let r = ri(parts[1])
                let ex = big(regs[r]) - big(val(regs, parts[2]))
                if not settle(regs, r, ex, mode) {
                    errors += 1
                    print(f"line {lineno}: overflow")
                }
            }
            "mul" => {
                let r = ri(parts[1])
                let ex = big(regs[r]) * big(val(regs, parts[2]))
                if not settle(regs, r, ex, mode) {
                    errors += 1
                    print(f"line {lineno}: overflow")
                }
            }
            "div" => {
                let r = ri(parts[1])
                let b = val(regs, parts[2])
                if b == 0 {
                    errors += 1
                    print(f"line {lineno}: division by zero")
                } else {
                    let a = regs[r]
                    let ex = big(0)
                    if a == MIN and b == -1 {
                        ex = big(MAX) + 1
                    } else {
                        ex = big(trunc_div(a, b))
                    }
                    if not settle(regs, r, ex, mode) {
                        errors += 1
                        print(f"line {lineno}: overflow")
                    }
                }
            }
            "rem" => {
                let r = ri(parts[1])
                let b = val(regs, parts[2])
                if b == 0 {
                    errors += 1
                    print(f"line {lineno}: division by zero")
                } else {
                    if b == -1 {
                        regs[r] = 0
                    } else {
                        regs[r] = trunc_mod(regs[r], b)
                    }
                }
            }
            "neg" => {
                let r = ri(parts[1])
                let ex = big(0) - big(regs[r])
                if not settle(regs, r, ex, mode) {
                    errors += 1
                    print(f"line {lineno}: overflow")
                }
            }
            "shl" => {
                let r = ri(parts[1])
                let k = int(parts[2])
                regs[r] = wrap64(big(regs[r]) * pow2(k))
            }
            "shr" => {
                let r = ri(parts[1])
                let k = int(parts[2])
                regs[r] = wrap64(big(regs[r]) // pow2(k))
            }
            "and" => {
                let r = ri(parts[1])
                regs[r] = regs[r] & val(regs, parts[2])
            }
            "xor" => {
                let r = ri(parts[1])
                regs[r] = regs[r] ^ val(regs, parts[2])
            }
            "print" => {
                print(regs[ri(parts[1])])
            }
            "hex" => {
                print(hexstr(regs[ri(parts[1])]))
            }
            _ => {
            }
        }
    }
    print(f"errors: {errors}")
}
```