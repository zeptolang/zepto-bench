```zepto
struct Instr {
    line: int
    name: str
    arg: str
    val: int
    target: int
}

let LO = -9223372036854775807 - 1
let HI = 9223372036854775807
let KNOWN: {str} = {"push", "pop", "dup", "swap", "over", "rot", "add", "sub", "mul", "div", "mod", "neg", "eq", "lt", "gt", "not", "depth", "load", "store", "loadi", "storei", "jmp", "jz", "jnz", "call", "ret", "print", "emit", "read", "halt"}
let ONE: {str} = {"push", "load", "store", "jmp", "jz", "jnz", "call"}
let JUMPS: {str} = {"jmp", "jz", "jnz", "call"}

let stack: [int] = []
let calls: [int] = []
let mem: [int] = [0] * 256
let data: [int] = []
let dpos = 0
let outp: [str] = []
let pc = 0
let npc = 0

fn need_of(name: str) -> int {
    return match name {
        "pop" | "dup" | "neg" | "not" | "store" | "loadi" | "jz" | "jnz" | "print" | "emit" => 1
        "swap" | "over" | "add" | "sub" | "mul" | "div" | "mod" | "eq" | "lt" | "gt" | "storei" => 2
        "rot" => 3
        _ => 0
    }
}

fn strip_zeros(s: str) -> str {
    let i = 0
    while i < len(s) and s[i] == "0" {
        i += 1
    }
    return s[i:len(s)]
}

fn valid_int(s: str) -> bool {
    let d = s
    let neg = false
    if s.startswith("-") {
        neg = true
        d = s[1:len(s)]
    }
    if not d.isdigit() { return false }
    let z = strip_zeros(d)
    if len(z) > 19 { return false }
    if len(z) < 19 { return true }
    if neg { return z <= "9223372036854775808" }
    return z <= "9223372036854775807"
}

fn valid_byte(s: str) -> bool {
    if not s.isdigit() { return false }
    let z = strip_zeros(s)
    if len(z) > 3 { return false }
    if len(z) < 3 { return true }
    return z <= "255"
}

fn is_ident(s: str) -> bool {
    if len(s) == 0 { return false }
    for i in range(len(s)) {
        let c = s[i]
        let ok = ("a" <= c and c <= "z") or ("A" <= c and c <= "Z") or c == "_"
        if i > 0 {
            ok = ok or ("0" <= c and c <= "9")
        }
        if not ok { return false }
    }
    return true
}

fn check_instr(rest: [str], labels: {str: int}) -> str {
    let name = rest[0]
    let args = rest[1:len(rest)]
    if not (name in KNOWN) { return "unknown instruction " + name }
    let want = 0
    if name in ONE { want = 1 }
    if len(args) != want { return "wrong operand count" }
    if want == 0 { return "" }
    let a = args[0]
    if name == "push" {
        if not valid_int(a) { return "bad operand " + a }
    } elif name == "load" or name == "store" {
        if not valid_byte(a) { return "bad operand " + a }
    } else {
        if not is_ident(a) { return "bad operand " + a }
        if not (a in labels) { return "undefined label " + a }
    }
    return ""
}

fn room(k: int) {
    if len(stack) + k > 1000 { fail("stack overflow") }
}

fn replace2(v: int) {
    stack.pop()
    stack.pop()
    stack.append(v)
}

fn checked(r: big) -> int {
    if r < big(LO) or r > big(HI) { fail("integer overflow") }
    return int(r)
}

fn exec(ins: Instr) {
    let name = ins.name
    let n = len(stack)
    if n < need_of(name) { fail("stack underflow") }
    let t = 0
    let s = 0
    let th = 0
    if n >= 1 { t = stack[n - 1] }
    if n >= 2 { s = stack[n - 2] }
    if n >= 3 { th = stack[n - 3] }
    if name == "push" {
        room(1)
        stack.append(ins.val)
    } elif name == "pop" {
        stack.pop()
    } elif name == "dup" {
        room(1)
        stack.append(t)
    } elif name == "swap" {
        stack[n - 2] = t
        stack[n - 1] = s
    } elif name == "over" {
        room(1)
        stack.append(s)
    } elif name == "rot" {
        stack[n - 3] = s
        stack[n - 2] = t
        stack[n - 1] = th
    } elif name == "add" {
        replace2(checked(big(s) + big(t)))
    } elif name == "sub" {
        replace2(checked(big(s) - big(t)))
    } elif name == "mul" {
        replace2(checked(big(s) * big(t)))
    } elif name == "div" {
        if t == 0 { fail("division by zero") }
        if s == LO and t == -1 { fail("integer overflow") }
        replace2(trunc_div(s, t))
    } elif name == "mod" {
        if t == 0 { fail("division by zero") }
        if t == -1 {
            replace2(0)
        } else {
            replace2(trunc_mod(s, t))
        }
    } elif name == "neg" {
        if t == LO { fail("integer overflow") }
        stack.pop()
        stack.append(-t)
    } elif name == "eq" {
        replace2(1 if s == t else 0)
    } elif name == "lt" {
        replace2(1 if s < t else 0)
    } elif name == "gt" {
        replace2(1 if s > t else 0)
    } elif name == "not" {
        stack.pop()
        stack.append(1 if t == 0 else 0)
    } elif name == "depth" {
        room(1)
        stack.append(n)
    } elif name == "load" {
        room(1)
        stack.append(mem[ins.val])
    } elif name == "store" {
        mem[ins.val] = t
        stack.pop()
    } elif name == "loadi" {
        if t < 0 or t > 255 { fail("bad address") }
        stack.pop()
        stack.append(mem[t])
    } elif name == "storei" {
        if t < 0 or t > 255 { fail("bad address") }
        mem[t] = s
        stack.pop()
        stack.pop()
    } elif name == "jmp" {
        npc = ins.target
    } elif name == "jz" {
        if t == 0 { npc = ins.target }
        stack.pop()
    } elif name == "jnz" {
        if t != 0 { npc = ins.target }
        stack.pop()
    } elif name == "call" {
        if len(calls) >= 100 { fail("call stack overflow") }
        calls.append(pc + 1)
        npc = ins.target
    } elif name == "ret" {
        if len(calls) == 0 { fail("return without call") }
        npc = calls.pop()
    } elif name == "print" {
        stack.pop()
        outp.append(str(t) + "\n")
    } elif name == "emit" {
        if t != 10 and (t < 32 or t > 126) { fail("bad character") }
        stack.pop()
        outp.append(chr(t))
    } elif name == "read" {
        if dpos >= len(data) { fail("end of input") }
        room(1)
        stack.append(data[dpos])
        dpos += 1
    }
}

fn main() {
    let lines = read_lines()
    let sep = len(lines)
    let i = 0
    while i < len(lines) {
        if lines[i] == "---" {
            sep = i
            break
        }
        i += 1
    }
    let progl: [str] = lines[0:sep]
    for j in range(sep + 1, len(lines)) {
        for t in lines[j].split() {
            data.append(int(t))
        }
    }

    let P = len(progl)
    let restss: [[str]] = []
    let lineErr: [str] = []
    let labels: {str: int} = {}
    let cnt = 0
    for k in range(P) {
        let body = progl[k]
        let semi = body.find(";")
        if semi >= 0 { body = body[0:semi] }
        let toks = body.split()
        let start = 0
        lineErr.append("")
        if len(toks) > 0 and toks[0].endswith(":") {
            start = 1
            let name = toks[0].removesuffix(":")
            if not is_ident(name) {
                lineErr[k] = "bad label"
            } elif name in labels {
                lineErr[k] = "duplicate label " + name
            } else {
                labels[name] = cnt
            }
        }
        let rest = toks[start:len(toks)]
        restss.append(rest)
        if len(rest) > 0 { cnt += 1 }
    }

    for k in range(P) {
        if lineErr[k] == "" and len(restss[k]) > 0 {
            lineErr[k] = check_instr(restss[k], labels)
        }
    }

    let K = 0
    for k in range(P) {
        if lineErr[k] != "" {
            K += 1
            print(f"error line {k + 1}: {lineErr[k]}")
        }
    }
    if K > 0 {
        print(f"failed: {K}")
        return
    }

    let instrs: [Instr] = []
    for k in range(P) {
        let rest = restss[k]
        if len(rest) > 0 {
            let name = rest[0]
            let arg = ""
            if len(rest) > 1 { arg = rest[1] }
            let val = 0
            let target = 0
            if name == "push" or name == "load" or name == "store" {
                val = int(arg)
            } elif name in JUMPS {
                target = labels[arg]
            }
            instrs.append(Instr(k + 1, name, arg, val, target))
        }
    }

    let count = len(instrs)
    let steps = 0
    let maxd = 0
    let halted_ok = false
    let err_msg = ""
    let err_line = 0
    while true {
        if pc >= count {
            halted_ok = true
            break
        }
        let ins = instrs[pc]
        if steps >= 100000 {
            err_msg = "step limit"
            err_line = ins.line
            break
        }
        steps += 1
        if ins.name == "halt" {
            halted_ok = true
            break
        }
        npc = pc + 1
        try {
            exec(ins)
        } catch e {
            err_msg = e
            err_line = ins.line
        }
        if err_msg != "" { break }
        pc = npc
        if len(stack) > maxd { maxd = len(stack) }
    }

    let text = "".join(outp)
    if len(text) > 0 and not text.endswith("\n") {
        text += "\n"
    }
    print(text, end="")
    if halted_ok {
        print("halted")
    } else {
        print(f"error line {err_line}: {err_msg}")
    }
    print(f"steps {steps} max {maxd}")
    if len(stack) == 0 {
        print("stack: empty")
    } else {
        print("stack: " + " ".join([str(v) for v in stack]))
    }
    let cells: [str] = []
    for k in range(256) {
        if mem[k] != 0 {
            cells.append(f"{k}={mem[k]}")
        }
    }
    if len(cells) == 0 {
        print("memory: empty")
    } else {
        print("memory: " + " ".join(cells))
    }
}
```