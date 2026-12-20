```zepto
# Stack machine: assembler and simulator.

let MAXI = 9223372036854775807
let MINI = -9223372036854775807 - 1

let ARITY = {"push": 1, "pop": 0, "dup": 0, "swap": 0, "over": 0, "rot": 0, "add": 0, "sub": 0, "mul": 0, "div": 0, "mod": 0, "neg": 0, "eq": 0, "lt": 0, "gt": 0, "not": 0, "depth": 0, "load": 1, "store": 1, "loadi": 0, "storei": 0, "jmp": 1, "jz": 1, "jnz": 1, "call": 1, "ret": 0, "print": 0, "emit": 0, "read": 0, "halt": 0}

struct Instr {
    op: str
    arg: str
    num: int
    target: int
    line: int
}

struct Line {
    no: int
    label: str
    has_instr: bool
    op: str
    arg: str
    err: str
    undef: str
}

fn need(n: int, k: int) {
    if n < k { fail("stack underflow") }
}

fn room(n: int, k: int) {
    if n + k > 1000 { fail("stack overflow") }
}

fn check_addr(k: int) {
    if k < 0 or k > 255 { fail("bad address") }
}

fn cadd(a: int, b: int) -> int {
    if b > 0 and a > MAXI - b { fail("integer overflow") }
    if b < 0 and a < MINI - b { fail("integer overflow") }
    return a + b
}

fn csub(a: int, b: int) -> int {
    if b < 0 and a > MAXI + b { fail("integer overflow") }
    if b > 0 and a < MINI + b { fail("integer overflow") }
    return a - b
}

fn cmul(a: int, b: int) -> int {
    let r = 0
    try { r = a * b } catch e { fail("integer overflow") }
    return r
}

fn cneg(a: int) -> int {
    if a == MINI { fail("integer overflow") }
    return -a
}

fn cdiv(a: int, b: int) -> int {
    if b == 0 { fail("division by zero") }
    if b == -1 { return cneg(a) }
    let q = a // b
    if a % b != 0 and (a < 0) != (b < 0) { q = q + 1 }
    return q
}

fn cmod(a: int, b: int) -> int {
    if b == 0 { fail("division by zero") }
    if b == -1 { return 0 }
    return a - b * cdiv(a, b)
}

fn binop(op: str, a: int, b: int) -> int {
    return match op {
        "add" => cadd(a, b)
        "sub" => csub(a, b)
        "mul" => cmul(a, b)
        "div" => cdiv(a, b)
        "mod" => cmod(a, b)
        "eq" => (1 if a == b else 0)
        "lt" => (1 if a < b else 0)
        _ => (1 if a > b else 0)
    }
}

struct VM {
    stack: [int]
    calls: [int]
    mem: [int]
    data: [int]
    dpos: int
    pc: int
    out_any: bool
    out_nl: bool
    halted: bool

    fn step(self, ins: Instr) {
        let st = self.stack
        let n = len(st)
        self.pc = self.pc + 1
        match ins.op {
            "push" => {
                room(n, 1)
                st.append(ins.num)
            }
            "pop" => {
                need(n, 1)
                st.pop()
            }
            "dup" => {
                need(n, 1)
                room(n, 1)
                st.append(st[n - 1])
            }
            "swap" => {
                need(n, 2)
                let a = st[n - 2]
                st[n - 2] = st[n - 1]
                st[n - 1] = a
            }
            "over" => {
                need(n, 2)
                room(n, 1)
                st.append(st[n - 2])
            }
            "rot" => {
                need(n, 3)
                let a = st[n - 3]
                st[n - 3] = st[n - 2]
                st[n - 2] = st[n - 1]
                st[n - 1] = a
            }
            "add" | "sub" | "mul" | "div" | "mod" | "eq" | "lt" | "gt" => {
                need(n, 2)
                let r = binop(ins.op, st[n - 2], st[n - 1])
                st.pop()
                st.pop()
                st.append(r)
            }
            "neg" => {
                need(n, 1)
                let r = cneg(st[n - 1])
                st.pop()
                st.append(r)
            }
            "not" => {
                need(n, 1)
                let r = (1 if st[n - 1] == 0 else 0)
                st.pop()
                st.append(r)
            }
            "depth" => {
                room(n, 1)
                st.append(n)
            }
            "load" => {
                room(n, 1)
                st.append(self.mem[ins.num])
            }
            "store" => {
                need(n, 1)
                let v = st.pop()
                self.mem[ins.num] = v
            }
            "loadi" => {
                need(n, 1)
                let k = st[n - 1]
                check_addr(k)
                let v = self.mem[k]
                st.pop()
                st.append(v)
            }
            "storei" => {
                need(n, 2)
                let k = st[n - 1]
                check_addr(k)
                let v = st[n - 2]
                st.pop()
                st.pop()
                self.mem[k] = v
            }
            "jmp" => {
                self.pc = ins.target
            }
            "jz" => {
                need(n, 1)
                let a = st.pop()
                if a == 0 { self.pc = ins.target }
            }
            "jnz" => {
                need(n, 1)
                let a = st.pop()
                if a != 0 { self.pc = ins.target }
            }
            "call" => {
                if len(self.calls) >= 100 { fail("call stack overflow") }
                self.calls.append(self.pc)
                self.pc = ins.target
            }
            "ret" => {
                if len(self.calls) == 0 { fail("return without call") }
                self.pc = self.calls.pop()
            }
            "print" => {
                need(n, 1)
                let a = st.pop()
                print(a)
                self.out_any = true
                self.out_nl = true
            }
            "emit" => {
                need(n, 1)
                let a = st[n - 1]
                if not (a == 10 or (a >= 32 and a <= 126)) { fail("bad character") }
                st.pop()
                print(chr(a), end="")
                self.out_any = true
                self.out_nl = a == 10
            }
            "read" => {
                if self.dpos >= len(self.data) { fail("end of input") }
                room(n, 1)
                st.append(self.data[self.dpos])
                self.dpos = self.dpos + 1
            }
            "halt" => {
                self.halted = true
            }
            _ => {
            }
        }
    }
}

fn is_letter(c: str) -> bool {
    let o = ord(c)
    return (o >= 65 and o <= 90) or (o >= 97 and o <= 122)
}

fn is_digit(c: str) -> bool {
    let o = ord(c)
    return o >= 48 and o <= 57
}

fn valid_label(s: str) -> bool {
    if s == "" { return false }
    let first = true
    for c in s {
        let ok = is_letter(c) or c == "_"
        if not first { ok = ok or is_digit(c) }
        if not ok { return false }
        first = false
    }
    return true
}

fn all_digits(s: str) -> bool {
    if s == "" { return false }
    for c in s {
        if not is_digit(c) { return false }
    }
    return true
}

fn sig_digits(d: str) -> str {
    let out = ""
    for c in d {
        if out != "" or c != "0" { out = out + c }
    }
    return out
}

fn parse_push(s: str) -> int? {
    let neg = false
    let digits = ""
    let i = 0
    for c in s {
        if i == 0 and c == "-" {
            neg = true
        } else {
            if not is_digit(c) { return none }
            digits = digits + c
        }
        i += 1
    }
    if digits == "" { return none }
    let sig = sig_digits(digits)
    if len(sig) > 19 { return none }
    let lim = "9223372036854775807"
    if neg { lim = "9223372036854775808" }
    if len(sig) == 19 and sig > lim { return none }
    let acc = 0
    for c in sig { acc = acc * 10 - (ord(c) - 48) }
    if neg { return acc }
    return -acc
}

fn parse_cell(s: str) -> int? {
    if not all_digits(s) { return none }
    let sig = sig_digits(s)
    if len(sig) > 3 { return none }
    let acc = 0
    for c in sig { acc = acc * 10 + (ord(c) - 48) }
    if acc > 255 { return none }
    return acc
}

fn tokenize(line: str) -> [str] {
    let toks: [str] = []
    let cur = ""
    for c in line {
        if c == ";" { break }
        if c == " " or c == "\t" {
            if cur != "" {
                toks.append(cur)
                cur = ""
            }
        } else {
            cur = cur + c
        }
    }
    if cur != "" { toks.append(cur) }
    return toks
}

fn label_name(t: str) -> str? {
    let prev = ""
    let body = ""
    for c in t {
        if prev != "" { body = body + prev }
        prev = c
    }
    if prev != ":" { return none }
    return body
}

fn is_jump(op: str) -> bool {
    return op == "jmp" or op == "jz" or op == "jnz" or op == "call"
}

fn instr_error(op: str, nargs: int, arg: str) -> str {
    if op not in ARITY { return "unknown instruction " + op }
    if nargs != ARITY[op] { return "wrong operand count" }
    if op == "push" and parse_push(arg) == none { return "bad operand " + arg }
    if (op == "load" or op == "store") and parse_cell(arg) == none { return "bad operand " + arg }
    if is_jump(op) and not valid_label(arg) { return "bad operand " + arg }
    return ""
}

fn operand_num(op: str, arg: str) -> int {
    if op == "push" { return parse_push(arg) ?? 0 }
    if op == "load" or op == "store" { return parse_cell(arg) ?? 0 }
    return 0
}

fn main() {
    let lines = read_lines()
    let sep = -1
    for i in range(len(lines)) {
        if sep < 0 and lines[i] == "---" { sep = i }
    }
    if sep < 0 { sep = len(lines) }
    let dparts: [str] = []
    for j in range(sep + 1, len(lines)) { dparts.append(lines[j]) }
    let data: [int] = []
    for tok in " ".join(dparts).split() { data.append(int(tok)) }

    # pass 1: per-line syntax and label definitions
    let defined: {str} = set()
    let recs: [Line] = []
    for i in range(sep) {
        let toks = tokenize(lines[i])
        let ln = Line(i + 1, "", false, "", "", "", "")
        let idx = 0
        if len(toks) > 0 {
            let nm = label_name(toks[0])
            if nm != none {
                idx = 1
                let name = nm!
                if not valid_label(name) {
                    ln.err = "bad label"
                } else {
                    if name in defined {
                        ln.err = "duplicate label " + name
                    } else {
                        defined.add(name)
                        ln.label = name
                    }
                }
            }
        }
        if ln.err == "" and idx < len(toks) {
            let op = toks[idx]
            let nargs = len(toks) - idx - 1
            let arg = ""
            if nargs >= 1 { arg = toks[idx + 1] }
            ln.has_instr = true
            ln.op = op
            ln.arg = arg
            ln.err = instr_error(op, nargs, arg)
            if ln.err == "" and is_jump(op) { ln.undef = arg }
        }
        recs.append(ln)
    }

    # pass 2: undefined labels
    for ln in recs {
        if ln.err == "" and ln.undef != "" and ln.undef not in defined {
            ln.err = "undefined label " + ln.undef
        }
    }

    let nbad = 0
    for ln in recs {
        if ln.err != "" {
            nbad += 1
            print(f"error line {ln.no}: {ln.err}")
        }
    }
    if nbad > 0 {
        print(f"failed: {nbad}")
        return
    }

    # build the instruction list and label targets
    let prog: [Instr] = []
    let targets: {str: int} = {}
    let pending: [str] = []
    for ln in recs {
        if ln.label != "" { pending.append(ln.label) }
        if ln.has_instr {
            let ix = len(prog)
            for p in pending { targets[p] = ix }
            pending = []
            prog.append(Instr(ln.op, ln.arg, operand_num(ln.op, ln.arg), -1, ln.no))
        }
    }
    for p in pending { targets[p] = len(prog) }
    for ins in prog {
        if is_jump(ins.op) { ins.target = targets[ins.arg] }
    }

    # run
    let vm = VM([], [], [0] * 256, data, 0, 0, false, false, false)
    let steps = 0
    let maxd = 0
    let err_msg = ""
    let err_line = 0
    let nprog = len(prog)
    while true {
        if vm.halted or vm.pc >= nprog { break }
        let ins = prog[vm.pc]
        if steps >= 100000 {
            err_msg = "step limit"
            err_line = ins.line
            break
        }
        steps += 1
        let bad = ""
        try {
            vm.step(ins)
        } catch e {
            bad = e
        }
        if bad != "" {
            err_msg = bad
            err_line = ins.line
            break
        }
        if len(vm.stack) > maxd { maxd = len(vm.stack) }
    }

    if vm.out_any and not vm.out_nl { print("") }
    if err_msg == "" {
        print("halted")
    } else {
        print(f"error line {err_line}: {err_msg}")
    }
    print(f"steps {steps} max {maxd}")
    let sp: [str] = []
    for v in vm.stack { sp.append(str(v)) }
    if len(sp) == 0 {
        print("stack: empty")
    } else {
        print("stack: " + " ".join(sp))
    }
    let mp: [str] = []
    for k in range(256) {
        if vm.mem[k] != 0 { mp.append(str(k) + "=" + str(vm.mem[k])) }
    }
    if len(mp) == 0 {
        print("memory: empty")
    } else {
        print("memory: " + " ".join(mp))
    }
}
```