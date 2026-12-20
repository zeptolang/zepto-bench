```zepto
struct Ins {
    line: int
    op: str
    arg: int
    target: int
}

struct Vm {
    stack: [int]
    calls: [int]
    mem: [int]
    inp: [int]
    ip: int
    pc: int
    steps: int
    maxd: int
    last: int
}

let MAXI = 9223372036854775807
let MINI = -9223372036854775807 - 1

let ARGC = {"push": 1, "pop": 0, "dup": 0, "swap": 0, "over": 0, "rot": 0, "add": 0, "sub": 0, "mul": 0, "div": 0, "mod": 0, "neg": 0, "eq": 0, "lt": 0, "gt": 0, "not": 0, "depth": 0, "load": 1, "store": 1, "loadi": 0, "storei": 0, "jmp": 1, "jz": 1, "jnz": 1, "call": 1, "ret": 0, "print": 0, "emit": 0, "read": 0, "halt": 0}

fn is_letter_code(o: int) -> bool {
    return (o >= 65 and o <= 90) or (o >= 97 and o <= 122) or o == 95
}

fn is_digit_code(o: int) -> bool {
    return o >= 48 and o <= 57
}

fn all_digits(s: str) -> bool {
    if len(s) == 0 { return false }
    for c in s {
        if not is_digit_code(ord(c)) { return false }
    }
    return true
}

fn valid_label(s: str) -> bool {
    if len(s) == 0 { return false }
    for i, c in enumerate(s) {
        let o = ord(c)
        if i == 0 and not is_letter_code(o) { return false }
        if not is_letter_code(o) and not is_digit_code(o) { return false }
    }
    return true
}

fn strip_zeros(s: str) -> str {
    let i = 0
    while i < len(s) - 1 and s[i] == "0" { i += 1 }
    return s[i:len(s)]
}

fn digits_gt(a: str, b: str) -> bool {
    for i in range(len(a)) {
        let x = ord(a[i])
        let y = ord(b[i])
        if x != y { return x > y }
    }
    return false
}

fn parse_push(s: str) -> int? {
    let neg = len(s) > 0 and s[0:1] == "-"
    let d = s
    if neg { d = s[1:len(s)] }
    if not all_digits(d) { return none }
    d = strip_zeros(d)
    if len(d) > 19 { return none }
    if len(d) == 19 {
        let lim = "9223372036854775807"
        if neg { lim = "9223372036854775808" }
        if digits_gt(d, lim) { return none }
    }
    let v = 0
    for c in d {
        let k = ord(c) - 48
        if neg {
            v = v * 10 - k
        } else {
            v = v * 10 + k
        }
    }
    return v
}

fn parse_cell(s: str) -> int? {
    if not all_digits(s) { return none }
    let d = strip_zeros(s)
    if len(d) > 3 { return none }
    let v = 0
    for c in d {
        v = v * 10 + ord(c) - 48
    }
    if v > 255 { return none }
    return v
}

fn tdiv(a: int, b: int) -> int {
    let q = a // b
    if a % b != 0 and ((a < 0) != (b < 0)) {
        q += 1
    }
    return q
}

fn tmod(a: int, b: int) -> int {
    let r = a % b
    if r != 0 and ((a < 0) != (b < 0)) {
        r = r - b
    }
    return r
}

fn mul_checked(x: int, y: int) -> int? {
    if x == 0 or y == 0 { return 0 }
    if x > 0 and y > 0 {
        if y > MAXI // x { return none }
        return x * y
    }
    if x > 0 and y < 0 {
        if y < tdiv(MINI, x) { return none }
        return x * y
    }
    if x < 0 and y > 0 {
        if x < tdiv(MINI, y) { return none }
        return x * y
    }
    if y < tdiv(MAXI, x) { return none }
    return x * y
}

fn tokens_of(text: str) -> [str] {
    let parts = text.split(";")
    if len(parts) == 0 { return [] }
    return parts[0].split()
}

fn run_op(vm: Vm, ins: Ins) -> str {
    let st = vm.stack
    let n = len(st)
    let op = ins.op
    if op == "push" {
        if n + 1 > 1000 { return "stack overflow" }
        st.append(ins.arg)
        vm.pc += 1
        return ""
    }
    if op == "pop" {
        if n < 1 { return "stack underflow" }
        st.pop()
        vm.pc += 1
        return ""
    }
    if op == "dup" {
        if n < 1 { return "stack underflow" }
        if n + 1 > 1000 { return "stack overflow" }
        st.append(st[n - 1])
        vm.pc += 1
        return ""
    }
    if op == "swap" {
        if n < 2 { return "stack underflow" }
        let t = st[n - 1]
        st[n - 1] = st[n - 2]
        st[n - 2] = t
        vm.pc += 1
        return ""
    }
    if op == "over" {
        if n < 2 { return "stack underflow" }
        if n + 1 > 1000 { return "stack overflow" }
        st.append(st[n - 2])
        vm.pc += 1
        return ""
    }
    if op == "rot" {
        if n < 3 { return "stack underflow" }
        let a = st[n - 3]
        let b = st[n - 2]
        let c = st[n - 1]
        st[n - 3] = b
        st[n - 2] = c
        st[n - 1] = a
        vm.pc += 1
        return ""
    }
    if op == "add" or op == "sub" or op == "mul" or op == "div" or op == "mod" or op == "eq" or op == "lt" or op == "gt" {
        if n < 2 { return "stack underflow" }
        let a = st[n - 2]
        let b = st[n - 1]
        let r = 0
        if op == "add" {
            if b > 0 and a > MAXI - b { return "integer overflow" }
            if b < 0 and a < MINI - b { return "integer overflow" }
            r = a + b
        }
        if op == "sub" {
            if b < 0 and a > MAXI + b { return "integer overflow" }
            if b > 0 and a < MINI + b { return "integer overflow" }
            r = a - b
        }
        if op == "mul" {
            let m = mul_checked(a, b)
            if m == none { return "integer overflow" }
            r = m!
        }
        if op == "div" {
            if b == 0 { return "division by zero" }
            if b == -1 and a == MINI { return "integer overflow" }
            r = tdiv(a, b)
        }
        if op == "mod" {
            if b == 0 { return "division by zero" }
            if b == -1 {
                r = 0
            } else {
                r = tmod(a, b)
            }
        }
        if op == "eq" {
            if a == b { r = 1 } else { r = 0 }
        }
        if op == "lt" {
            if a < b { r = 1 } else { r = 0 }
        }
        if op == "gt" {
            if a > b { r = 1 } else { r = 0 }
        }
        st[n - 2] = r
        st.pop()
        vm.pc += 1
        return ""
    }
    if op == "neg" {
        if n < 1 { return "stack underflow" }
        if st[n - 1] == MINI { return "integer overflow" }
        st[n - 1] = -st[n - 1]
        vm.pc += 1
        return ""
    }
    if op == "not" {
        if n < 1 { return "stack underflow" }
        if st[n - 1] == 0 {
            st[n - 1] = 1
        } else {
            st[n - 1] = 0
        }
        vm.pc += 1
        return ""
    }
    if op == "depth" {
        if n + 1 > 1000 { return "stack overflow" }
        st.append(n)
        vm.pc += 1
        return ""
    }
    if op == "load" {
        if n + 1 > 1000 { return "stack overflow" }
        st.append(vm.mem[ins.arg])
        vm.pc += 1
        return ""
    }
    if op == "store" {
        if n < 1 { return "stack underflow" }
        vm.mem[ins.arg] = st[n - 1]
        st.pop()
        vm.pc += 1
        return ""
    }
    if op == "loadi" {
        if n < 1 { return "stack underflow" }
        let k = st[n - 1]
        if k < 0 or k > 255 { return "bad address" }
        st[n - 1] = vm.mem[k]
        vm.pc += 1
        return ""
    }
    if op == "storei" {
        if n < 2 { return "stack underflow" }
        let k = st[n - 1]
        if k < 0 or k > 255 { return "bad address" }
        vm.mem[k] = st[n - 2]
        st.pop()
        st.pop()
        vm.pc += 1
        return ""
    }
    if op == "jmp" {
        vm.pc = ins.target
        return ""
    }
    if op == "jz" {
        if n < 1 { return "stack underflow" }
        let v = st[n - 1]
        st.pop()
        if v == 0 {
            vm.pc = ins.target
        } else {
            vm.pc += 1
        }
        return ""
    }
    if op == "jnz" {
        if n < 1 { return "stack underflow" }
        let v = st[n - 1]
        st.pop()
        if v != 0 {
            vm.pc = ins.target
        } else {
            vm.pc += 1
        }
        return ""
    }
    if op == "call" {
        if len(vm.calls) >= 100 { return "call stack overflow" }
        vm.calls.append(vm.pc + 1)
        vm.pc = ins.target
        return ""
    }
    if op == "ret" {
        if len(vm.calls) == 0 { return "return without call" }
        vm.pc = vm.calls.pop()
        return ""
    }
    if op == "print" {
        if n < 1 { return "stack underflow" }
        print(st[n - 1])
        st.pop()
        vm.last = 10
        vm.pc += 1
        return ""
    }
    if op == "emit" {
        if n < 1 { return "stack underflow" }
        let v = st[n - 1]
        if v != 10 and (v < 32 or v > 126) { return "bad character" }
        print(chr(v), end="")
        vm.last = v
        st.pop()
        vm.pc += 1
        return ""
    }
    if op == "read" {
        if vm.ip >= len(vm.inp) { return "end of input" }
        if n + 1 > 1000 { return "stack overflow" }
        st.append(vm.inp[vm.ip])
        vm.ip += 1
        vm.pc += 1
        return ""
    }
    if op == "halt" {
        return "halt"
    }
    return "internal error"
}

fn main() {
    let lines = read_lines()
    let prog_lines: [str] = []
    let data_lines: [str] = []
    let after = false
    for line in lines {
        if after {
            data_lines.append(line)
        } else {
            if line == "---" {
                after = true
            } else {
                prog_lines.append(line)
            }
        }
    }
    let n = len(prog_lines)
    let defined: {str: int} = {}
    let msgs: [str] = []
    let opnames: [str] = []
    let refs: [str] = []
    let argv: [int] = []
    let ninstr = 0

    for i in range(n) {
        let toks = tokens_of(prog_lines[i])
        let msg = ""
        let start = 0
        let op = ""
        let lab_ref = ""
        let av = 0
        if len(toks) > 0 and toks[0].endswith(":") {
            let name = toks[0][0:len(toks[0]) - 1]
            start = 1
            if not valid_label(name) {
                msg = "bad label"
            } else {
                if name in defined {
                    msg = "duplicate label " + name
                } else {
                    defined[name] = ninstr
                }
            }
        }
        if start < len(toks) {
            op = toks[start]
            ninstr += 1
            let nargs = len(toks) - start - 1
            if msg == "" {
                if op not in ARGC {
                    msg = "unknown instruction " + op
                } else {
                    if ARGC[op] != nargs {
                        msg = "wrong operand count"
                    } else {
                        if nargs == 1 {
                            let a = toks[start + 1]
                            if op == "push" {
                                let pv = parse_push(a)
                                if pv == none {
                                    msg = "bad operand " + a
                                } else {
                                    av = pv!
                                }
                            } else {
                                if op == "load" or op == "store" {
                                    let cv = parse_cell(a)
                                    if cv == none {
                                        msg = "bad operand " + a
                                    } else {
                                        av = cv!
                                    }
                                } else {
                                    if valid_label(a) {
                                        lab_ref = a
                                    } else {
                                        msg = "bad operand " + a
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
        msgs.append(msg)
        opnames.append(op)
        refs.append(lab_ref)
        argv.append(av)
    }

    for i in range(n) {
        if msgs[i] == "" and refs[i] != "" and refs[i] not in defined {
            msgs[i] = "undefined label " + refs[i]
        }
    }

    let bad = 0
    for i in range(n) {
        if msgs[i] != "" {
            bad += 1
            print(f"error line {i + 1}: {msgs[i]}")
        }
    }
    if bad > 0 {
        print(f"failed: {bad}")
        return
    }

    let prog: [Ins] = []
    for i in range(n) {
        if opnames[i] != "" {
            let tgt = 0
            if refs[i] != "" {
                tgt = defined[refs[i]]
            }
            prog.append(Ins(i + 1, opnames[i], argv[i], tgt))
        }
    }

    let inp: [int] = []
    for line in data_lines {
        for tok in line.split() {
            inp.append(int(tok))
        }
    }

    let st0: [int] = []
    let calls0: [int] = []
    let mem0: [int] = [0] * 256
    let vm = Vm(st0, calls0, mem0, inp, 0, 0, 0, 0, -1)

    let result = ""
    let go = true
    while go {
        if vm.pc >= len(prog) {
            result = "halted"
            go = false
        } else {
            if vm.steps >= 100000 {
                result = "error line " + str(prog[vm.pc].line) + ": step limit"
                go = false
            } else {
                let ins = prog[vm.pc]
                vm.steps += 1
                let r = run_op(vm, ins)
                if r == "halt" {
                    result = "halted"
                    go = false
                } else {
                    if r != "" {
                        result = "error line " + str(ins.line) + ": " + r
                        go = false
                    } else {
                        if len(vm.stack) > vm.maxd {
                            vm.maxd = len(vm.stack)
                        }
                    }
                }
            }
        }
    }

    if vm.last != -1 and vm.last != 10 {
        print("")
    }
    print(result)
    print(f"steps {vm.steps} max {vm.maxd}")
    if len(vm.stack) == 0 {
        print("stack: empty")
    } else {
        print("stack: " + " ".join([str(x) for x in vm.stack]))
    }
    let mems: [str] = []
    for k in range(256) {
        if vm.mem[k] != 0 {
            mems.append(str(k) + "=" + str(vm.mem[k]))
        }
    }
    if len(mems) == 0 {
        print("memory: empty")
    } else {
        print("memory: " + " ".join(mems))
    }
}
```