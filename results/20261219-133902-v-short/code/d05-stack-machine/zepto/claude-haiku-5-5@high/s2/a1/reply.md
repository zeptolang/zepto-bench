```zepto
# Stack machine: assembler and simulator.

struct Instr { lineno: int, op: str, num: int, target: int }

struct Machine { stack: [int], calls: [int], mem: [int], data: [int], dpos: int, pc: int, npc: int, wrote: bool, ends_nl: bool }

fn bmin() -> big {
    return big(-9223372036854775807) - big(1)
}

fn bmax() -> big {
    return big(9223372036854775807)
}

fn tokenize(s: str) -> [str] {
    let out: [str] = []
    let cur = ""
    for c in s {
        if c == " " or c == "\t" or c == "\r" {
            if len(cur) > 0 {
                out.append(cur)
                cur = ""
            }
        } else {
            cur += c
        }
    }
    if len(cur) > 0 {
        out.append(cur)
    }
    return out
}

fn valid_label(s: str) -> bool {
    if len(s) == 0 {
        return false
    }
    let first = true
    for c in s {
        let o = ord(c)
        let alpha = (o >= 65 and o <= 90) or (o >= 97 and o <= 122) or o == 95
        let digit = o >= 48 and o <= 57
        if first {
            if not alpha {
                return false
            }
        } else {
            if not (alpha or digit) {
                return false
            }
        }
        first = false
    }
    return true
}

fn push_value(s: str) -> (bool, int) {
    let body = s
    let neg = false
    if s.startswith("-") {
        neg = true
        body = s[1:len(s)]
    }
    if len(body) == 0 {
        return (false, 0)
    }
    let acc = big(0)
    for c in body {
        let d = ord(c) - 48
        if d < 0 or d > 9 {
            return (false, 0)
        }
        acc = acc * big(10) + big(d)
    }
    if neg {
        acc = big(0) - acc
    }
    if acc < bmin() or acc > bmax() {
        return (false, 0)
    }
    return (true, int(acc))
}

fn small_addr(s: str) -> int {
    if len(s) == 0 {
        return -1
    }
    let v = 0
    for c in s {
        let d = ord(c) - 48
        if d < 0 or d > 9 {
            return -1
        }
        if v < 1000 {
            v = v * 10 + d
        }
    }
    if v > 255 {
        return -1
    }
    return v
}

fn known(op: str) -> bool {
    let names = ["push", "pop", "dup", "swap", "over", "rot", "add", "sub", "mul", "div", "mod", "neg", "eq", "lt", "gt", "not", "depth", "load", "store", "loadi", "storei", "jmp", "jz", "jnz", "call", "ret", "print", "emit", "read", "halt"]
    for nm in names {
        if nm == op {
            return true
        }
    }
    return false
}

fn takes_one(op: str) -> bool {
    return op == "push" or op == "load" or op == "store" or op == "jmp" or op == "jz" or op == "jnz" or op == "call"
}

fn takes_label(op: str) -> bool {
    return op == "jmp" or op == "jz" or op == "jnz" or op == "call"
}

fn stack_need(op: str) -> int {
    if op == "push" or op == "depth" or op == "load" or op == "jmp" or op == "call" or op == "ret" or op == "read" or op == "halt" {
        return 0
    }
    if op == "rot" {
        return 3
    }
    if op == "swap" or op == "over" or op == "add" or op == "sub" or op == "mul" or op == "div" or op == "mod" or op == "eq" or op == "lt" or op == "gt" or op == "storei" {
        return 2
    }
    return 1
}

fn arith(op: str, a: int, b: int) -> (int, str) {
    let mn = -9223372036854775807 - 1
    if op == "add" or op == "sub" or op == "mul" {
        let x = big(a)
        let y = big(b)
        let r = big(0)
        if op == "add" {
            r = x + y
        } elif op == "sub" {
            r = x - y
        } else {
            r = x * y
        }
        if r < bmin() or r > bmax() {
            return (0, "integer overflow")
        }
        return (int(r), "")
    }
    if b == 0 {
        return (0, "division by zero")
    }
    if op == "div" {
        if b == -1 {
            if a == mn {
                return (0, "integer overflow")
            }
            return (-a, "")
        }
        return (trunc_div(a, b), "")
    }
    if b == -1 {
        return (0, "")
    }
    return (trunc_mod(a, b), "")
}

fn execute(m: Machine, ins: Instr) -> str {
    let op = ins.op
    let s = m.stack
    let n = len(s)
    if n < stack_need(op) {
        return "stack underflow"
    }
    let mn = -9223372036854775807 - 1
    if op == "push" {
        if n >= 1000 {
            return "stack overflow"
        }
        s.append(ins.num)
    } elif op == "pop" {
        s.pop()
    } elif op == "dup" {
        if n >= 1000 {
            return "stack overflow"
        }
        s.append(s[n - 1])
    } elif op == "swap" {
        let a = s[n - 2]
        s[n - 2] = s[n - 1]
        s[n - 1] = a
    } elif op == "over" {
        if n >= 1000 {
            return "stack overflow"
        }
        s.append(s[n - 2])
    } elif op == "rot" {
        let a = s[n - 3]
        let b = s[n - 2]
        let c = s[n - 1]
        s[n - 3] = b
        s[n - 2] = c
        s[n - 1] = a
    } elif op == "add" or op == "sub" or op == "mul" or op == "div" or op == "mod" {
        let r, e = arith(op, s[n - 2], s[n - 1])
        if e != "" {
            return e
        }
        s.pop()
        s.pop()
        s.append(r)
    } elif op == "neg" {
        if s[n - 1] == mn {
            return "integer overflow"
        }
        s[n - 1] = -s[n - 1]
    } elif op == "eq" or op == "lt" or op == "gt" {
        let a = s[n - 2]
        let b = s[n - 1]
        let r = 0
        if op == "eq" and a == b {
            r = 1
        }
        if op == "lt" and a < b {
            r = 1
        }
        if op == "gt" and a > b {
            r = 1
        }
        s.pop()
        s.pop()
        s.append(r)
    } elif op == "not" {
        let r = 0
        if s[n - 1] == 0 {
            r = 1
        }
        s[n - 1] = r
    } elif op == "depth" {
        if n >= 1000 {
            return "stack overflow"
        }
        s.append(n)
    } elif op == "load" {
        if n >= 1000 {
            return "stack overflow"
        }
        s.append(m.mem[ins.num])
    } elif op == "store" {
        let v = s.pop()
        m.mem[ins.num] = v
    } elif op == "loadi" {
        let k = s[n - 1]
        if k < 0 or k > 255 {
            return "bad address"
        }
        s[n - 1] = m.mem[k]
    } elif op == "storei" {
        let k = s[n - 1]
        if k < 0 or k > 255 {
            return "bad address"
        }
        let v = s[n - 2]
        s.pop()
        s.pop()
        m.mem[k] = v
    } elif op == "jmp" {
        m.npc = ins.target
    } elif op == "jz" {
        let a = s.pop()
        if a == 0 {
            m.npc = ins.target
        }
    } elif op == "jnz" {
        let a = s.pop()
        if a != 0 {
            m.npc = ins.target
        }
    } elif op == "call" {
        if len(m.calls) >= 100 {
            return "call stack overflow"
        }
        m.calls.append(m.pc + 1)
        m.npc = ins.target
    } elif op == "ret" {
        if len(m.calls) == 0 {
            return "return without call"
        }
        m.npc = m.calls.pop()
    } elif op == "print" {
        let a = s.pop()
        print(a)
        m.wrote = true
        m.ends_nl = true
    } elif op == "emit" {
        let a = s[n - 1]
        if a != 10 and (a < 32 or a > 126) {
            return "bad character"
        }
        s.pop()
        print(chr(a), end="")
        m.wrote = true
        m.ends_nl = a == 10
    } elif op == "read" {
        if m.dpos >= len(m.data) {
            return "end of input"
        }
        if n >= 1000 {
            return "stack overflow"
        }
        s.append(m.data[m.dpos])
        m.dpos += 1
    }
    return ""
}

fn main() {
    let lines = read_lines()
    let prog: [str] = []
    let data_lines: [str] = []
    let after = false
    for line in lines {
        if after {
            data_lines.append(line)
        } elif line == "---" {
            after = true
        } else {
            prog.append(line)
        }
    }

    # Pass A: label definitions and instruction indices.
    let labels: {str: int} = {}
    let ninstr = 0
    for line in prog {
        let toks = tokenize(line.split(";")[0])
        let start = 0
        if len(toks) > 0 and toks[0].endswith(":") {
            start = 1
            let name = toks[0][0:len(toks[0]) - 1]
            if valid_label(name) and not (name in labels) {
                labels[name] = ninstr
            }
        }
        if start < len(toks) {
            ninstr += 1
        }
    }

    # Pass B: full validation, building instructions.
    let errl: [int] = []
    let errm: [str] = []
    let instrs: [Instr] = []
    let seen: {str: bool} = {}
    for i, line in enumerate(prog) {
        let lineno = i + 1
        let toks = tokenize(line.split(";")[0])
        let start = 0
        let err = ""
        let target = 0
        let num = 0
        if len(toks) > 0 and toks[0].endswith(":") {
            start = 1
            let name = toks[0][0:len(toks[0]) - 1]
            if not valid_label(name) {
                err = "bad label"
            } elif name in seen {
                err = f"duplicate label {name}"
            } else {
                seen[name] = true
            }
        }
        if err == "" and start < len(toks) {
            let op = toks[start]
            let nargs = len(toks) - start - 1
            if not known(op) {
                err = f"unknown instruction {op}"
            } elif takes_one(op) and nargs != 1 {
                err = "wrong operand count"
            } elif (not takes_one(op)) and nargs != 0 {
                err = "wrong operand count"
            } elif op == "push" {
                let arg = toks[start + 1]
                let ok, v = push_value(arg)
                if ok {
                    num = v
                } else {
                    err = f"bad operand {arg}"
                }
            } elif op == "load" or op == "store" {
                let arg = toks[start + 1]
                let k = small_addr(arg)
                if k < 0 {
                    err = f"bad operand {arg}"
                } else {
                    num = k
                }
            } elif takes_label(op) {
                let arg = toks[start + 1]
                if not valid_label(arg) {
                    err = f"bad operand {arg}"
                } elif not (arg in labels) {
                    err = f"undefined label {arg}"
                } else {
                    target = labels[arg]
                }
            }
            if err == "" {
                instrs.append(Instr(lineno, op, num, target))
            }
        }
        if err != "" {
            errl.append(lineno)
            errm.append(err)
        }
    }

    if len(errl) > 0 {
        for i in range(len(errl)) {
            print(f"error line {errl[i]}: {errm[i]}")
        }
        print(f"failed: {len(errl)}")
        return
    }

    # Input data.
    let data: [int] = []
    for dl in data_lines {
        for tok in tokenize(dl) {
            let ok, v = push_value(tok)
            if ok {
                data.append(v)
            }
        }
    }

    let mem: [int] = []
    for i in range(256) {
        mem.append(0)
    }
    let st: [int] = []
    let cs: [int] = []
    let m = Machine(st, cs, mem, data, 0, 0, 0, false, true)

    let pc = 0
    let steps = 0
    let maxs = 0
    let errmsg = ""
    let errline = 0
    let total = len(instrs)
    while pc < total {
        let ins = instrs[pc]
        if steps >= 100000 {
            errmsg = "step limit"
            errline = ins.lineno
            break
        }
        if ins.op == "halt" {
            steps += 1
            break
        }
        m.pc = pc
        m.npc = pc + 1
        steps += 1
        let e = execute(m, ins)
        if e != "" {
            errmsg = e
            errline = ins.lineno
            break
        }
        pc = m.npc
        if len(m.stack) > maxs {
            maxs = len(m.stack)
        }
    }

    if m.wrote and not m.ends_nl {
        print("")
    }
    if errmsg == "" {
        print("halted")
    } else {
        print(f"error line {errline}: {errmsg}")
    }
    print(f"steps {steps} max {maxs}")
    if len(m.stack) == 0 {
        print("stack: empty")
    } else {
        let sl = "stack:"
        for v in m.stack {
            sl += f" {v}"
        }
        print(sl)
    }
    let anym = false
    let ml = "memory:"
    for k in range(256) {
        let v = m.mem[k]
        if v != 0 {
            ml += f" {k}={v}"
            anym = true
        }
    }
    if anym {
        print(ml)
    } else {
        print("memory: empty")
    }
}
```