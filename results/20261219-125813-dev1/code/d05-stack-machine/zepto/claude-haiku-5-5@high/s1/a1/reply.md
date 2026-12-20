```zepto
struct Line {
    lineno: int
    has_label: bool
    label: str
    name: str
    ops: [str]
}

struct Instr {
    op: str
    arg: int
    line: int
}

fn tokenize(s: str) -> [str] {
    let out: [str] = []
    for p in s.replace("\t", " ").split(" ") {
        if len(p) > 0 {
            out.append(p)
        }
    }
    return out
}

fn strip_comment(s: str) -> str {
    let p = s.find(";")
    if p >= 0 {
        return s[0:p]
    }
    return s
}

fn is_start_code(o: int) -> bool {
    return (o >= 65 and o <= 90) or (o >= 97 and o <= 122) or o == 95
}

fn is_name_code(o: int) -> bool {
    return (o >= 65 and o <= 90) or (o >= 97 and o <= 122) or o == 95 or (o >= 48 and o <= 57)
}

fn valid_label(s: str) -> bool {
    if len(s) == 0 {
        return false
    }
    if not is_start_code(ord(s[0])) {
        return false
    }
    for c in s {
        if not is_name_code(ord(c)) {
            return false
        }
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

fn strip_zeros(d: str) -> str {
    let i = 0
    while i < len(d) - 1 and d[i] == "0" {
        i += 1
    }
    return d[i:len(d)]
}

fn valid_push(s: str) -> bool {
    let neg = len(s) > 0 and s[0] == "-"
    let d = s
    if neg {
        d = s[1:len(s)]
    }
    if not is_digits(d) {
        return false
    }
    d = strip_zeros(d)
    if len(d) > 19 {
        return false
    }
    if len(d) == 19 {
        let lim = "9223372036854775807"
        if neg {
            lim = "9223372036854775808"
        }
        if d > lim {
            return false
        }
    }
    return true
}

fn to_lit(s: str) -> int {
    if len(s) > 0 and s[0] == "-" {
        return int("-" + strip_zeros(s[1:len(s)]))
    }
    return int(strip_zeros(s))
}

fn valid_cell(s: str) -> bool {
    if not is_digits(s) {
        return false
    }
    let d = strip_zeros(s)
    if len(d) > 3 {
        return false
    }
    return int(d) <= 255
}

fn check_instr(name: str, ops: [str], labels: {str: int}) -> str {
    let is_one = (name in ["push", "load", "store", "jmp", "jz", "jnz", "call"])
    let is_zero = (name in ["pop", "dup", "swap", "over", "rot", "add", "sub", "mul", "div", "mod", "neg", "eq", "lt", "gt", "not", "depth", "loadi", "storei", "ret", "print", "emit", "read", "halt"])
    if not is_one and not is_zero {
        return "unknown instruction " + name
    }
    let want = 0
    if is_one {
        want = 1
    }
    if len(ops) != want {
        return "wrong operand count"
    }
    if want == 0 {
        return ""
    }
    let a = ops[0]
    if name == "push" {
        if not valid_push(a) {
            return "bad operand " + a
        }
        return ""
    }
    if name == "load" or name == "store" {
        if not valid_cell(a) {
            return "bad operand " + a
        }
        return ""
    }
    if not valid_label(a) {
        return "bad operand " + a
    }
    if not (a in labels) {
        return "undefined label " + a
    }
    return ""
}

fn need_of(op: str) -> int {
    return match op {
        "pop" | "dup" | "neg" | "not" | "store" | "loadi" | "jz" | "jnz" | "print" | "emit" => 1
        "swap" | "over" | "add" | "sub" | "mul" | "div" | "mod" | "eq" | "lt" | "gt" | "storei" => 2
        "rot" => 3
        _ => 0
    }
}

fn main() {
    let allines = read_lines()
    let n_all = len(allines)
    let psplit = n_all
    let i = 0
    while i < n_all {
        if allines[i] == "---" {
            psplit = i
            break
        }
        i += 1
    }

    # parse program lines
    let lines: [Line] = []
    let idx = 0
    while idx < psplit {
        let toks = tokenize(strip_comment(allines[idx]))
        let hl = false
        let lab = ""
        let k = 0
        if len(toks) > 0 and toks[0].endswith(":") {
            hl = true
            lab = toks[0][0:len(toks[0]) - 1]
            k = 1
        }
        let name = ""
        let ops: [str] = []
        if k < len(toks) {
            name = toks[k]
            ops = toks[k + 1:len(toks)]
        }
        lines.append(Line(lineno=idx + 1, has_label=hl, label=lab, name=name, ops=ops))
        idx += 1
    }

    # labels and duplicates
    let labels: {str: int} = {}
    let dups: [bool] = []
    let cnt = 0
    for L in lines {
        let d = false
        if L.has_label and valid_label(L.label) {
            if L.label in labels {
                d = true
            } else {
                labels[L.label] = cnt
            }
        }
        dups.append(d)
        if L.name != "" {
            cnt += 1
        }
    }

    # errors
    let report: [str] = []
    let nerr = 0
    let j = 0
    while j < len(lines) {
        let L = lines[j]
        let e = ""
        if L.has_label and not valid_label(L.label) {
            e = "bad label"
        } else if dups[j] {
            e = "duplicate label " + L.label
        } else if L.name != "" {
            e = check_instr(L.name, L.ops, labels)
        }
        if e != "" {
            report.append("error line " + str(L.lineno) + ": " + e)
            nerr += 1
        }
        j += 1
    }
    if nerr > 0 {
        for r in report {
            print(r)
        }
        print("failed: " + str(nerr))
        return
    }

    # build instructions
    let instrs: [Instr] = []
    for L in lines {
        if L.name != "" {
            let arg = 0
            if L.name == "push" {
                arg = to_lit(L.ops[0])
            } else if L.name == "load" or L.name == "store" {
                arg = int(strip_zeros(L.ops[0]))
            } else if (L.name in ["jmp", "jz", "jnz", "call"]) {
                arg = labels[L.ops[0]]
            }
            instrs.append(Instr(op=L.name, arg=arg, line=L.lineno))
        }
    }

    # input data
    let data: [int] = []
    let j2 = psplit + 1
    while j2 < n_all {
        for tok in allines[j2].split() {
            data.append(int(tok))
        }
        j2 += 1
    }

    # machine
    let stack: [int] = []
    let calls: [int] = []
    let mem: [int] = []
    for _ in range(256) {
        mem.append(0)
    }
    let min_int = -9223372036854775807 - 1
    let out: [str] = []
    let pc = 0
    let steps = 0
    let maxd = 0
    let dpos = 0
    let n = len(instrs)
    let status = ""

    while true {
        if pc >= n {
            status = "halted"
            break
        }
        if steps >= 100000 {
            status = "error line " + str(instrs[pc].line) + ": step limit"
            break
        }
        let ins = instrs[pc]
        let op = ins.op
        let sz = len(stack)
        let err = ""
        let nxt = pc + 1
        let halting = false
        steps += 1

        if sz < need_of(op) {
            err = "stack underflow"
        } else if op == "push" {
            if sz >= 1000 {
                err = "stack overflow"
            } else {
                stack.append(ins.arg)
            }
        } else if op == "pop" {
            stack.pop()
        } else if op == "dup" {
            if sz >= 1000 {
                err = "stack overflow"
            } else {
                stack.append(stack[sz - 1])
            }
        } else if op == "swap" {
            let t = stack[sz - 1]
            stack[sz - 1] = stack[sz - 2]
            stack[sz - 2] = t
        } else if op == "over" {
            if sz >= 1000 {
                err = "stack overflow"
            } else {
                stack.append(stack[sz - 2])
            }
        } else if op == "rot" {
            let ra = stack[sz - 3]
            let rb = stack[sz - 2]
            let rc = stack[sz - 1]
            stack[sz - 3] = rb
            stack[sz - 2] = rc
            stack[sz - 1] = ra
        } else if op == "add" or op == "sub" or op == "mul" {
            let a = stack[sz - 2]
            let b = stack[sz - 1]
            let r = 0
            try {
                if op == "add" {
                    r = a + b
                } else if op == "sub" {
                    r = a - b
                } else {
                    r = a * b
                }
            } catch e {
                err = "integer overflow"
            }
            if err == "" {
                stack.pop()
                stack[sz - 2] = r
            }
        } else if op == "div" or op == "mod" {
            let a = stack[sz - 2]
            let b = stack[sz - 1]
            let r = 0
            if b == 0 {
                err = "division by zero"
            } else if b == -1 {
                if op == "mod" {
                    r = 0
                } else if a == min_int {
                    err = "integer overflow"
                } else {
                    r = -a
                }
            } else {
                let q = a // b
                let m = a % b
                if m != 0 and ((a < 0) != (b < 0)) {
                    q = q + 1
                    m = m - b
                }
                if op == "div" {
                    r = q
                } else {
                    r = m
                }
            }
            if err == "" {
                stack.pop()
                stack[sz - 2] = r
            }
        } else if op == "neg" {
            let a = stack[sz - 1]
            if a == min_int {
                err = "integer overflow"
            } else {
                stack[sz - 1] = -a
            }
        } else if op == "eq" or op == "lt" or op == "gt" {
            let a = stack[sz - 2]
            let b = stack[sz - 1]
            let t = false
            if op == "eq" {
                t = (a == b)
            } else if op == "lt" {
                t = (a < b)
            } else {
                t = (a > b)
            }
            stack.pop()
            if t {
                stack[sz - 2] = 1
            } else {
                stack[sz - 2] = 0
            }
        } else if op == "not" {
            if stack[sz - 1] == 0 {
                stack[sz - 1] = 1
            } else {
                stack[sz - 1] = 0
            }
        } else if op == "depth" {
            if sz >= 1000 {
                err = "stack overflow"
            } else {
                stack.append(sz)
            }
        } else if op == "load" {
            if sz >= 1000 {
                err = "stack overflow"
            } else {
                stack.append(mem[ins.arg])
            }
        } else if op == "store" {
            let v = stack.pop()
            mem[ins.arg] = v
        } else if op == "loadi" {
            let k = stack[sz - 1]
            if k < 0 or k > 255 {
                err = "bad address"
            } else {
                stack[sz - 1] = mem[k]
            }
        } else if op == "storei" {
            let v = stack[sz - 2]
            let k = stack[sz - 1]
            if k < 0 or k > 255 {
                err = "bad address"
            } else {
                stack.pop()
                stack.pop()
                mem[k] = v
            }
        } else if op == "jmp" {
            nxt = ins.arg
        } else if op == "jz" {
            let v = stack.pop()
            if v == 0 {
                nxt = ins.arg
            }
        } else if op == "jnz" {
            let v = stack.pop()
            if v != 0 {
                nxt = ins.arg
            }
        } else if op == "call" {
            if len(calls) >= 100 {
                err = "call stack overflow"
            } else {
                calls.append(pc + 1)
                nxt = ins.arg
            }
        } else if op == "ret" {
            if len(calls) == 0 {
                err = "return without call"
            } else {
                nxt = calls.pop()
            }
        } else if op == "print" {
            let v = stack.pop()
            out.append(str(v) + "\n")
        } else if op == "emit" {
            let v = stack[sz - 1]
            if v == 10 or (v >= 32 and v <= 126) {
                stack.pop()
                out.append(chr(v))
            } else {
                err = "bad character"
            }
        } else if op == "read" {
            if dpos >= len(data) {
                err = "end of input"
            } else if sz >= 1000 {
                err = "stack overflow"
            } else {
                stack.append(data[dpos])
                dpos += 1
            }
        } else if op == "halt" {
            halting = true
        }

        if err != "" {
            status = "error line " + str(ins.line) + ": " + err
            break
        }
        if len(stack) > maxd {
            maxd = len(stack)
        }
        if halting {
            status = "halted"
            break
        }
        pc = nxt
    }

    let text = "".join(out)
    if len(text) > 0 and not text.endswith("\n") {
        text = text + "\n"
    }
    print(text, end="")
    print(status)
    print("steps " + str(steps) + " max " + str(maxd))
    if len(stack) == 0 {
        print("stack: empty")
    } else {
        let sparts: [str] = []
        for v in stack {
            sparts.append(str(v))
        }
        let sp = " "
        print("stack: " + sp.join(sparts))
    }
    let mparts: [str] = []
    for k in range(256) {
        if mem[k] != 0 {
            mparts.append(str(k) + "=" + str(mem[k]))
        }
    }
    if len(mparts) == 0 {
        print("memory: empty")
    } else {
        let sp2 = " "
        print("memory: " + sp2.join(mparts))
    }
}
```