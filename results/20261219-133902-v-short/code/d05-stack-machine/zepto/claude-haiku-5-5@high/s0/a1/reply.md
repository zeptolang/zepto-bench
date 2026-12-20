```zepto
struct Src { no: int, lerr: str, toks: [str] }
struct Ins { no: int, op: str, num: int, target: int }

fn clean(l: str) -> str {
    if len(l) > 0 and ord(l[len(l) - 1]) == 13 {
        return l[0:len(l) - 1]
    }
    return l
}

fn tokenize(line: str) -> [str] {
    let out: [str] = []
    let cur = ""
    for c in line {
        if c == " " or c == "\t" {
            if cur != "" {
                out.append(cur)
                cur = ""
            }
        } else {
            cur += c
        }
    }
    if cur != "" {
        out.append(cur)
    }
    return out
}

fn arity(name: str) -> int {
    let m: {str: int} = {"push": 1, "pop": 0, "dup": 0, "swap": 0, "over": 0, "rot": 0, "add": 0, "sub": 0, "mul": 0, "div": 0, "mod": 0, "neg": 0, "eq": 0, "lt": 0, "gt": 0, "not": 0, "depth": 0, "load": 1, "store": 1, "loadi": 0, "storei": 0, "jmp": 1, "jz": 1, "jnz": 1, "call": 1, "ret": 0, "print": 0, "emit": 0, "read": 0, "halt": 0}
    if name in m {
        return m[name]
    }
    return -1
}

fn valid_label(s: str) -> bool {
    if len(s) == 0 {
        return false
    }
    let first = true
    for c in s {
        let o = ord(c)
        let letter = (o >= 65 and o <= 90) or (o >= 97 and o <= 122)
        let digit = o >= 48 and o <= 57
        if first {
            if not (letter or o == 95) {
                return false
            }
        } else {
            if not (letter or digit or o == 95) {
                return false
            }
        }
        first = false
    }
    return true
}

fn is_digits(s: str) -> bool {
    if len(s) == 0 {
        return false
    }
    for c in s {
        let o = ord(c)
        if o < 48 or o > 57 {
            return false
        }
    }
    return true
}

fn parse_signed(s: str) -> int? {
    let neg = false
    let body = s
    if len(s) > 0 and s[0] == "-" {
        neg = true
        body = s[1:]
    }
    if not is_digits(body) {
        return none
    }
    let i = 0
    while i < len(body) - 1 and body[i] == "0" {
        i += 1
    }
    let d = body[i:]
    if len(d) > 19 {
        return none
    }
    if len(d) == 19 {
        let lim = "9223372036854775807"
        if neg {
            lim = "9223372036854775808"
        }
        let j = 0
        while j < 19 and d[j] == lim[j] {
            j += 1
        }
        if j < 19 and ord(d[j]) > ord(lim[j]) {
            return none
        }
    }
    let n = 0
    for c in d {
        let k = ord(c) - 48
        if neg {
            n = n * 10 - k
        } else {
            n = n * 10 + k
        }
    }
    return n
}

fn cell_value(s: str) -> int? {
    if not is_digits(s) {
        return none
    }
    let v = parse_signed(s)
    if v == none {
        return none
    }
    if v! > 255 {
        return none
    }
    return v
}

fn arith(op: str, a: int, b: int) -> (int, str) {
    let mx = 9223372036854775807
    let mn = -9223372036854775807 - 1
    if op == "add" {
        if (b > 0 and a > mx - b) or (b < 0 and a < mn - b) {
            return (0, "integer overflow")
        }
        return (a + b, "")
    }
    if op == "sub" {
        if (b < 0 and a > mx + b) or (b > 0 and a < mn + b) {
            return (0, "integer overflow")
        }
        return (a - b, "")
    }
    if op == "mul" {
        let p = big(a) * big(b)
        if p > big(mx) or p < big(mn) {
            return (0, "integer overflow")
        }
        return (wrap64(p), "")
    }
    if op == "div" {
        if b == 0 {
            return (0, "division by zero")
        }
        if a == mn and b == -1 {
            return (0, "integer overflow")
        }
        return (trunc_div(a, b), "")
    }
    if op == "mod" {
        if b == 0 {
            return (0, "division by zero")
        }
        if b == -1 {
            return (0, "")
        }
        return (trunc_mod(a, b), "")
    }
    if op == "neg" {
        if a == mn {
            return (0, "integer overflow")
        }
        return (-a, "")
    }
    if op == "not" {
        if a == 0 {
            return (1, "")
        }
        return (0, "")
    }
    let r = 0
    if op == "eq" {
        if a == b {
            r = 1
        }
    } else if op == "lt" {
        if a < b {
            r = 1
        }
    } else if op == "gt" {
        if a > b {
            r = 1
        }
    }
    return (r, "")
}

fn check_instr(toks: [str], defined: {str: int}) -> str {
    let name = toks[0]
    let want = arity(name)
    if want < 0 {
        return "unknown instruction " + name
    }
    if len(toks) - 1 != want {
        return "wrong operand count"
    }
    if name == "push" {
        if parse_signed(toks[1]) == none {
            return "bad operand " + toks[1]
        }
    } else if name == "load" or name == "store" {
        if cell_value(toks[1]) == none {
            return "bad operand " + toks[1]
        }
    } else if name == "jmp" or name == "jz" or name == "jnz" or name == "call" {
        if not valid_label(toks[1]) {
            return "bad operand " + toks[1]
        }
        if not (toks[1] in defined) {
            return "undefined label " + toks[1]
        }
    }
    return ""
}

fn build_ins(no: int, toks: [str], defined: {str: int}) -> Ins {
    let op = toks[0]
    let num = 0
    let target = 0
    if op == "push" {
        num = parse_signed(toks[1]) ?? 0
    }
    if op == "load" or op == "store" {
        num = cell_value(toks[1]) ?? 0
    }
    if op == "jmp" or op == "jz" or op == "jnz" or op == "call" {
        target = defined.get(toks[1], 0)
    }
    return Ins(no, op, num, target)
}

fn main() {
    let text = read_all()
    let allines = text.split("\n")
    let sep = len(allines)
    let i = 0
    while i < len(allines) {
        if clean(allines[i]) == "---" {
            sep = i
            break
        }
        i += 1
    }
    let lines = allines[0:sep]

    let data: [int] = []
    if sep < len(allines) {
        for l in allines[sep + 1:] {
            for t in tokenize(clean(l)) {
                data.append(parse_signed(t) ?? 0)
            }
        }
    }

    # pass 1: labels
    let src: [Src] = []
    let defined: {str: int} = {}
    let ninstr = 0
    let lineno = 0
    for raw in lines {
        lineno += 1
        let parts = clean(raw).split(";")
        let toks = tokenize(parts[0])
        let lerr = ""
        let rest = toks
        if len(toks) > 0 and toks[0].endswith(":") {
            let lname = toks[0][0:len(toks[0]) - 1]
            rest = toks[1:]
            if not valid_label(lname) {
                lerr = "bad label"
            } else if lname in defined {
                lerr = "duplicate label " + lname
            } else {
                defined[lname] = ninstr
            }
        }
        if len(rest) > 0 {
            ninstr += 1
        }
        src.append(Src(lineno, lerr, rest))
    }

    # pass 2: check instructions
    let errlines: [int] = []
    let errmsgs: [str] = []
    let prog: [Ins] = []
    for s in src {
        let msg = s.lerr
        if msg == "" and len(s.toks) > 0 {
            msg = check_instr(s.toks, defined)
        }
        if msg != "" {
            errlines.append(s.no)
            errmsgs.append(msg)
        } else if len(s.toks) > 0 {
            prog.append(build_ins(s.no, s.toks, defined))
        }
    }

    if len(errlines) > 0 {
        for j in range(len(errlines)) {
            let ln = errlines[j]
            let m = errmsgs[j]
            print(f"error line {ln}: {m}")
        }
        let k = len(errlines)
        print(f"failed: {k}")
        return
    }

    # execution
    let stack: [int] = []
    let calls: [int] = []
    let mem: [int] = []
    for q in range(256) {
        mem.append(0)
    }
    let dpos = 0
    let pc = 0
    let steps = 0
    let maxd = 0
    let err = ""
    let errline = 0
    let halted = false
    let anyout = false
    let lastnl = true
    let nprog = len(prog)

    while true {
        if pc >= nprog {
            halted = true
            break
        }
        let ins = prog[pc]
        if steps >= 100000 {
            err = "step limit"
            errline = ins.no
            break
        }
        steps += 1
        let op = ins.op
        let n = len(stack)
        let fail = ""
        let nextpc = pc + 1

        if op == "push" {
            if n + 1 > 1000 {
                fail = "stack overflow"
            } else {
                stack.append(ins.num)
            }
        } else if op == "pop" {
            if n < 1 {
                fail = "stack underflow"
            } else {
                stack.pop()
            }
        } else if op == "dup" {
            if n < 1 {
                fail = "stack underflow"
            } else if n + 1 > 1000 {
                fail = "stack overflow"
            } else {
                stack.append(stack[n - 1])
            }
        } else if op == "swap" {
            if n < 2 {
                fail = "stack underflow"
            } else {
                let t = stack[n - 1]
                stack[n - 1] = stack[n - 2]
                stack[n - 2] = t
            }
        } else if op == "over" {
            if n < 2 {
                fail = "stack underflow"
            } else if n + 1 > 1000 {
                fail = "stack overflow"
            } else {
                stack.append(stack[n - 2])
            }
        } else if op == "rot" {
            if n < 3 {
                fail = "stack underflow"
            } else {
                let a = stack[n - 3]
                let b = stack[n - 2]
                let c = stack[n - 1]
                stack[n - 3] = b
                stack[n - 2] = c
                stack[n - 1] = a
            }
        } else if op == "add" or op == "sub" or op == "mul" or op == "div" or op == "mod" or op == "eq" or op == "lt" or op == "gt" {
            if n < 2 {
                fail = "stack underflow"
            } else {
                let r, e = arith(op, stack[n - 2], stack[n - 1])
                if e != "" {
                    fail = e
                } else {
                    stack.pop()
                    stack[n - 2] = r
                }
            }
        } else if op == "neg" or op == "not" {
            if n < 1 {
                fail = "stack underflow"
            } else {
                let r, e = arith(op, stack[n - 1], 0)
                if e != "" {
                    fail = e
                } else {
                    stack[n - 1] = r
                }
            }
        } else if op == "depth" {
            if n + 1 > 1000 {
                fail = "stack overflow"
            } else {
                stack.append(n)
            }
        } else if op == "load" {
            if n + 1 > 1000 {
                fail = "stack overflow"
            } else {
                stack.append(mem[ins.num])
            }
        } else if op == "store" {
            if n < 1 {
                fail = "stack underflow"
            } else {
                mem[ins.num] = stack.pop()
            }
        } else if op == "loadi" {
            if n < 1 {
                fail = "stack underflow"
            } else {
                let k = stack[n - 1]
                if k < 0 or k > 255 {
                    fail = "bad address"
                } else {
                    stack[n - 1] = mem[k]
                }
            }
        } else if op == "storei" {
            if n < 2 {
                fail = "stack underflow"
            } else {
                let k = stack[n - 1]
                let v = stack[n - 2]
                if k < 0 or k > 255 {
                    fail = "bad address"
                } else {
                    stack.pop()
                    stack.pop()
                    mem[k] = v
                }
            }
        } else if op == "jmp" {
            nextpc = ins.target
        } else if op == "jz" or op == "jnz" {
            if n < 1 {
                fail = "stack underflow"
            } else {
                let a = stack.pop()
                let take = a == 0
                if op == "jnz" {
                    take = not take
                }
                if take {
                    nextpc = ins.target
                }
            }
        } else if op == "call" {
            if len(calls) >= 100 {
                fail = "call stack overflow"
            } else {
                calls.append(pc + 1)
                nextpc = ins.target
            }
        } else if op == "ret" {
            if len(calls) == 0 {
                fail = "return without call"
            } else {
                nextpc = calls.pop()
            }
        } else if op == "print" {
            if n < 1 {
                fail = "stack underflow"
            } else {
                let v = stack.pop()
                print(v)
                anyout = true
                lastnl = true
            }
        } else if op == "emit" {
            if n < 1 {
                fail = "stack underflow"
            } else {
                let c = stack[n - 1]
                if c == 10 or (c >= 32 and c <= 126) {
                    stack.pop()
                    print(chr(c), end="")
                    anyout = true
                    lastnl = c == 10
                } else {
                    fail = "bad character"
                }
            }
        } else if op == "read" {
            if dpos >= len(data) {
                fail = "end of input"
            } else if n + 1 > 1000 {
                fail = "stack overflow"
            } else {
                stack.append(data[dpos])
                dpos += 1
            }
        }

        if fail != "" {
            err = fail
            errline = ins.no
            break
        }
        if op == "halt" {
            halted = true
            break
        }
        pc = nextpc
        if len(stack) > maxd {
            maxd = len(stack)
        }
    }

    if anyout and not lastnl {
        print("")
    }
    if halted {
        print("halted")
    } else {
        print(f"error line {errline}: {err}")
    }
    print(f"steps {steps} max {maxd}")
    let sline = "stack:"
    for v in stack {
        sline += f" {v}"
    }
    if len(stack) == 0 {
        sline = "stack: empty"
    }
    print(sline)
    let mline = "memory:"
    let anymem = false
    for j, v in enumerate(mem) {
        if v != 0 {
            mline += f" {j}={v}"
            anymem = true
        }
    }
    if not anymem {
        mline = "memory: empty"
    }
    print(mline)
}
```