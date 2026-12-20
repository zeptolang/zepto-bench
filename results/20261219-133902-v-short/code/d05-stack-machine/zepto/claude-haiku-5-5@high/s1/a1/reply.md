```zepto
struct Instr {
    line: int
    op: str
    arg: int
    lbl: str
}

fn maxv() -> int {
    return 9223372036854775807
}

fn minv() -> int {
    return -9223372036854775807 - 1
}

fn b2i(x: bool) -> int {
    if x {
        return 1
    }
    return 0
}

fn is_sep(c: str) -> bool {
    let k = ord(c)
    return k == 32 or k == 9 or k == 13
}

fn split_ws(s: str) -> [str] {
    let out: [str] = []
    let cur = ""
    for c in s {
        if is_sep(c) {
            if cur != "" {
                out.append(cur)
                cur = ""
            }
        } else {
            cur = cur + c
        }
    }
    if cur != "" {
        out.append(cur)
    }
    return out
}

fn is_digit(c: str) -> bool {
    let k = ord(c)
    return k >= 48 and k <= 57
}

fn digits_only(s: str) -> bool {
    if len(s) == 0 {
        return false
    }
    for c in s {
        if not is_digit(c) {
            return false
        }
    }
    return true
}

fn strip_zeros(s: str) -> str {
    let t = s
    while len(t) > 1 and t[0:1] == "0" {
        t = t[1:]
    }
    return t
}

# a and b are digit strings of equal length
fn digits_le(a: str, b: str) -> bool {
    for i in range(len(a)) {
        let x = ord(a[i:i+1])
        let y = ord(b[i:i+1])
        if x < y {
            return true
        }
        if x > y {
            return false
        }
    }
    return true
}

fn int_ok(s: str) -> bool {
    let body = s
    let neg = false
    if len(s) > 0 and s[0:1] == "-" {
        neg = true
        body = s[1:]
    }
    if not digits_only(body) {
        return false
    }
    let t = strip_zeros(body)
    if len(t) < 19 {
        return true
    }
    if len(t) > 19 {
        return false
    }
    if neg {
        return digits_le(t, "9223372036854775808")
    }
    return digits_le(t, "9223372036854775807")
}

fn int_val(s: str) -> int {
    let neg = len(s) > 0 and s[0:1] == "-"
    let body = s
    if neg {
        body = s[1:]
    }
    let v = 0
    for c in body {
        let d = ord(c) - 48
        if neg {
            v = v * 10 - d
        } else {
            v = v * 10 + d
        }
    }
    return v
}

fn cell_ok(s: str) -> bool {
    if not digits_only(s) {
        return false
    }
    let t = strip_zeros(s)
    if len(t) < 3 {
        return true
    }
    return len(t) == 3 and digits_le(t, "255")
}

fn valid_name(s: str) -> bool {
    if len(s) == 0 {
        return false
    }
    let at_start = true
    for c in s {
        let k = ord(c)
        let letter = (k >= 65 and k <= 90) or (k >= 97 and k <= 122)
        let digit = k >= 48 and k <= 57
        if at_start {
            if not (letter or k == 95) {
                return false
            }
            at_start = false
        } else {
            if not (letter or digit or k == 95) {
                return false
            }
        }
    }
    return true
}

fn one_arg(op: str) -> bool {
    return op in ["push", "load", "store", "jmp", "jz", "jnz", "call"]
}

fn known(op: str) -> bool {
    if one_arg(op) {
        return true
    }
    return op in ["pop", "dup", "swap", "over", "rot", "add", "sub", "mul", "div", "mod", "neg", "eq", "lt", "gt", "not", "depth", "loadi", "storei", "ret", "print", "emit", "read", "halt"]
}

fn need(op: str) -> int {
    if op == "rot" {
        return 3
    }
    if op in ["swap", "over", "add", "sub", "mul", "div", "mod", "eq", "lt", "gt", "storei"] {
        return 2
    }
    if op in ["pop", "dup", "neg", "not", "store", "loadi", "jz", "jnz", "print", "emit"] {
        return 1
    }
    return 0
}

# true when a * b fits in a signed 64-bit integer
fn mul_fits(a: int, b: int) -> bool {
    if a == 0 or b == 0 {
        return true
    }
    if a == -1 {
        return b != minv()
    }
    if b == -1 {
        return a != minv()
    }
    if a < 0 and b < 0 {
        if a == minv() or b == minv() {
            return false
        }
        return -b <= maxv() // (-a)
    }
    if a < 0 {
        return mul_fits(b, a)
    }
    if b < 0 {
        if b == minv() {
            return a == 1
        }
        let q = maxv() // a
        let r = maxv() % a
        let lim = q
        if r + 1 == a and q < maxv() {
            lim = q + 1
        }
        return -b <= lim
    }
    return b <= maxv() // a
}

# truncated division; caller guarantees b != 0 and not (MIN, -1)
fn tdiv(a: int, b: int) -> int {
    if b == -1 {
        return -a
    }
    let q = a // b
    if a % b != 0 and (a < 0) != (b < 0) {
        q = q + 1
    }
    return q
}

# truncated remainder; caller guarantees b != 0
fn tmod(a: int, b: int) -> int {
    if b == -1 {
        return 0
    }
    let r = a % b
    if r != 0 and (a < 0) != (b < 0) {
        r = r - b
    }
    return r
}

fn main() {
    let lines = read_lines()
    let sep = len(lines)
    for i in range(len(lines)) {
        if sep == len(lines) and lines[i] == "---" {
            sep = i
        }
    }

    let instrs: [Instr] = []
    let lineErr: [str] = []
    let target: {str: int} = {}
    for i in range(sep) {
        lineErr.append("")
        let toks = split_ws(lines[i].split(";")[0])
        if len(toks) == 0 {
            continue
        }
        let ln = i + 1
        let err = ""
        let k = 0
        let first = toks[0]
        let fl = len(first)
        if fl > 0 and first[fl-1:fl] == ":" {
            k = 1
            let dl = first[0:fl-1]
            if not valid_name(dl) {
                err = "bad label"
            } elif dl in target {
                err = "duplicate label " + dl
            } else {
                target[dl] = len(instrs)
            }
        }
        if k < len(toks) {
            let op = toks[k]
            let nops = len(toks) - k - 1
            let want = 0
            if one_arg(op) {
                want = 1
            }
            let arg = 0
            let lbl = ""
            if err == "" {
                if not known(op) {
                    err = "unknown instruction " + op
                } elif nops != want {
                    err = "wrong operand count"
                } elif nops == 1 {
                    let x = toks[k+1]
                    if op == "push" {
                        if int_ok(x) {
                            arg = int_val(x)
                        } else {
                            err = "bad operand " + x
                        }
                    } elif op == "load" or op == "store" {
                        if cell_ok(x) {
                            arg = int_val(x)
                        } else {
                            err = "bad operand " + x
                        }
                    } else {
                        if valid_name(x) {
                            lbl = x
                        } else {
                            err = "bad operand " + x
                        }
                    }
                }
            }
            instrs.append(Instr(ln, op, arg, lbl))
        }
        lineErr[i] = err
    }

    for ins in instrs {
        let li = ins.line - 1
        if lineErr[li] == "" and ins.lbl != "" {
            if ins.lbl in target {
                ins.arg = target[ins.lbl]
            } else {
                lineErr[li] = "undefined label " + ins.lbl
            }
        }
    }

    let nerr = 0
    for i in range(sep) {
        if lineErr[i] != "" {
            nerr += 1
        }
    }
    if nerr > 0 {
        for i in range(sep) {
            if lineErr[i] != "" {
                print(f"error line {i + 1}: {lineErr[i]}")
            }
        }
        print(f"failed: {nerr}")
        return
    }

    let data: [int] = []
    for j in range(sep + 1, len(lines)) {
        for t in split_ws(lines[j]) {
            data.append(int_val(t))
        }
    }

    let n = len(instrs)
    let stack: [int] = []
    let calls: [int] = []
    let mem: [int] = []
    for i in range(256) {
        mem.append(0)
    }
    let pc = 0
    let steps = 0
    let maxd = 0
    let dpos = 0
    let errLine = 0
    let errMsg = ""
    let outAny = false
    let outNL = true

    while pc < n {
        if steps >= 100000 {
            errLine = instrs[pc].line
            errMsg = "step limit"
            break
        }
        let ins = instrs[pc]
        let op = ins.op
        let sl = len(stack)
        let npc = pc + 1
        let msg = ""
        steps += 1

        if sl < need(op) {
            msg = "stack underflow"
        } elif op == "push" {
            if sl >= 1000 {
                msg = "stack overflow"
            } else {
                stack.append(ins.arg)
            }
        } elif op == "pop" {
            stack.pop()
        } elif op == "dup" {
            if sl >= 1000 {
                msg = "stack overflow"
            } else {
                stack.append(stack[sl - 1])
            }
        } elif op == "swap" {
            let b = stack.pop()
            let a = stack.pop()
            stack.append(b)
            stack.append(a)
        } elif op == "over" {
            if sl >= 1000 {
                msg = "stack overflow"
            } else {
                stack.append(stack[sl - 2])
            }
        } elif op == "rot" {
            let c = stack.pop()
            let b = stack.pop()
            let a = stack.pop()
            stack.append(b)
            stack.append(c)
            stack.append(a)
        } elif op == "add" or op == "sub" or op == "mul" or op == "div" or op == "mod" {
            let a = stack[sl - 2]
            let b = stack[sl - 1]
            let r = 0
            if op == "add" {
                if (b > 0 and a > maxv() - b) or (b < 0 and a < minv() - b) {
                    msg = "integer overflow"
                } else {
                    r = a + b
                }
            } elif op == "sub" {
                if (b < 0 and a > maxv() + b) or (b > 0 and a < minv() + b) {
                    msg = "integer overflow"
                } else {
                    r = a - b
                }
            } elif op == "mul" {
                if mul_fits(a, b) {
                    r = a * b
                } else {
                    msg = "integer overflow"
                }
            } elif b == 0 {
                msg = "division by zero"
            } elif op == "div" {
                if b == -1 and a == minv() {
                    msg = "integer overflow"
                } else {
                    r = tdiv(a, b)
                }
            } else {
                r = tmod(a, b)
            }
            if msg == "" {
                stack.pop()
                stack.pop()
                stack.append(r)
            }
        } elif op == "neg" {
            let a = stack[sl - 1]
            if a == minv() {
                msg = "integer overflow"
            } else {
                stack.pop()
                stack.append(-a)
            }
        } elif op == "eq" or op == "lt" or op == "gt" {
            let b = stack.pop()
            let a = stack.pop()
            let r = 0
            if op == "eq" {
                r = b2i(a == b)
            } elif op == "lt" {
                r = b2i(a < b)
            } else {
                r = b2i(a > b)
            }
            stack.append(r)
        } elif op == "not" {
            let a = stack.pop()
            stack.append(b2i(a == 0))
        } elif op == "depth" {
            if sl >= 1000 {
                msg = "stack overflow"
            } else {
                stack.append(sl)
            }
        } elif op == "load" {
            if sl >= 1000 {
                msg = "stack overflow"
            } else {
                stack.append(mem[ins.arg])
            }
        } elif op == "store" {
            let v = stack.pop()
            mem[ins.arg] = v
        } elif op == "loadi" {
            let k = stack[sl - 1]
            if k < 0 or k > 255 {
                msg = "bad address"
            } else {
                stack.pop()
                stack.append(mem[k])
            }
        } elif op == "storei" {
            let k = stack[sl - 1]
            let v = stack[sl - 2]
            if k < 0 or k > 255 {
                msg = "bad address"
            } else {
                stack.pop()
                stack.pop()
                mem[k] = v
            }
        } elif op == "jmp" {
            npc = ins.arg
        } elif op == "jz" {
            let a = stack.pop()
            if a == 0 {
                npc = ins.arg
            }
        } elif op == "jnz" {
            let a = stack.pop()
            if a != 0 {
                npc = ins.arg
            }
        } elif op == "call" {
            if len(calls) >= 100 {
                msg = "call stack overflow"
            } else {
                calls.append(pc + 1)
                npc = ins.arg
            }
        } elif op == "ret" {
            if len(calls) == 0 {
                msg = "return without call"
            } else {
                npc = calls.pop()
            }
        } elif op == "print" {
            let a = stack.pop()
            print(a)
            outAny = true
            outNL = true
        } elif op == "emit" {
            let a = stack[sl - 1]
            if a == 10 or (a >= 32 and a <= 126) {
                stack.pop()
                print(chr(a), end="")
                outAny = true
                outNL = a == 10
            } else {
                msg = "bad character"
            }
        } elif op == "read" {
            if dpos >= len(data) {
                msg = "end of input"
            } elif sl >= 1000 {
                msg = "stack overflow"
            } else {
                stack.append(data[dpos])
                dpos += 1
            }
        }

        if msg != "" {
            errLine = ins.line
            errMsg = msg
            break
        }
        if op == "halt" {
            break
        }
        pc = npc
        if len(stack) > maxd {
            maxd = len(stack)
        }
    }

    if outAny and not outNL {
        print("")
    }
    if errMsg == "" {
        print("halted")
    } else {
        print(f"error line {errLine}: {errMsg}")
    }
    print(f"steps {steps} max {maxd}")
    if len(stack) == 0 {
        print("stack: empty")
    } else {
        let sparts: [str] = []
        for v in stack {
            sparts.append(f"{v}")
        }
        print("stack: " + " ".join(sparts))
    }
    let mparts: [str] = []
    for k in range(256) {
        if mem[k] != 0 {
            mparts.append(f"{k}={mem[k]}")
        }
    }
    if len(mparts) == 0 {
        print("memory: empty")
    } else {
        print("memory: " + " ".join(mparts))
    }
}
```