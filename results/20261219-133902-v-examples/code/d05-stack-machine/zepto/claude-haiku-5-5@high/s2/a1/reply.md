```zepto
struct Instr {
    op: str
    num: int
    line: int
}

struct Line {
    num: int
    has_label: bool
    label: str
    rest: [str]
}

struct VM {
    stack: [int]
    calls: [int]
    mem: [int]
    data: [int]
    dpos: int
    pc: int
    out: [str]
    nl: bool
    halted: bool
}

let MAXV = 9223372036854775807
let MINV = -9223372036854775807 - 1

fn b2i(x: bool) -> int {
    if x { return 1 }
    return 0
}

# Returns none unless s is a decimal integer within the signed 64-bit range.
fn parse_num(s: str) -> int? {
    let neg = false
    if len(s) > 0 and s[0] == "-" { neg = true }
    let digits = s
    if neg { digits = s[1:] }
    if len(digits) == 0 { return none }
    for c in digits {
        let o = ord(c)
        if o < 48 or o > 57 { return none }
    }
    let lim = -922337203685477580
    let acc = 0
    for c in digits {
        let d = ord(c) - 48
        if acc < lim { return none }
        if acc == lim {
            if neg and d > 8 { return none }
            if not neg and d > 7 { return none }
        }
        acc = acc * 10 - d
    }
    if neg { return acc }
    return -acc
}

# Returns -1 unless s is digits only with value 0..255.
fn cell_num(s: str) -> int {
    if len(s) == 0 { return -1 }
    let v = 0
    for c in s {
        let o = ord(c)
        if o < 48 or o > 57 { return -1 }
        if v <= 255 { v = v * 10 + o - 48 }
    }
    if v > 255 { return -1 }
    return v
}

fn valid_label(s: str) -> bool {
    if len(s) == 0 { return false }
    let first = true
    for c in s {
        let o = ord(c)
        let letter = (o >= 65 and o <= 90) or (o >= 97 and o <= 122)
        let digit = (o >= 48 and o <= 57)
        if first {
            if not (letter or o == 95) { return false }
        } else {
            if not (letter or digit or o == 95) { return false }
        }
        first = false
    }
    return true
}

# Executes one instruction. Returns "" on success or the error message.
fn execute(vm: VM, ins: Instr) -> str {
    vm.pc = vm.pc + 1
    let n = len(vm.stack)
    let op = ins.op
    match op {
        "push" => {
            if n >= 1000 { return "stack overflow" }
            vm.stack.append(ins.num)
        }
        "pop" => {
            if n < 1 { return "stack underflow" }
            vm.stack.pop()
        }
        "dup" => {
            if n < 1 { return "stack underflow" }
            if n >= 1000 { return "stack overflow" }
            vm.stack.append(vm.stack[n - 1])
        }
        "swap" => {
            if n < 2 { return "stack underflow" }
            let t = vm.stack[n - 2]
            vm.stack[n - 2] = vm.stack[n - 1]
            vm.stack[n - 1] = t
        }
        "over" => {
            if n < 2 { return "stack underflow" }
            if n >= 1000 { return "stack overflow" }
            vm.stack.append(vm.stack[n - 2])
        }
        "rot" => {
            if n < 3 { return "stack underflow" }
            let a = vm.stack[n - 3]
            let b = vm.stack[n - 2]
            let c = vm.stack[n - 1]
            vm.stack[n - 3] = b
            vm.stack[n - 2] = c
            vm.stack[n - 1] = a
        }
        "add" => {
            if n < 2 { return "stack underflow" }
            let a = vm.stack[n - 2]
            let b = vm.stack[n - 1]
            if b > 0 and a > MAXV - b { return "integer overflow" }
            if b < 0 and a < MINV - b { return "integer overflow" }
            vm.stack.pop()
            vm.stack[n - 2] = a + b
        }
        "sub" => {
            if n < 2 { return "stack underflow" }
            let a = vm.stack[n - 2]
            let b = vm.stack[n - 1]
            if b < 0 and a > MAXV + b { return "integer overflow" }
            if b > 0 and a < MINV + b { return "integer overflow" }
            vm.stack.pop()
            vm.stack[n - 2] = a - b
        }
        "mul" => {
            if n < 2 { return "stack underflow" }
            let a = vm.stack[n - 2]
            let b = vm.stack[n - 1]
            let r = 0
            let bad = false
            try {
                r = a * b
            } catch e {
                bad = true
            }
            if bad { return "integer overflow" }
            vm.stack.pop()
            vm.stack[n - 2] = r
        }
        "div" => {
            if n < 2 { return "stack underflow" }
            let a = vm.stack[n - 2]
            let b = vm.stack[n - 1]
            if b == 0 { return "division by zero" }
            if b == -1 and a == MINV { return "integer overflow" }
            vm.stack.pop()
            vm.stack[n - 2] = trunc_div(a, b)
        }
        "mod" => {
            if n < 2 { return "stack underflow" }
            let a = vm.stack[n - 2]
            let b = vm.stack[n - 1]
            if b == 0 { return "division by zero" }
            vm.stack.pop()
            if b == -1 {
                vm.stack[n - 2] = 0
            } else {
                let q = trunc_div(a, b)
                vm.stack[n - 2] = a - b * q
            }
        }
        "neg" => {
            if n < 1 { return "stack underflow" }
            let a = vm.stack[n - 1]
            if a == MINV { return "integer overflow" }
            vm.stack[n - 1] = -a
        }
        "eq" => {
            if n < 2 { return "stack underflow" }
            let a = vm.stack[n - 2]
            let b = vm.stack[n - 1]
            vm.stack.pop()
            vm.stack[n - 2] = b2i(a == b)
        }
        "lt" => {
            if n < 2 { return "stack underflow" }
            let a = vm.stack[n - 2]
            let b = vm.stack[n - 1]
            vm.stack.pop()
            vm.stack[n - 2] = b2i(a < b)
        }
        "gt" => {
            if n < 2 { return "stack underflow" }
            let a = vm.stack[n - 2]
            let b = vm.stack[n - 1]
            vm.stack.pop()
            vm.stack[n - 2] = b2i(a > b)
        }
        "not" => {
            if n < 1 { return "stack underflow" }
            vm.stack[n - 1] = b2i(vm.stack[n - 1] == 0)
        }
        "depth" => {
            if n >= 1000 { return "stack overflow" }
            vm.stack.append(n)
        }
        "load" => {
            if n >= 1000 { return "stack overflow" }
            vm.stack.append(vm.mem[ins.num])
        }
        "store" => {
            if n < 1 { return "stack underflow" }
            let v = vm.stack.pop()
            vm.mem[ins.num] = v
        }
        "loadi" => {
            if n < 1 { return "stack underflow" }
            let k = vm.stack[n - 1]
            if k < 0 or k > 255 { return "bad address" }
            vm.stack[n - 1] = vm.mem[k]
        }
        "storei" => {
            if n < 2 { return "stack underflow" }
            let v = vm.stack[n - 2]
            let k = vm.stack[n - 1]
            if k < 0 or k > 255 { return "bad address" }
            vm.stack.pop()
            vm.stack.pop()
            vm.mem[k] = v
        }
        "jmp" => {
            vm.pc = ins.num
        }
        "jz" => {
            if n < 1 { return "stack underflow" }
            let a = vm.stack.pop()
            if a == 0 { vm.pc = ins.num }
        }
        "jnz" => {
            if n < 1 { return "stack underflow" }
            let a = vm.stack.pop()
            if a != 0 { vm.pc = ins.num }
        }
        "call" => {
            if len(vm.calls) >= 100 { return "call stack overflow" }
            vm.calls.append(vm.pc)
            vm.pc = ins.num
        }
        "ret" => {
            if len(vm.calls) == 0 { return "return without call" }
            vm.pc = vm.calls.pop()
        }
        "print" => {
            if n < 1 { return "stack underflow" }
            let a = vm.stack.pop()
            vm.out.append(str(a) + "\n")
            vm.nl = true
        }
        "emit" => {
            if n < 1 { return "stack underflow" }
            let a = vm.stack[n - 1]
            if a != 10 and (a < 32 or a > 126) { return "bad character" }
            vm.stack.pop()
            vm.out.append(chr(a))
            vm.nl = (a == 10)
        }
        "read" => {
            if vm.dpos >= len(vm.data) { return "end of input" }
            if n >= 1000 { return "stack overflow" }
            vm.stack.append(vm.data[vm.dpos])
            vm.dpos += 1
        }
        "halt" => {
            vm.halted = true
        }
        _ => {
        }
    }
    return ""
}

fn main() {
    let lines = read_all().split("\n")
    let plines: [str] = []
    let dlines: [str] = []
    let found = false
    for line in lines {
        if found {
            dlines.append(line)
        } else {
            if line == "---" {
                found = true
            } else {
                plines.append(line)
            }
        }
    }

    let data: [int] = []
    let dtoks = " ".join(dlines).split()
    for t in dtoks {
        let v = parse_num(t)
        if v != none { data.append(v) }
    }

    # Parse each program line into optional label and instruction tokens.
    let parsed: [Line] = []
    for i in range(len(plines)) {
        let body = plines[i].split(";")[0]
        let toks = body.split()
        let rest: [str] = []
        let has_label = false
        let label = ""
        if len(toks) > 0 {
            let t0 = toks[0]
            if t0[len(t0) - 1] == ":" {
                has_label = true
                label = t0[0:len(t0) - 1]
                for j in range(1, len(toks)) {
                    rest.append(toks[j])
                }
            } else {
                for j in range(len(toks)) {
                    rest.append(toks[j])
                }
            }
        }
        parsed.append(Line(i + 1, has_label, label, rest))
    }

    # Pass A: label targets (index of the next instruction) for valid labels.
    let defined: {str: int} = {}
    let cnt = 0
    for ln in parsed {
        if ln.has_label and valid_label(ln.label) and ln.label not in defined {
            defined[ln.label] = cnt
        }
        if len(ln.rest) > 0 { cnt += 1 }
    }

    let arity: {str: int} = {
        "push": 1, "pop": 0, "dup": 0, "swap": 0, "over": 0, "rot": 0,
        "add": 0, "sub": 0, "mul": 0, "div": 0, "mod": 0, "neg": 0,
        "eq": 0, "lt": 0, "gt": 0, "not": 0, "depth": 0,
        "load": 1, "store": 1, "loadi": 0, "storei": 0,
        "jmp": 1, "jz": 1, "jnz": 1, "call": 1, "ret": 0,
        "print": 0, "emit": 0, "read": 0, "halt": 0
    }

    # Pass B: errors per line, and the instruction list.
    let seen: {str} = set()
    let errs: [str] = []
    let prog: [Instr] = []
    for ln in parsed {
        let msg = ""
        if ln.has_label and not valid_label(ln.label) { msg = "bad label" }
        if msg == "" and ln.has_label and ln.label in seen {
            msg = "duplicate label " + ln.label
        }
        let rest = ln.rest
        let op = ""
        if len(rest) > 0 { op = rest[0] }
        if msg == "" and len(rest) > 0 and op not in arity {
            msg = "unknown instruction " + op
        }
        if msg == "" and len(rest) > 0 and len(rest) - 1 != arity[op] {
            msg = "wrong operand count"
        }
        let num = 0
        if msg == "" and op == "push" {
            let v = parse_num(rest[1])
            if v != none {
                num = v
            } else {
                msg = "bad operand " + rest[1]
            }
        }
        if msg == "" and (op == "load" or op == "store") {
            let c = cell_num(rest[1])
            if c < 0 {
                msg = "bad operand " + rest[1]
            } else {
                num = c
            }
        }
        let is_jump = (op == "jmp") or (op == "jz") or (op == "jnz") or (op == "call")
        if msg == "" and is_jump {
            if not valid_label(rest[1]) { msg = "bad operand " + rest[1] }
        }
        if msg == "" and is_jump {
            if rest[1] not in defined {
                msg = "undefined label " + rest[1]
            } else {
                num = defined[rest[1]]
            }
        }
        if msg != "" {
            errs.append("error line " + str(ln.num) + ": " + msg)
        } else {
            if len(rest) > 0 {
                prog.append(Instr(op, num, ln.num))
            }
        }
        if ln.has_label and valid_label(ln.label) and ln.label not in seen {
            seen.add(ln.label)
        }
    }

    if len(errs) > 0 {
        for e in errs { print(e) }
        print("failed: " + str(len(errs)))
        return
    }

    # Run the program.
    let stk: [int] = []
    let cls: [int] = []
    let mem = [0] * 256
    let outs: [str] = []
    let vm = VM(stk, cls, mem, data, 0, 0, outs, true, false)
    let steps = 0
    let maxd = 0
    let result = ""
    let errline = 0
    let fin = false
    while not fin {
        if vm.pc >= len(prog) {
            fin = true
        } else {
            if steps >= 100000 {
                result = "step limit"
                errline = prog[vm.pc].line
                fin = true
            } else {
                let ins = prog[vm.pc]
                steps += 1
                let msg = execute(vm, ins)
                if msg != "" {
                    result = msg
                    errline = ins.line
                    fin = true
                } else {
                    if len(vm.stack) > maxd { maxd = len(vm.stack) }
                    if vm.halted { fin = true }
                }
            }
        }
    }

    let o = "".join(vm.out)
    if not vm.nl { o = o + "\n" }
    print(o, end="")

    if result == "" {
        print("halted")
    } else {
        print("error line " + str(errline) + ": " + result)
    }
    print("steps " + str(steps) + " max " + str(maxd))
    let sl = "stack:"
    if len(vm.stack) == 0 { sl = "stack: empty" }
    for v in vm.stack {
        sl = sl + " " + str(v)
    }
    print(sl)
    let ml = ""
    for k in range(256) {
        if vm.mem[k] != 0 {
            ml = ml + " " + str(k) + "=" + str(vm.mem[k])
        }
    }
    if ml == "" {
        print("memory: empty")
    } else {
        print("memory:" + ml)
    }
}
```