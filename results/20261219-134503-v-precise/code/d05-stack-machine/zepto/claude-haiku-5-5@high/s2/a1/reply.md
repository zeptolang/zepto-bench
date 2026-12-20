```zepto
# Stack machine: assembler and simulator

let MIN_I = -9223372036854775807 - 1
let MAX_I = 9223372036854775807
let ONE_ARGS = {"push", "load", "store", "jmp", "jz", "jnz", "call"}
let ZERO_ARGS = {"pop", "dup", "swap", "over", "rot", "add", "sub", "mul", "div", "mod", "neg", "eq", "lt", "gt", "not", "depth", "loadi", "storei", "ret", "print", "emit", "read", "halt"}

let stack: [int] = []
let calls: [int] = []
let mem: [int] = [0] * 256
let inp: [int] = []
let ipos = 0
let npc = 0
let need_nl = false
let ins_name: [str] = []
let ins_arg: [int] = []
let ins_line: [int] = []
let lab_has: [bool] = []
let lab_name: [str] = []
let rests: [[str]] = []
let label_target: {str: int} = {}
let first_line: {str: int} = {}

fn tokenize(line: str) -> [str] {
    let s = line
    let k = s.find(";")
    if k >= 0 {
        s = s[0:k]
    }
    let out: [str] = []
    for t in s.replace("\t", " ").split(" ") {
        if t != "" {
            out.append(t)
        }
    }
    return out
}

fn is_valid_label(s: str) -> bool {
    let bs = s.bytes()
    if len(bs) == 0 {
        return false
    }
    for i in range(len(bs)) {
        let b = bs[i]
        let alpha = (b >= 65 and b <= 90) or (b >= 97 and b <= 122) or b == 95
        let digit = b >= 48 and b <= 57
        if not (alpha or (i > 0 and digit)) {
            return false
        }
    }
    return true
}

fn canon(d: str) -> str {
    let z = 0
    while z < len(d) - 1 and d[z] == "0" {
        z += 1
    }
    return d[z:]
}

fn push_ok(x: str) -> bool {
    let neg = x.startswith("-")
    let d = x
    if neg {
        d = x[1:]
    }
    if len(d) == 0 or not d.isdigit() {
        return false
    }
    let c = canon(d)
    if len(c) > 19 {
        return false
    }
    if len(c) < 19 {
        return true
    }
    if neg {
        return c <= "9223372036854775808"
    }
    return c <= "9223372036854775807"
}

fn push_val(x: str) -> int {
    let neg = x.startswith("-")
    let d = x
    if neg {
        d = x[1:]
    }
    let c = canon(d)
    if neg {
        return int("-" + c)
    }
    return int(c)
}

fn cell_ok(x: str) -> bool {
    if not x.isdigit() {
        return false
    }
    let c = canon(x)
    if len(c) > 3 {
        return false
    }
    return int(c) <= 255
}

fn cell_val(x: str) -> int {
    return int(canon(x))
}

fn check_line(i: int) -> str {
    if lab_has[i] {
        let name = lab_name[i]
        if not is_valid_label(name) {
            return "bad label"
        }
        if first_line[name] != i {
            return "duplicate label " + name
        }
    }
    let rest = rests[i]
    if len(rest) == 0 {
        return ""
    }
    let op = rest[0]
    let nargs = len(rest) - 1
    if op in ONE_ARGS {
        if nargs != 1 {
            return "wrong operand count"
        }
    } elif op in ZERO_ARGS {
        if nargs != 0 {
            return "wrong operand count"
        }
    } else {
        return "unknown instruction " + op
    }
    if nargs == 0 {
        return ""
    }
    let x = rest[1]
    if op == "push" {
        if not push_ok(x) {
            return "bad operand " + x
        }
    } elif op == "load" or op == "store" {
        if not cell_ok(x) {
            return "bad operand " + x
        }
    } else {
        if not is_valid_label(x) {
            return "bad operand " + x
        }
        if x not in label_target {
            return "undefined label " + x
        }
    }
    return ""
}

fn execute(op: str, arg: int) -> str {
    let n = len(stack)
    if op == "push" {
        if n >= 1000 {
            return "stack overflow"
        }
        stack.append(arg)
    } elif op == "pop" {
        if n < 1 {
            return "stack underflow"
        }
        stack.pop()
    } elif op == "dup" {
        if n < 1 {
            return "stack underflow"
        }
        if n >= 1000 {
            return "stack overflow"
        }
        stack.append(stack[n - 1])
    } elif op == "swap" {
        if n < 2 {
            return "stack underflow"
        }
        let t = stack[n - 1]
        stack[n - 1] = stack[n - 2]
        stack[n - 2] = t
    } elif op == "over" {
        if n < 2 {
            return "stack underflow"
        }
        if n >= 1000 {
            return "stack overflow"
        }
        stack.append(stack[n - 2])
    } elif op == "rot" {
        if n < 3 {
            return "stack underflow"
        }
        let x = stack.pop(n - 3)
        stack.append(x)
    } elif op == "add" or op == "sub" or op == "mul" {
        if n < 2 {
            return "stack underflow"
        }
        let x = big(stack[n - 2])
        let y = big(stack[n - 1])
        let r = x + y
        if op == "sub" {
            r = x - y
        }
        if op == "mul" {
            r = x * y
        }
        if r < big(MIN_I) or r > big(MAX_I) {
            return "integer overflow"
        }
        stack.pop()
        stack[n - 2] = int(r)
    } elif op == "div" or op == "mod" {
        if n < 2 {
            return "stack underflow"
        }
        let a = stack[n - 2]
        let b = stack[n - 1]
        if b == 0 {
            return "division by zero"
        }
        let r = 0
        if op == "div" {
            if a == MIN_I and b == -1 {
                return "integer overflow"
            }
            r = trunc_div(a, b)
        } else {
            if b == -1 {
                r = 0
            } else {
                r = trunc_mod(a, b)
            }
        }
        stack.pop()
        stack[n - 2] = r
    } elif op == "neg" {
        if n < 1 {
            return "stack underflow"
        }
        let a = stack[n - 1]
        if a == MIN_I {
            return "integer overflow"
        }
        stack[n - 1] = -a
    } elif op == "eq" or op == "lt" or op == "gt" {
        if n < 2 {
            return "stack underflow"
        }
        let a = stack[n - 2]
        let b = stack[n - 1]
        let t = false
        if op == "eq" {
            t = a == b
        }
        if op == "lt" {
            t = a < b
        }
        if op == "gt" {
            t = a > b
        }
        stack.pop()
        if t {
            stack[n - 2] = 1
        } else {
            stack[n - 2] = 0
        }
    } elif op == "not" {
        if n < 1 {
            return "stack underflow"
        }
        if stack[n - 1] == 0 {
            stack[n - 1] = 1
        } else {
            stack[n - 1] = 0
        }
    } elif op == "depth" {
        if n >= 1000 {
            return "stack overflow"
        }
        stack.append(n)
    } elif op == "load" {
        if n >= 1000 {
            return "stack overflow"
        }
        stack.append(mem[arg])
    } elif op == "store" {
        if n < 1 {
            return "stack underflow"
        }
        mem[arg] = stack.pop()
    } elif op == "loadi" {
        if n < 1 {
            return "stack underflow"
        }
        let k = stack[n - 1]
        if k < 0 or k > 255 {
            return "bad address"
        }
        stack[n - 1] = mem[k]
    } elif op == "storei" {
        if n < 2 {
            return "stack underflow"
        }
        let v = stack[n - 2]
        let k = stack[n - 1]
        if k < 0 or k > 255 {
            return "bad address"
        }
        mem[k] = v
        stack.pop()
        stack.pop()
    } elif op == "jmp" {
        npc = arg
    } elif op == "jz" {
        if n < 1 {
            return "stack underflow"
        }
        let a = stack.pop()
        if a == 0 {
            npc = arg
        }
    } elif op == "jnz" {
        if n < 1 {
            return "stack underflow"
        }
        let a = stack.pop()
        if a != 0 {
            npc = arg
        }
    } elif op == "call" {
        if len(calls) >= 100 {
            return "call stack overflow"
        }
        calls.append(npc)
        npc = arg
    } elif op == "ret" {
        if len(calls) == 0 {
            return "return without call"
        }
        npc = calls.pop()
    } elif op == "print" {
        if n < 1 {
            return "stack underflow"
        }
        let a = stack.pop()
        print(a)
        need_nl = false
    } elif op == "emit" {
        if n < 1 {
            return "stack underflow"
        }
        let a = stack[n - 1]
        if a != 10 and (a < 32 or a > 126) {
            return "bad character"
        }
        stack.pop()
        print(chr(a), end="")
        need_nl = a != 10
    } elif op == "read" {
        if ipos >= len(inp) {
            return "end of input"
        }
        if n >= 1000 {
            return "stack overflow"
        }
        stack.append(inp[ipos])
        ipos += 1
    }
    return ""
}

fn main() {
    let raw = read_lines()
    let prog: [str] = []
    let data: [str] = []
    let seen = false
    for line in raw {
        if seen {
            data.append(line)
        } elif line == "---" {
            seen = true
        } else {
            prog.append(line)
        }
    }

    # Pass 1: labels and rest-of-line tokens
    let icount = 0
    for i in range(len(prog)) {
        let toks = tokenize(prog[i])
        let has = false
        let name = ""
        let rest = toks
        if len(toks) > 0 and toks[0].endswith(":") {
            has = true
            name = toks[0][0:len(toks[0]) - 1]
            rest = toks[1:]
        }
        lab_has.append(has)
        lab_name.append(name)
        rests.append(rest)
        if has and is_valid_label(name) and name not in first_line {
            first_line[name] = i
            label_target[name] = icount
        }
        if len(rest) > 0 {
            icount += 1
        }
    }

    # Pass 2: static errors
    let err_lines: [int] = []
    let err_msgs: [str] = []
    for i in range(len(prog)) {
        let m = check_line(i)
        if m != "" {
            err_lines.append(i + 1)
            err_msgs.append(m)
        }
    }
    if len(err_lines) > 0 {
        for j in range(len(err_lines)) {
            let ln = err_lines[j]
            let msg = err_msgs[j]
            print("error line " + str(ln) + ": " + msg)
        }
        print("failed: " + str(len(err_lines)))
        return
    }

    # Pass 3: build instructions
    for i in range(len(prog)) {
        let rest = rests[i]
        if len(rest) > 0 {
            let op = rest[0]
            let arg = 0
            if op == "push" {
                arg = push_val(rest[1])
            } elif op == "load" or op == "store" {
                arg = cell_val(rest[1])
            } elif op in ONE_ARGS {
                arg = label_target[rest[1]]
            }
            ins_name.append(op)
            ins_arg.append(arg)
            ins_line.append(i + 1)
        }
    }

    # Input data
    for line in data {
        for t in line.replace("\t", " ").replace("\x0d", " ").split(" ") {
            if t != "" {
                inp.append(int(t))
            }
        }
    }

    # Run
    let pc = 0
    let steps = 0
    let maxd = 0
    let err_line = 0
    let err_msg = ""
    let n_ins = len(ins_name)
    while pc < n_ins {
        if steps >= 100000 {
            err_line = ins_line[pc]
            err_msg = "step limit"
            break
        }
        npc = pc + 1
        let e = execute(ins_name[pc], ins_arg[pc])
        steps += 1
        if e != "" {
            err_line = ins_line[pc]
            err_msg = e
            break
        }
        if ins_name[pc] == "halt" {
            break
        }
        pc = npc
        if len(stack) > maxd {
            maxd = len(stack)
        }
    }

    # Output
    if need_nl {
        print("")
    }
    if err_msg == "" {
        print("halted")
    } else {
        print("error line " + str(err_line) + ": " + err_msg)
    }
    print("steps " + str(steps) + " max " + str(maxd))
    if len(stack) == 0 {
        print("stack: empty")
    } else {
        let parts: [str] = []
        for v in stack {
            parts.append(str(v))
        }
        print("stack: " + " ".join(parts))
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