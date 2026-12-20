```zepto
# Stack machine: assembler and simulator.

let BMAX: big = big(9223372036854775807)
let BMIN: big = big(-9223372036854775807) - big(1)

let st: [int] = []
let cs: [int] = []
let mem: [int] = []
let inputs: [int] = []
let inpos = 0
let npc = 0
let outparts: [str] = []

let ins_line: [int] = []
let ins_name: [str] = []
let ins_arg: [int] = []
let ins_lab: [str] = []
let labels: {str: int} = {}

fn b2i(b: bool) -> int {
    if b { return 1 }
    return 0
}

fn strip_comment(s: str) -> str {
    let k = s.find(";")
    if k >= 0 { return s[:k] }
    return s
}

fn tokenize(s: str) -> [str] {
    let toks: [str] = []
    let cur = ""
    for c in s {
        if c == " " or c == "\t" {
            if len(cur) > 0 {
                toks.append(cur)
                cur = ""
            }
        } else {
            cur += c
        }
    }
    if len(cur) > 0 { toks.append(cur) }
    return toks
}

fn all_digits(s: str) -> bool {
    if len(s) == 0 { return false }
    for c in s {
        if not (ord(c) >= 48 and ord(c) <= 57) { return false }
    }
    return true
}

fn strip_zeros(d: str) -> str {
    let r = d
    while len(r) > 1 and r[0] == "0" {
        r = r[1:]
    }
    return r
}

fn signed_ok(s: str) -> bool {
    let neg = s.startswith("-")
    let d = s
    if neg { d = s[1:] }
    if not all_digits(d) { return false }
    d = strip_zeros(d)
    if len(d) < 19 { return true }
    if len(d) > 19 { return false }
    let lim = "9223372036854775807"
    if neg { lim = "9223372036854775808" }
    return d <= lim
}

fn byte_ok(s: str) -> bool {
    if not all_digits(s) { return false }
    let d = strip_zeros(s)
    if len(d) > 3 { return false }
    return int(d) <= 255
}

fn valid_label(s: str) -> bool {
    if len(s) == 0 { return false }
    let i = 0
    for c in s {
        let o = ord(c)
        let alpha = (o >= 65 and o <= 90) or (o >= 97 and o <= 122) or o == 95
        let dig = o >= 48 and o <= 57
        if i == 0 and not alpha { return false }
        if not (alpha or dig) { return false }
        i += 1
    }
    return true
}

fn arity(nm: str) -> int {
    return match nm {
        "push" | "load" | "store" | "jmp" | "jz" | "jnz" | "call" => 1
        "pop" | "dup" | "swap" | "over" | "rot" | "add" | "sub" | "mul" | "div" | "mod" | "neg" | "eq" | "lt" | "gt" | "not" | "depth" | "loadi" | "storei" | "ret" | "print" | "emit" | "read" | "halt" => 0
        _ => -1
    }
}

fn pops_of(nm: str) -> int {
    return match nm {
        "pop" | "dup" | "neg" | "not" | "store" | "loadi" | "jz" | "jnz" | "print" | "emit" => 1
        "swap" | "over" | "add" | "sub" | "mul" | "div" | "mod" | "eq" | "lt" | "gt" | "storei" => 2
        "rot" => 3
        _ => 0
    }
}

fn check_instr(nm: str, ops: [str]) -> str {
    let ar = arity(nm)
    if ar < 0 { return "unknown instruction " + nm }
    if len(ops) != ar { return "wrong operand count" }
    if nm == "push" {
        if not signed_ok(ops[0]) { return "bad operand " + ops[0] }
    }
    if nm == "load" or nm == "store" {
        if not byte_ok(ops[0]) { return "bad operand " + ops[0] }
    }
    if nm == "jmp" or nm == "jz" or nm == "jnz" or nm == "call" {
        if not valid_label(ops[0]) { return "bad operand " + ops[0] }
    }
    return ""
}

fn run_one(pc: int) -> str {
    let nm = ins_name[pc]
    let arg = ins_arg[pc]
    let s = len(st)
    let pops = pops_of(nm)
    npc = pc + 1
    if s < pops { return "stack underflow" }
    let x = 0
    let y = 0
    let z = 0
    if s >= 1 { x = st[s - 1] }
    if s >= 2 { y = st[s - 2] }
    if s >= 3 { z = st[s - 3] }
    let out: [int] = []
    if nm == "push" {
        out = [arg]
    } elif nm == "dup" {
        out = [x, x]
    } elif nm == "swap" {
        out = [x, y]
    } elif nm == "over" {
        out = [y, x, y]
    } elif nm == "rot" {
        out = [y, x, z]
    } elif nm == "add" {
        let r = big(y) + big(x)
        if r > BMAX or r < BMIN { return "integer overflow" }
        out = [int(r)]
    } elif nm == "sub" {
        let r = big(y) - big(x)
        if r > BMAX or r < BMIN { return "integer overflow" }
        out = [int(r)]
    } elif nm == "mul" {
        let r = big(y) * big(x)
        if r > BMAX or r < BMIN { return "integer overflow" }
        out = [int(r)]
    } elif nm == "div" {
        if x == 0 { return "division by zero" }
        let r = trunc_div(big(y), big(x))
        if r > BMAX or r < BMIN { return "integer overflow" }
        out = [int(r)]
    } elif nm == "mod" {
        if x == 0 { return "division by zero" }
        let r = trunc_mod(big(y), big(x))
        out = [int(r)]
    } elif nm == "neg" {
        let r = -big(x)
        if r > BMAX or r < BMIN { return "integer overflow" }
        out = [int(r)]
    } elif nm == "eq" {
        out = [b2i(y == x)]
    } elif nm == "lt" {
        out = [b2i(y < x)]
    } elif nm == "gt" {
        out = [b2i(y > x)]
    } elif nm == "not" {
        out = [b2i(x == 0)]
    } elif nm == "depth" {
        out = [s]
    } elif nm == "load" {
        out = [mem[arg]]
    } elif nm == "store" {
        mem[arg] = x
    } elif nm == "loadi" {
        if x < 0 or x > 255 { return "bad address" }
        out = [mem[x]]
    } elif nm == "storei" {
        if x < 0 or x > 255 { return "bad address" }
        mem[x] = y
    } elif nm == "jmp" {
        npc = arg
    } elif nm == "jz" {
        if x == 0 { npc = arg }
    } elif nm == "jnz" {
        if x != 0 { npc = arg }
    } elif nm == "call" {
        if len(cs) >= 100 { return "call stack overflow" }
        cs.append(pc + 1)
        npc = arg
    } elif nm == "ret" {
        if len(cs) == 0 { return "return without call" }
        npc = cs.pop()
    } elif nm == "print" {
        outparts.append(str(x) + "\n")
    } elif nm == "emit" {
        if x != 10 and (x < 32 or x > 126) { return "bad character" }
        outparts.append(chr(x))
    } elif nm == "read" {
        if inpos >= len(inputs) { return "end of input" }
        out = [inputs[inpos]]
    }
    if s - pops + len(out) > 1000 { return "stack overflow" }
    for j in range(pops) {
        st.pop()
    }
    for v in out {
        st.append(v)
    }
    if nm == "read" { inpos += 1 }
    return ""
}

fn main() {
    let raw = read_all().split("\n")
    let lines: [str] = []
    for r in raw {
        if r.endswith("\r") {
            lines.append(r[:len(r) - 1])
        } else {
            lines.append(r)
        }
    }
    let sep = len(lines)
    for i in range(len(lines)) {
        if sep == len(lines) and lines[i] == "---" { sep = i }
    }
    let inp_text = ""
    if sep < len(lines) {
        inp_text = " ".join(lines[sep + 1:])
    }
    for t in inp_text.split() {
        inputs.append(int(t))
    }

    # Pass 1: parse lines, define labels, check syntax of each line.
    let nlines = sep
    let line_err: [str] = []
    for i in range(nlines) {
        line_err.append("")
    }
    for li in range(nlines) {
        let toks = tokenize(strip_comment(lines[li]))
        if len(toks) == 0 { continue }
        let pos = 0
        let err = ""
        if toks[0].endswith(":") {
            let name = toks[0][:len(toks[0]) - 1]
            pos = 1
            if not valid_label(name) {
                err = "bad label"
            } elif name in labels {
                err = "duplicate label " + name
            } else {
                labels[name] = len(ins_name)
            }
        }
        if pos < len(toks) {
            let nm = toks[pos]
            let ops = toks[pos + 1:]
            if err == "" { err = check_instr(nm, ops) }
            let arg = 0
            let lab = ""
            if err == "" {
                if nm == "push" or nm == "load" or nm == "store" {
                    arg = int(ops[0])
                } elif nm == "jmp" or nm == "jz" or nm == "jnz" or nm == "call" {
                    lab = ops[0]
                }
            }
            ins_line.append(li)
            ins_name.append(nm)
            ins_arg.append(arg)
            ins_lab.append(lab)
        }
        line_err[li] = err
    }

    # Pass 2: resolve jump targets and check that labels exist.
    for i in range(len(ins_name)) {
        let li = ins_line[i]
        if line_err[li] == "" and ins_lab[i] != "" {
            if ins_lab[i] in labels {
                ins_arg[i] = labels[ins_lab[i]]
            } else {
                line_err[li] = "undefined label " + ins_lab[i]
            }
        }
    }

    let bad = 0
    for i in range(nlines) {
        if line_err[i] != "" {
            bad += 1
            print("error line " + str(i + 1) + ": " + line_err[i])
        }
    }
    if bad > 0 {
        print("failed: " + str(bad))
        return
    }

    # Run the program.
    mem = [0] * 256
    let n = len(ins_name)
    let pc = 0
    let steps = 0
    let maxd = 0
    let result = "halted"
    while pc < n {
        if steps >= 100000 {
            result = "error line " + str(ins_line[pc] + 1) + ": step limit"
            break
        }
        steps += 1
        let nm = ins_name[pc]
        let e = run_one(pc)
        if e != "" {
            result = "error line " + str(ins_line[pc] + 1) + ": " + e
            break
        }
        if nm == "halt" { break }
        if len(st) > maxd { maxd = len(st) }
        pc = npc
    }

    # Output.
    let text = "".join(outparts)
    if len(text) > 0 and not text.endswith("\n") {
        text += "\n"
    }
    print(text, end="")
    print(result)
    print("steps " + str(steps) + " max " + str(maxd))
    if len(st) == 0 {
        print("stack: empty")
    } else {
        print("stack: " + " ".join([str(v) for v in st]))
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
        print("memory: " + " ".join(mparts))
    }
}
```