This is a single-file Zepto program. It keeps each register as a 64-bit `int`, does the exact arithmetic in `big`, and then applies the trap, wrap or saturate rule. I haven't compiled it, so a few built-ins I'm less sure of (such as `big(int)` and `int(big)`) are used in the most conservative way I could find.

```zepto
# Checked register machine simulation.

fn pow2(k: int) -> big {
    let p = big(1)
    for i in range(k) {
        p = p * big(2)
    }
    return p
}

fn ri(s: str) -> int {
    return ord(s) - 97
}

fn operand(regs: [int], s: str) -> big {
    if s[0] >= "a" and s[0] <= "z" {
        return big(regs[ord(s) - 97])
    }
    return big(int(s))
}

# Truncated division of big integers.
fn tdiv(a: big, b: big) -> big {
    let zero = big(0)
    let sa = a < zero
    let sb = b < zero
    let aa = a
    let bb = b
    if sa {
        aa = zero - a
    }
    if sb {
        bb = zero - b
    }
    let q = aa // bb
    if sa != sb {
        q = zero - q
    }
    return q
}

# Turn an exact result into a stored value, or none on trap overflow.
fn resolve(e: big, mode: str) -> int? {
    let mx = big(9223372036854775807)
    let mn = zero_big() - mx - big(1)
    if e >= mn and e <= mx {
        return int(e)
    }
    if mode == "trap" {
        return none
    }
    if mode == "sat" {
        if e > mx {
            return 9223372036854775807
        }
        return -9223372036854775807 - 1
    }
    let t = pow2(64)
    let h = pow2(63)
    let w = (e + h) % t - h
    return int(w)
}

fn zero_big() -> big {
    return big(0)
}

fn hexstr(v: int) -> str {
    let digits = "0123456789abcdef"
    let u = big(v)
    if v < 0 {
        u = u + pow2(64)
    }
    let out = ""
    for i in range(16) {
        let d = int(u % big(16))
        out = digits[d] + out
        u = u // big(16)
    }
    return out
}

fn main() {
    let regs: [int] = [0] * 26
    let mode = "trap"
    let errs = 0
    let lines = read_lines()
    let n = 0
    let zero = big(0)
    for line in lines {
        n += 1
        let parts = line.split()
        if len(parts) == 0 {
            continue
        }
        let op = parts[0]
        if op == "mode" {
            mode = parts[1]
        } elif op == "print" {
            print(regs[ri(parts[1])])
        } elif op == "hex" {
            print(hexstr(regs[ri(parts[1])]))
        } elif op == "set" {
            let r = ri(parts[1])
            let b = operand(regs, parts[2])
            regs[r] = int(b)
        } elif op == "add" or op == "sub" or op == "mul" {
            let r = ri(parts[1])
            let a = big(regs[r])
            let b = operand(regs, parts[2])
            let e = a + b
            if op == "sub" {
                e = a - b
            } elif op == "mul" {
                e = a * b
            }
            let v = resolve(e, mode)
            if v == none {
                print(f"line {n}: overflow")
                errs += 1
            } else {
                regs[r] = v!
            }
        } elif op == "div" or op == "rem" {
            let r = ri(parts[1])
            let a = big(regs[r])
            let b = operand(regs, parts[2])
            if b == zero {
                print(f"line {n}: division by zero")
                errs += 1
            } else {
                let q = tdiv(a, b)
                if op == "div" {
                    let v = resolve(q, mode)
                    if v == none {
                        print(f"line {n}: overflow")
                        errs += 1
                    } else {
                        regs[r] = v!
                    }
                } else {
                    let m = a - b * q
                    regs[r] = int(m)
                }
            }
        } elif op == "neg" {
            let r = ri(parts[1])
            let e = zero - big(regs[r])
            let v = resolve(e, mode)
            if v == none {
                print(f"line {n}: overflow")
                errs += 1
            } else {
                regs[r] = v!
            }
        } elif op == "shl" {
            let r = ri(parts[1])
            let k = int(parts[2])
            let u = big(regs[r])
            let t = pow2(64)
            let h = pow2(63)
            let x = (u * pow2(k)) % t
            if x >= h {
                x = x - t
            }
            regs[r] = int(x)
        } elif op == "shr" {
            let r = ri(parts[1])
            let k = int(parts[2])
            let u = big(regs[r])
            let x = u // pow2(k)
            regs[r] = int(x)
        } elif op == "and" {
            let r = ri(parts[1])
            let b = int(operand(regs, parts[2]))
            regs[r] = regs[r] & b
        } elif op == "xor" {
            let r = ri(parts[1])
            let b = int(operand(regs, parts[2]))
            regs[r] = regs[r] ^ b
        }
    }
    print(f"errors: {errs}")
}
```