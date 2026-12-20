```zepto
# Stack machine: assembler and simulator

struct Instr { op: str, arg: int, line: int }

struct Machine { stack: [int], calls: [int], mem: [int], pc: int, steps: int, maxd: int, inputs: [int], inpos: int, out: [str] }

let MAXI = 9223372036854775807
let MINI = -9223372036854775807 - 1

let ONE_ARG = ["push", "load", "store", "jmp", "jz", "jnz", "call"]
let NO_ARG = ["pop", "dup", "swap", "over", "rot", "add", "sub", "mul", "div", "mod", "neg", "eq", "lt", "gt", "not", "depth", "loadi", "storei", "print", "emit", "read", "halt", "ret"]
let NEED1 = ["pop", "dup", "neg", "not", "store", "loadi", "jz", "jnz", "print", "emit"]
let NEED2 = ["swap", "over", "add", "sub", "mul", "div", "mod", "eq", "lt", "gt", "storei"]
let NEED3 = ["rot"]

fn arity(op: str) -> int {
    if op in ONE_ARG {
        return 1
    }
    if op in NO_ARG {
        return 0
    }
    return -1
}

fn need(op: str) -> int {
    if op in NEED1 {
        return 1
    }
    if op in NEED2 {
        return 2
    }
    if op in NEED3 {
        return 3
    }
    return 0
}

fn valid_label(s: str) -> bool {
    let bs = s.bytes()
    if len(bs) == 0 {
        return false
    }
    for i in range(len(bs)) {
        let o = bs[i]
        let alpha = (o >= 65 and o <= 90) or (o >= 97 and o <= 122) or o == 95
        if i == 0 and not alpha {
            return false
        }
        if not (alpha or (o >= 48 and o <= 57)) {
            return false
        }
    }
    return true
}

fn all_digits(s: str) -> bool {
    let bs = s.bytes()
    if len(bs) == 0 {
        return false
    }
    for o in bs {
        if o < 48 or o > 57 {
            return false
        }
    }
    return true
}

fn parse_push(s: str) -> int? {
    let body = s
    if s.startswith("-") {
        body = s[1:]
    }
    if not all_digits(body) {
        return none
    }
    return parse_int(s)
}

fn parse_cell(s: str) -> int? {
    if not all_digits(s) {
        return none
    }
    let v = parse_int(s)
    if v == none {
        return none
    }
    if v! > 255 {
        return none
    }
    return v
}

fn execute(m: Machine, ins: Instr) -> str {
    let st = m.stack
    let mem = m.mem
    let sz = len(st)
    let op = ins.op
    let a = ins.arg
    let nxt = m.pc + 1
    if sz < need(op) {
        return "stack underflow"
    }
    if op == "push" {
        if sz >= 1000 {
            return "stack overflow"
        }
        st.append(a)
    } elif op == "pop" {
        st.pop()
    } elif op == "dup" {
        if sz >= 1000 {
            return "stack overflow"
        }
        st.append(st[sz - 1])
    } elif op == "swap" {
        let t = st[sz - 1]
        st[sz - 1] = st[sz - 2]
        st[sz - 2] = t
    } elif op == "over" {
        if sz >= 1000 {
            return "stack overflow"
        }
        st.append(st[sz - 2])
    } elif op == "rot" {
        let t = st[sz - 3]
        st[sz - 3] = st[sz - 2]
        st[sz - 2] = st[sz - 1]
        st[sz - 1] = t
    } elif op == "add" or op == "sub" or op == "mul" or op == "div" or op == "mod" {
        let x = st[sz - 2]
        let y = st[sz - 1]
        let r = 0
        if (op == "div" or op == "mod") and y == 0 {
            return "division by zero"
        }
        if op == "mod" {
            if y == -1 {
                r = 0
            } else {
                r = trunc_mod(x, y)
            }
        } elif op == "div" {
            if x == MINI and y == -1 {
                return "integer overflow"
            }
            r = trunc_div(x, y)
        } else {
            let br = big(x)
            if op == "add" {
                br = br + big(y)
            } elif op == "sub" {
                br = br - big(y)
            } else {
                br = br * big(y)
            }
            if br < big(MINI) or br > big(MAXI) {
                return "integer overflow"
            }
            r = int(br)
        }
        st.pop()
        st[sz - 2] = r
    } elif op == "neg" {
        let x = st[sz - 1]
        if x == MINI {
            return "integer overflow"
        }
        st[sz - 1] = -x
    } elif op == "eq" or op == "lt" or op == "gt" {
        let x = st[sz - 2]
        let y = st[sz - 1]
        let c = false
        if op == "eq" {
            c = (x == y)
        } elif op == "lt" {
            c = (x < y)
        } else {
            c = (x > y)
        }
        let r = 0
        if c {
            r = 1
        }
        st.pop()
        st[sz - 2] = r
    } elif op == "not" {
        let r = 0
        if st[sz - 1] == 0 {
            r = 1
        }
        st[sz - 1] = r
    } elif op == "depth" {
        if sz >= 1000 {
            return "stack overflow"
        }
        st.append(sz)
    } elif op == "load" {
        if sz >= 1000 {
            return "stack overflow"
        }
        st.append(mem[a])
    } elif op == "store" {
        let v = st.pop()
        mem[a] = v
    } elif op == "loadi" {
        let k = st[sz - 1]
        if k < 0 or k > 255 {
            return "bad address"
        }
        st[sz - 1] = mem[k]
    } elif op == "storei" {
        let v = st[sz - 2]
        let k = st[sz - 1]
        if k < 0 or k > 255 {
            return "bad address"
        }
        st.pop()
        st.pop()
        mem[k] = v
    } elif op == "jmp" {
        nxt = a
    } elif op == "jz" {
        let v = st.pop()
        if v == 0 {
            nxt = a
        }
    } elif op == "jnz" {
        let v = st.pop()
        if v != 0 {
            nxt = a
        }
    } elif op == "call" {
        if len(m.calls) >= 100 {
            return "call stack overflow"
        }
        m.calls.append(m.pc + 1)
        nxt = a
    } elif op == "ret" {
        if len(m.calls) == 0 {
            return "return without call"
        }
        nxt = m.calls.pop()
    } elif op == "print" {
        let v = st.pop()
        m.out.append(str(v) + "\n")
    } elif op == "emit" {
        let v = st[sz - 1]
        if v != 10 and (v < 32 or v > 126) {
            return "bad character"
        }
        st.pop()
        m.out.append(chr(v))
    } elif op == "read" {
        if m.inpos >= len(m.inputs) {
            return "end of input"
        }
        if sz >= 1000 {
            return "stack overflow"
        }
        st.append(m.inputs[m.inpos])
        m.inpos = m.inpos + 1
    }
    m.pc = nxt
    return ""
}

fn main() {
    let alllines = read_lines()
    let sep = len(alllines)
    for i in range(len(alllines)) {
        if alllines[i] == "---" {
            sep = i
            break
        }
    }
    let inputs: [int] = []
    if sep < len(alllines) {
        let rest = " ".join(alllines[sep + 1:])
        for t in rest.split() {
            let v = parse_int(t)
            inputs.append(v!)
        }
    }
    let n = sep

    let has_lab: [bool] = []
    let labs: [str] = []
    let toks_all: [[str]] = []
    for i in range(n) {
        let text = alllines[i]
        let c = text.find(";")
        if c >= 0 {
            text = text[0:c]
        }
        let toks = text.split()
        let hl = false
        let lb = ""
        if len(toks) > 0 and toks[0].endswith(":") {
            hl = true
            lb = toks[0].removesuffix(":")
            toks = toks[1:]
        }
        has_lab.append(hl)
        labs.append(lb)
        toks_all.append(toks)
    }

    let errs: [str] = []
    let pends: [str] = []
    let args: [int] = []
    let defined: {str: int} = {}
    for i in range(n) {
        let e = ""
        let pd = ""
        let av = 0
        if has_lab[i] {
            let nm = labs[i]
            if not valid_label(nm) {
                e = "bad label"
            } elif nm in defined {
                e = "duplicate label " + nm
            } else {
                defined[nm] = i
            }
        }
        let t = toks_all[i]
        if e == "" and len(t) > 0 {
            let op = t[0]
            let want = arity(op)
            if want < 0 {
                e = "unknown instruction " + op
            } elif len(t) - 1 != want {
                e = "wrong operand count"
            } elif op == "push" {
                let v = parse_push(t[1])
                if v == none {
                    e = "bad operand " + t[1]
                } else {
                    av = v!
                }
            } elif op == "load" or op == "store" {
                let v = parse_cell(t[1])
                if v == none {
                    e = "bad operand " + t[1]
                } else {
                    av = v!
                }
            } elif op == "jmp" or op == "jz" or op == "jnz" or op == "call" {
                if not valid_label(t[1]) {
                    e = "bad operand " + t[1]
                } else {
                    pd = t[1]
                }
            }
        }
        errs.append(e)
        pends.append(pd)
        args.append(av)
    }

    for i in range(n) {
        if errs[i] == "" and pends[i] != "" and pends[i] not in defined {
            errs[i] = "undefined label " + pends[i]
        }
    }

    let bad = 0
    for i in range(n) {
        if errs[i] != "" {
            bad = bad + 1
            print("error line " + str(i + 1) + ": " + errs[i])
        }
    }
    if bad > 0 {
        print("failed: " + str(bad))
        return
    }

    let cnt: [int] = [0]
    for i in range(n) {
        let inc = 0
        if len(toks_all[i]) > 0 {
            inc = 1
        }
        cnt.append(cnt[i] + inc)
    }
    let prog: [Instr] = []
    for i in range(n) {
        let t = toks_all[i]
        if len(t) > 0 {
            let av = args[i]
            if pends[i] != "" {
                av = cnt[defined[pends[i]]]
            }
            prog.append(Instr(t[0], av, i + 1))
        }
    }

    let mem: [int] = [0] * 256
    let m = Machine([], [], mem, 0, 0, 0, inputs, 0, [])
    let err = ""
    let errline = 0
    while true {
        if m.pc >= len(prog) {
            break
        }
        let ins = prog[m.pc]
        if m.steps >= 100000 {
            err = "step limit"
            errline = ins.line
            break
        }
        m.steps = m.steps + 1
        if ins.op == "halt" {
            break
        }
        let e = execute(m, ins)
        if e != "" {
            err = e
            errline = ins.line
            break
        }
        if len(m.stack) > m.maxd {
            m.maxd = len(m.stack)
        }
    }

    let txt = "".join(m.out)
    if len(txt) > 0 and not txt.endswith("\n") {
        txt = txt + "\n"
    }
    print(txt, end="")

    if err == "" {
        print("halted")
    } else {
        print("error line " + str(errline) + ": " + err)
    }
    print("steps " + str(m.steps) + " max " + str(m.maxd))
    if len(m.stack) == 0 {
        print("stack: empty")
    } else {
        let sv: [str] = []
        for v in m.stack {
            sv.append(str(v))
        }
        print("stack: " + " ".join(sv))
    }
    let mv: [str] = []
    for k in range(256) {
        if mem[k] != 0 {
            mv.append(str(k) + "=" + str(mem[k]))
        }
    }
    if len(mv) == 0 {
        print("memory: empty")
    } else {
        print("memory: " + " ".join(mv))
    }
}
```