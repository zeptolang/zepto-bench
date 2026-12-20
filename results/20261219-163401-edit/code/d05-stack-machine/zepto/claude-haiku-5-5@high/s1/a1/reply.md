This change adds `const` lines. They are collected in a pass before checking, so constants can be used before they are defined. Const lines are skipped when instructions are numbered and when instructions are built. I haven't compiled or run it, but I traced the example by hand and it gives the expected output.

```zepto
struct Line { no: int, lbl: str, bad: bool, dup: bool, toks: [str] }
struct Ins { line: int, op: str, num: int, tgt: int }

struct Mach {
    stack: [int]
    calls: [int]
    mem: [int]
    data: [int]
    dp: int
    pc: int
    steps: int
    maxd: int
    any_out: bool
    last_nl: bool
    halted: bool
}

fn is_alpha(c: str) -> bool {
    let o = ord(c)
    return (o >= 65 and o <= 90) or (o >= 97 and o <= 122)
}

fn is_digit(c: str) -> bool {
    let o = ord(c)
    return o >= 48 and o <= 57
}

fn is_label(s: str) -> bool {
    if len(s) == 0 { return false }
    let first = true
    for c in s {
        if first {
            if not (is_alpha(c) or c == "_") { return false }
            first = false
        } else {
            if not (is_alpha(c) or is_digit(c) or c == "_") { return false }
        }
    }
    return true
}

fn all_digits(s: str) -> bool {
    if len(s) == 0 { return false }
    for c in s {
        if not is_digit(c) { return false }
    }
    return true
}

fn is_int_text(s: str) -> bool {
    if len(s) > 0 and s[0] == "-" { return all_digits(s[1:]) }
    return all_digits(s)
}

fn to_int_opt(s: str) -> int? {
    let r: int? = none
    try {
        r = int(s)
    } catch e {
        r = none
    }
    return r
}

fn arith(op: str, a: int, b: int) -> int? {
    let r: int? = none
    try {
        if op == "add" {
            r = a + b
        } elif op == "sub" {
            r = a - b
        } elif op == "mul" {
            r = a * b
        } elif op == "div" {
            r = trunc_div(a, b)
        } else {
            r = trunc_mod(a, b)
        }
    } catch e {
        r = none
    }
    return r
}

fn words(s: str) -> [str] {
    let t = s.replace("\t", " ").replace("\r", " ")
    let out: [str] = []
    for p in t.split(" ") {
        if p != "" { out.append(p) }
    }
    return out
}

fn tokenize(line: str) -> [str] {
    let k = line.find(";")
    if k >= 0 { return words(line[0:k]) }
    return words(line)
}

fn one_arg_ops() -> [str] {
    return ["push", "load", "store", "jmp", "jz", "jnz", "call"]
}

fn no_arg_ops() -> [str] {
    return ["pop", "dup", "swap", "over", "rot", "add", "sub", "mul", "div", "mod", "neg", "eq", "lt", "gt", "not", "depth", "loadi", "storei", "ret", "print", "emit", "read", "halt"]
}

fn check_line(r: Line, labels: {str: int}, consts: {str: int}, cmsg: str) -> str {
    if r.bad { return "bad label" }
    if r.dup { return "duplicate label " + r.lbl }
    if len(r.toks) == 0 { return "" }
    let op = r.toks[0]
    if op == "const" { return cmsg }
    let nargs = len(r.toks) - 1
    let one = (op in one_arg_ops())
    let zero = (op in no_arg_ops())
    if not one and not zero { return "unknown instruction " + op }
    if one and nargs != 1 { return "wrong operand count" }
    if zero and nargs != 0 { return "wrong operand count" }
    if not one { return "" }
    let a = r.toks[1]
    if op == "push" {
        if is_int_text(a) {
            if to_int_opt(a) == none { return "bad operand " + a }
        } elif is_label(a) {
            if not (a in consts) { return "undefined constant " + a }
        } else {
            return "bad operand " + a
        }
    } elif op == "load" or op == "store" {
        if all_digits(a) {
            let v = to_int_opt(a) ?? -1
            if v < 0 or v > 255 { return "bad operand " + a }
        } elif is_label(a) {
            if not (a in consts) { return "undefined constant " + a }
            let cv = consts[a]
            if cv < 0 or cv > 255 { return "bad operand " + a }
        } else {
            return "bad operand " + a
        }
    } else {
        if not is_label(a) { return "bad operand " + a }
        if not (a in labels) { return "undefined label " + a }
    }
    return ""
}

fn run_one(m: Mach, ins: Ins) -> str {
    let op = ins.op
    let s = m.stack
    let n = len(s)
    let nxt = m.pc + 1
    if op == "push" {
        if n + 1 > 1000 { return "stack overflow" }
        s.append(ins.num)
    } elif op == "pop" {
        if n < 1 { return "stack underflow" }
        s.pop()
    } elif op == "dup" {
        if n < 1 { return "stack underflow" }
        if n + 1 > 1000 { return "stack overflow" }
        s.append(s[n - 1])
    } elif op == "swap" {
        if n < 2 { return "stack underflow" }
        let t = s[n - 1]
        s[n - 1] = s[n - 2]
        s[n - 2] = t
    } elif op == "over" {
        if n < 2 { return "stack underflow" }
        if n + 1 > 1000 { return "stack overflow" }
        s.append(s[n - 2])
    } elif op == "rot" {
        if n < 3 { return "stack underflow" }
        let a = s[n - 3]
        let b = s[n - 2]
        let c = s[n - 1]
        s[n - 3] = b
        s[n - 2] = c
        s[n - 1] = a
    } elif op == "add" or op == "sub" or op == "mul" or op == "div" or op == "mod" {
        if n < 2 { return "stack underflow" }
        let a = s[n - 2]
        let b = s[n - 1]
        if (op == "div" or op == "mod") and b == 0 { return "division by zero" }
        let r: int? = none
        if op == "mod" and b == -1 {
            r = 0
        } else {
            r = arith(op, a, b)
        }
        if r == none { return "integer overflow" }
        s.pop()
        s.pop()
        s.append(r!)
    } elif op == "eq" or op == "lt" or op == "gt" {
        if n < 2 { return "stack underflow" }
        let a = s[n - 2]
        let b = s[n - 1]
        let r = 0
        if op == "eq" and a == b { r = 1 }
        if op == "lt" and a < b { r = 1 }
        if op == "gt" and a > b { r = 1 }
        s.pop()
        s.pop()
        s.append(r)
    } elif op == "neg" {
        if n < 1 { return "stack underflow" }
        let r = arith("sub", 0, s[n - 1])
        if r == none { return "integer overflow" }
        s[n - 1] = r!
    } elif op == "not" {
        if n < 1 { return "stack underflow" }
        let a = s.pop()
        let r = 0
        if a == 0 { r = 1 }
        s.append(r)
    } elif op == "depth" {
        if n + 1 > 1000 { return "stack overflow" }
        s.append(n)
    } elif op == "load" {
        if n + 1 > 1000 { return "stack overflow" }
        s.append(m.mem[ins.num])
    } elif op == "store" {
        if n < 1 { return "stack underflow" }
        let v = s.pop()
        m.mem[ins.num] = v
    } elif op == "loadi" {
        if n < 1 { return "stack underflow" }
        let k = s[n - 1]
        if k < 0 or k > 255 { return "bad address" }
        s[n - 1] = m.mem[k]
    } elif op == "storei" {
        if n < 2 { return "stack underflow" }
        let k = s[n - 1]
        if k < 0 or k > 255 { return "bad address" }
        m.mem[k] = s[n - 2]
        s.pop()
        s.pop()
    } elif op == "jmp" {
        nxt = ins.tgt
    } elif op == "jz" or op == "jnz" {
        if n < 1 { return "stack underflow" }
        let a = s.pop()
        let take = false
        if op == "jz" and a == 0 { take = true }
        if op == "jnz" and a != 0 { take = true }
        if take { nxt = ins.tgt }
    } elif op == "call" {
        if len(m.calls) >= 100 { return "call stack overflow" }
        m.calls.append(nxt)
        nxt = ins.tgt
    } elif op == "ret" {
        if len(m.calls) == 0 { return "return without call" }
        nxt = m.calls.pop()
    } elif op == "print" {
        if n < 1 { return "stack underflow" }
        let a = s.pop()
        print(a)
        m.any_out = true
        m.last_nl = true
    } elif op == "emit" {
        if n < 1 { return "stack underflow" }
        let a = s[n - 1]
        if a != 10 and (a < 32 or a > 126) { return "bad character" }
        s.pop()
        print(chr(a), end="")
        m.any_out = true
        m.last_nl = false
        if a == 10 { m.last_nl = true }
    } elif op == "read" {
        if m.dp >= len(m.data) { return "end of input" }
        if n + 1 > 1000 { return "stack overflow" }
        s.append(m.data[m.dp])
        m.dp = m.dp + 1
    } elif op == "halt" {
        m.halted = true
    }
    m.pc = nxt
    return ""
}

fn main() {
    let lines = read_lines()
    let sep = len(lines)
    let found = false
    for i in range(len(lines)) {
        if not found and lines[i] == "---" {
            sep = i
            found = true
        }
    }
    let data: [int] = []
    if found {
        for ln in lines[sep + 1:] {
            for w in words(ln) {
                data.append(int(w))
            }
        }
    }
    let prog = lines[0:sep]

    let recs: [Line] = []
    let labels: {str: int} = {}
    let n = 0
    let no = 0
    for raw in prog {
        no += 1
        let toks = tokenize(raw)
        let lbl = ""
        let bad = false
        let dup = false
        if len(toks) > 0 and toks[0].endswith(":") {
            lbl = toks[0][0:len(toks[0]) - 1]
            toks = toks[1:]
            if not is_label(lbl) {
                bad = true
            } elif lbl in labels {
                dup = true
            } else {
                labels[lbl] = n
            }
        }
        if len(toks) > 0 and toks[0] != "const" { n += 1 }
        recs.append(Line(no, lbl, bad, dup, toks))
    }

    # Pass over constant definitions, in line order.
    let consts: {str: int} = {}
    let cmsgs: [str] = []
    for r in recs {
        let msg = ""
        if not r.bad and not r.dup and len(r.toks) > 0 and r.toks[0] == "const" {
            if len(r.toks) != 3 {
                msg = "wrong operand count"
            } elif not is_label(r.toks[1]) {
                msg = "bad operand " + r.toks[1]
            } else {
                let cv = to_int_opt(r.toks[2])
                if not is_int_text(r.toks[2]) or cv == none {
                    msg = "bad operand " + r.toks[2]
                } elif r.toks[1] in consts {
                    msg = "duplicate constant " + r.toks[1]
                } else {
                    consts[r.toks[1]] = cv!
                }
            }
        }
        cmsgs.append(msg)
    }

    let errs: [str] = []
    for i, r in enumerate(recs) {
        let cmsg = check_line(r, labels, consts, cmsgs[i])
        if cmsg != "" { errs.append(f"error line {r.no}: {cmsg}") }
    }
    if len(errs) > 0 {
        for e in errs {
            print(e)
        }
        let cnt = len(errs)
        print(f"failed: {cnt}")
        return
    }

    let instrs: [Ins] = []
    for r in recs {
        if len(r.toks) > 0 and r.toks[0] != "const" {
            let op = r.toks[0]
            let num = 0
            let tgt = 0
            if len(r.toks) > 1 {
                let a = r.toks[1]
                if op == "push" or op == "load" or op == "store" {
                    if is_int_text(a) {
                        num = to_int_opt(a) ?? 0
                    } else {
                        num = consts[a]
                    }
                } elif op == "jmp" or op == "jz" or op == "jnz" or op == "call" {
                    tgt = labels.get(a, 0)
                }
            }
            instrs.append(Ins(r.no, op, num, tgt))
        }
    }

    let mem = [0] * 256
    let m = Mach([], [], mem, data, 0, 0, 0, 0, false, false, false)
    let failed = false
    let err = ""
    let errline = 0
    while true {
        if m.pc >= len(instrs) { break }
        if m.steps >= 100000 {
            failed = true
            err = "step limit"
            errline = instrs[m.pc].line
            break
        }
        let ins = instrs[m.pc]
        m.steps = m.steps + 1
        let e = run_one(m, ins)
        if e != "" {
            failed = true
            err = e
            errline = ins.line
            break
        }
        if m.halted { break }
        if len(m.stack) > m.maxd { m.maxd = len(m.stack) }
    }

    if m.any_out and not m.last_nl { print("") }
    if failed {
        print(f"error line {errline}: {err}")
    } else {
        print("halted")
    }
    let st = m.steps
    let mx = m.maxd
    print(f"steps {st} max {mx}")
    if len(m.stack) == 0 {
        print("stack: empty")
    } else {
        let parts: [str] = []
        for v in m.stack {
            parts.append(str(v))
        }
        print("stack: " + " ".join(parts))
    }
    let mparts: [str] = []
    for k in range(256) {
        let v = m.mem[k]
        if v != 0 { mparts.append(f"{k}={v}") }
    }
    if len(mparts) == 0 {
        print("memory: empty")
    } else {
        print("memory: " + " ".join(mparts))
    }
}
```