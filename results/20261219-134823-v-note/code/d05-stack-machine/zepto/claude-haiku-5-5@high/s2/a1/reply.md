This is a single-file assembler and simulator. I haven't compiled or run it, so it may need small syntax adjustments.

```zepto
struct Line { no: int, label: str = "", name: str = "", arg: str = "", err: str = "" }
struct Ins { op: str, arg: int = 0, lab: str = "", target: int = 0, line: int = 0 }
struct Machine {
    stack: [int] = []
    mem: [int] = []
    calls: [int] = []
    pc: int = 0
    inp: int = 0
    data: [int] = []
    parts: [str] = []
}

let MIN_INT = -9223372036854775807 - 1

fn b2i(c: bool) -> int {
    if c {
        return 1
    }
    return 0
}

fn valid_label(s: str) -> bool {
    if len(s) == 0 {
        return false
    }
    let i = 0
    for c in s.bytes() {
        let alpha = (c >= 65 and c <= 90) or (c >= 97 and c <= 122) or c == 95
        let digit = c >= 48 and c <= 57
        if i == 0 and not alpha {
            return false
        }
        if not alpha and not digit {
            return false
        }
        i += 1
    }
    return true
}

fn valid_int(s: str) -> bool {
    let d = s
    let neg = false
    if len(d) > 0 and d[0] == "-" {
        neg = true
        d = d[1:]
    }
    if len(d) == 0 {
        return false
    }
    for c in d.bytes() {
        if c < 48 or c > 57 {
            return false
        }
    }
    let i = 0
    while i < len(d) - 1 and d[i] == "0" {
        i += 1
    }
    d = d[i:]
    if len(d) > 19 {
        return false
    }
    let lim = "9223372036854775807"
    if neg {
        lim = "9223372036854775808"
    }
    if len(d) == 19 and d > lim {
        return false
    }
    return true
}

fn valid_cell(s: str) -> bool {
    if len(s) == 0 {
        return false
    }
    let v = 0
    for c in s.bytes() {
        if c < 48 or c > 57 {
            return false
        }
        v = v * 10 + (c - 48)
        if v > 255 {
            return false
        }
    }
    return true
}

fn arity(op: str) -> int {
    return match op {
        "push" | "load" | "store" | "jmp" | "jz" | "jnz" | "call" => 1
        "pop" | "dup" | "swap" | "over" | "rot" | "add" | "sub" | "mul" | "div" | "mod" | "neg" | "eq" | "lt" | "gt" | "not" | "depth" | "loadi" | "storei" | "ret" | "print" | "emit" | "read" | "halt" => 0
        _ => -1
    }
}

fn check_instr(toks: [str]) -> str {
    let op = toks[0]
    let ar = arity(op)
    if ar < 0 {
        return "unknown instruction " + op
    }
    if len(toks) - 1 != ar {
        return "wrong operand count"
    }
    if ar == 0 {
        return ""
    }
    let x = toks[1]
    let good = false
    if op == "push" {
        good = valid_int(x)
    } elif op == "load" or op == "store" {
        good = valid_cell(x)
    } else {
        good = valid_label(x)
    }
    if not good {
        return "bad operand " + x
    }
    return ""
}

fn is_jump(op: str) -> bool {
    return op == "jmp" or op == "jz" or op == "jnz" or op == "call"
}

fn need_of(op: str) -> int {
    return match op {
        "push" | "depth" | "load" | "read" | "jmp" | "call" | "ret" | "halt" => 0
        "rot" => 3
        "pop" | "dup" | "neg" | "not" | "loadi" | "store" | "jz" | "jnz" | "print" | "emit" => 1
        _ => 2
    }
}

fn execute(m: Machine, ins: Ins) -> str {
    let st = m.stack
    let sz = len(st)
    let op = ins.op
    let need = need_of(op)
    if sz < need {
        return "stack underflow"
    }
    let args = st[sz - need:]
    let a = 0
    let b = 0
    let c = 0
    if need >= 1 {
        a = args[0]
    }
    if need >= 2 {
        b = args[1]
    }
    if need >= 3 {
        c = args[2]
    }
    let out: [int] = []
    let nxt = m.pc + 1
    let r = 0
    if op == "push" {
        out = [ins.arg]
    } elif op == "dup" {
        out = [a, a]
    } elif op == "swap" {
        out = [b, a]
    } elif op == "over" {
        out = [a, b, a]
    } elif op == "rot" {
        out = [b, c, a]
    } elif op == "add" {
        try {
            r = a + b
        } catch e {
            return "integer overflow"
        }
        out = [r]
    } elif op == "sub" {
        try {
            r = a - b
        } catch e {
            return "integer overflow"
        }
        out = [r]
    } elif op == "mul" {
        try {
            r = a * b
        } catch e {
            return "integer overflow"
        }
        out = [r]
    } elif op == "div" {
        if b == 0 {
            return "division by zero"
        }
        if a == MIN_INT and b == -1 {
            return "integer overflow"
        }
        out = [trunc_div(a, b)]
    } elif op == "mod" {
        if b == 0 {
            return "division by zero"
        }
        if b == -1 {
            out = [0]
        } else {
            out = [trunc_mod(a, b)]
        }
    } elif op == "neg" {
        if a == MIN_INT {
            return "integer overflow"
        }
        out = [-a]
    } elif op == "eq" {
        out = [b2i(a == b)]
    } elif op == "lt" {
        out = [b2i(a < b)]
    } elif op == "gt" {
        out = [b2i(a > b)]
    } elif op == "not" {
        out = [b2i(a == 0)]
    } elif op == "depth" {
        out = [sz]
    } elif op == "load" {
        out = [m.mem[ins.arg]]
    } elif op == "store" {
        m.mem[ins.arg] = a
    } elif op == "loadi" {
        if a < 0 or a > 255 {
            return "bad address"
        }
        out = [m.mem[a]]
    } elif op == "storei" {
        if b < 0 or b > 255 {
            return "bad address"
        }
        m.mem[b] = a
    } elif op == "jmp" {
        nxt = ins.target
    } elif op == "jz" {
        if a == 0 {
            nxt = ins.target
        }
    } elif op == "jnz" {
        if a != 0 {
            nxt = ins.target
        }
    } elif op == "call" {
        if len(m.calls) >= 100 {
            return "call stack overflow"
        }
        m.calls.append(m.pc + 1)
        nxt = ins.target
    } elif op == "ret" {
        if len(m.calls) == 0 {
            return "return without call"
        }
        nxt = m.calls.pop()
    } elif op == "print" {
        m.parts.append(str(a) + "\n")
    } elif op == "emit" {
        if a != 10 and (a < 32 or a > 126) {
            return "bad character"
        }
        m.parts.append(chr(a))
    } elif op == "read" {
        if m.inp >= len(m.data) {
            return "end of input"
        }
        if sz + 1 > 1000 {
            return "stack overflow"
        }
        out = [m.data[m.inp]]
        m.inp = m.inp + 1
    }
    if sz - need + len(out) > 1000 {
        return "stack overflow"
    }
    for _ in range(need) {
        st.pop()
    }
    for v in out {
        st.append(v)
    }
    m.pc = nxt
    return ""
}

fn main() {
    let lines = read_lines()
    let sep = -1
    for i, l in enumerate(lines) {
        if l == "---" {
            sep = i
            break
        }
    }
    if sep < 0 {
        sep = len(lines)
    }
    let prog_lines = lines[0:sep]
    let rest_lines: [str] = []
    if sep + 1 < len(lines) {
        rest_lines = lines[sep + 1:]
    }
    let data: [int] = []
    for t in " ".join(rest_lines).split() {
        data.append(int(t))
    }

    # pass 1: split lines, find label definitions and syntax errors
    let parsed: [Line] = []
    let defined: {str} = set()
    for i, raw in enumerate(prog_lines) {
        let text = raw
        let semi = text.find(";")
        if semi >= 0 {
            text = text[0:semi]
        }
        let toks = text.split()
        let ln = Line(no=i + 1)
        let rest = toks
        if len(toks) > 0 and toks[0].endswith(":") {
            let lname = toks[0][0:len(toks[0]) - 1]
            rest = toks[1:]
            if not valid_label(lname) {
                ln.err = "bad label"
            } elif lname in defined {
                ln.err = "duplicate label " + lname
            } else {
                defined.add(lname)
                ln.label = lname
            }
        }
        if len(rest) > 0 {
            ln.name = rest[0]
            if ln.err == "" {
                ln.err = check_instr(rest)
            }
            if len(rest) > 1 {
                ln.arg = rest[1]
            }
        }
        parsed.append(ln)
    }

    # pass 2: undefined labels, label indices, program building
    let labels: {str: int} = {}
    let prog: [Ins] = []
    let nerr = 0
    let errs: [str] = []
    for ln in parsed {
        if ln.label != "" {
            labels[ln.label] = len(prog)
        }
        if ln.err == "" and is_jump(ln.name) and not (ln.arg in defined) {
            ln.err = "undefined label " + ln.arg
        }
        if ln.err != "" {
            nerr += 1
            errs.append(f"error line {ln.no}: {ln.err}")
        } elif ln.name != "" {
            let argi = 0
            if ln.name == "push" or ln.name == "load" or ln.name == "store" {
                argi = int(ln.arg)
            }
            prog.append(Ins(op=ln.name, arg=argi, lab=ln.arg, line=ln.no))
        }
    }

    if nerr > 0 {
        for e in errs {
            print(e)
        }
        print(f"failed: {nerr}")
        return
    }

    for ins in prog {
        if is_jump(ins.op) {
            ins.target = labels[ins.lab]
        }
    }

    # run the machine
    let mem = [0] * 256
    let m = Machine(mem=mem, data=data)
    let n = len(prog)
    let steps = 0
    let maxd = 0
    let status = "halted"
    while m.pc < n {
        let ins = prog[m.pc]
        if steps >= 100000 {
            status = f"error line {ins.line}: step limit"
            break
        }
        steps += 1
        if ins.op == "halt" {
            break
        }
        let err = execute(m, ins)
        if err != "" {
            status = f"error line {ins.line}: {err}"
            break
        }
        if len(m.stack) > maxd {
            maxd = len(m.stack)
        }
    }

    let text = "".join(m.parts)
    if len(text) > 0 and not text.endswith("\n") {
        text = text + "\n"
    }
    print(text, end="")
    print(status)
    print(f"steps {steps} max {maxd}")
    if len(m.stack) == 0 {
        print("stack: empty")
    } else {
        print("stack: " + " ".join([str(v) for v in m.stack]))
    }
    let cells: [str] = []
    for k in range(256) {
        let v = m.mem[k]
        if v != 0 {
            cells.append(f"{k}={v}")
        }
    }
    if len(cells) == 0 {
        print("memory: empty")
    } else {
        print("memory: " + " ".join(cells))
    }
}
```