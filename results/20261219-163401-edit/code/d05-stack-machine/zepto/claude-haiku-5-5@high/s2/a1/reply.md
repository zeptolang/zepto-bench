The change adds `const` lines and lets `push`, `load` and `store` take a constant name. Constants are collected in a pass before the operand checks, so they can be used before their definition. A label on a `const` line still attaches to the next instruction. I traced the example by hand and it gives the expected output. I have not compiled it.

```zepto
struct Ins { op: str, num: int, arg: str, line: int }
struct PLine { hasl: bool, lbl: str, ins: [str], line: int }

let ONE_OPS = {"push", "load", "store", "jmp", "jz", "jnz", "call"}
let ZERO_OPS = {"pop", "dup", "swap", "over", "rot", "add", "sub", "mul", "div", "mod", "neg", "eq", "lt", "gt", "not", "depth", "loadi", "storei", "ret", "print", "emit", "read", "halt"}
let BMAX = big(9223372036854775807)
let BMIN = -big(9223372036854775808)

fn is_letter(c: str) -> bool {
    return (c >= "a" and c <= "z") or (c >= "A" and c <= "Z")
}

fn is_digit(c: str) -> bool {
    return c >= "0" and c <= "9"
}

fn valid_label(s: str) -> bool {
    if len(s) == 0 { return false }
    let c0 = s[0]
    if not (is_letter(c0) or c0 == "_") { return false }
    for i in range(1, len(s)) {
        let c = s[i]
        if not (is_letter(c) or is_digit(c) or c == "_") { return false }
    }
    return true
}

fn tokens(s: str) -> [str] {
    let out: [str] = []
    let cur = ""
    for c in s {
        if c == ";" { break }
        if c == " " or c == "\t" {
            if len(cur) > 0 { out.append(cur) }
            cur = ""
        } else {
            cur = cur + c
        }
    }
    if len(cur) > 0 { out.append(cur) }
    return out
}

fn parse_push(s: str) -> (bool, int) {
    let neg = false
    let i = 0
    if len(s) > 0 and s[0] == "-" {
        neg = true
        i = 1
    }
    if i >= len(s) { return (false, 0) }
    let m = big(0)
    for j in range(i, len(s)) {
        let c = s[j]
        if not is_digit(c) { return (false, 0) }
        m = m * big(10) + big(ord(c) - 48)
    }
    if neg {
        if m > big(9223372036854775808) { return (false, 0) }
        return (true, int(-m))
    }
    if m > BMAX { return (false, 0) }
    return (true, int(m))
}

fn parse_cell(s: str) -> (bool, int) {
    if len(s) == 0 { return (false, 0) }
    let v = 0
    for j in range(len(s)) {
        let c = s[j]
        if not is_digit(c) { return (false, 0) }
        v = v * 10 + (ord(c) - 48)
        if v > 1000 { v = 1000 }
    }
    if v > 255 { return (false, 0) }
    return (true, v)
}

# value of a push/load/store operand: a number literal or a constant name
fn num_operand(a: str, consts: {str: int}) -> (bool, int) {
    if valid_label(a) {
        if a in consts { return (true, consts[a]) }
        return (false, 0)
    }
    return parse_push(a)
}

fn arg_count(op: str) -> int {
    if op in ONE_OPS { return 1 }
    if op in ZERO_OPS { return 0 }
    return -1
}

fn check_const(ins: [str], consts: {str: int}) -> str {
    if len(ins) - 1 != 2 { return "wrong operand count" }
    let name = ins[1]
    if not valid_label(name) { return "bad operand " + name }
    let ok, v = parse_push(ins[2])
    if not ok { return "bad operand " + ins[2] }
    if name in consts { return "duplicate constant " + name }
    consts[name] = v
    return ""
}

fn check_line(ins: [str], defined: {str: int}, consts: {str: int}) -> str {
    let op = ins[0]
    let k = arg_count(op)
    if k < 0 { return "unknown instruction " + op }
    if len(ins) - 1 != k { return "wrong operand count" }
    if k == 0 { return "" }
    let a = ins[1]
    if op == "push" {
        if valid_label(a) {
            if not (a in consts) { return "undefined constant " + a }
            return ""
        }
        let ok, v = parse_push(a)
        if not ok { return "bad operand " + a }
        return ""
    }
    if op == "load" or op == "store" {
        if valid_label(a) {
            if not (a in consts) { return "undefined constant " + a }
            let cv = consts[a]
            if cv < 0 or cv > 255 { return "bad operand " + a }
            return ""
        }
        let ok, v = parse_cell(a)
        if not ok { return "bad operand " + a }
        return ""
    }
    if not valid_label(a) { return "bad operand " + a }
    if not (a in defined) { return "undefined label " + a }
    return ""
}

fn make_ins(ins: [str], line: int, consts: {str: int}) -> Ins {
    let op = ins[0]
    let num = 0
    let arg = ""
    if len(ins) > 1 {
        let a = ins[1]
        if op == "push" or op == "load" or op == "store" {
            let ok, v = num_operand(a, consts)
            num = v
        } else {
            arg = a
        }
    }
    return Ins(op, num, arg, line)
}

fn need_count(op: str) -> int {
    if op == "pop" or op == "neg" or op == "not" or op == "dup" or op == "store" or op == "loadi" or op == "jz" or op == "jnz" or op == "print" or op == "emit" {
        return 1
    }
    if op == "swap" or op == "over" or op == "add" or op == "sub" or op == "mul" or op == "div" or op == "mod" or op == "eq" or op == "lt" or op == "gt" or op == "storei" {
        return 2
    }
    if op == "rot" { return 3 }
    return 0
}

fn run_op(ins: Ins, pc: int, st: [int], cs: [int], mem: [int], data: [int], outs: [str], labels: {str: int}) -> (str, int) {
    let op = ins.op
    let n = len(st)
    let nxt = pc + 1
    if n < need_count(op) { return ("stack underflow", nxt) }
    if op == "push" {
        if n >= 1000 { return ("stack overflow", nxt) }
        st.append(ins.num)
    } elif op == "pop" {
        st.pop()
    } elif op == "dup" {
        if n >= 1000 { return ("stack overflow", nxt) }
        st.append(st[n - 1])
    } elif op == "swap" {
        let b = st.pop()
        let a = st.pop()
        st.append(b)
        st.append(a)
    } elif op == "over" {
        if n >= 1000 { return ("stack overflow", nxt) }
        st.append(st[n - 2])
    } elif op == "rot" {
        let c = st.pop()
        let b = st.pop()
        let a = st.pop()
        st.append(b)
        st.append(c)
        st.append(a)
    } elif op == "add" or op == "sub" or op == "mul" or op == "div" or op == "mod" {
        let a = st[n - 2]
        let b = st[n - 1]
        if (op == "div" or op == "mod") and b == 0 { return ("division by zero", nxt) }
        let r = big(0)
        if op == "add" {
            r = big(a) + big(b)
        } elif op == "sub" {
            r = big(a) - big(b)
        } elif op == "mul" {
            r = big(a) * big(b)
        } elif op == "div" {
            r = trunc_div(big(a), big(b))
        } else {
            r = trunc_mod(big(a), big(b))
        }
        if r > BMAX or r < BMIN { return ("integer overflow", nxt) }
        st.pop()
        st.pop()
        st.append(int(r))
    } elif op == "neg" {
        let r = -big(st[n - 1])
        if r > BMAX { return ("integer overflow", nxt) }
        st.pop()
        st.append(int(r))
    } elif op == "eq" or op == "lt" or op == "gt" {
        let a = st[n - 2]
        let b = st[n - 1]
        let t = false
        if op == "eq" {
            t = a == b
        } elif op == "lt" {
            t = a < b
        } else {
            t = a > b
        }
        st.pop()
        st.pop()
        if t {
            st.append(1)
        } else {
            st.append(0)
        }
    } elif op == "not" {
        let a = st.pop()
        if a == 0 {
            st.append(1)
        } else {
            st.append(0)
        }
    } elif op == "depth" {
        if n >= 1000 { return ("stack overflow", nxt) }
        st.append(n)
    } elif op == "load" {
        if n >= 1000 { return ("stack overflow", nxt) }
        st.append(mem[ins.num])
    } elif op == "store" {
        let v = st.pop()
        mem[ins.num] = v
    } elif op == "loadi" {
        let k = st[n - 1]
        if k < 0 or k > 255 { return ("bad address", nxt) }
        st.pop()
        st.append(mem[k])
    } elif op == "storei" {
        let v = st[n - 2]
        let k = st[n - 1]
        if k < 0 or k > 255 { return ("bad address", nxt) }
        st.pop()
        st.pop()
        mem[k] = v
    } elif op == "jmp" {
        return ("", labels[ins.arg])
    } elif op == "jz" or op == "jnz" {
        let a = st.pop()
        let jump = a == 0
        if op == "jnz" { jump = not jump }
        if jump { return ("", labels[ins.arg]) }
    } elif op == "call" {
        if len(cs) >= 100 { return ("call stack overflow", nxt) }
        cs.append(nxt)
        return ("", labels[ins.arg])
    } elif op == "ret" {
        if len(cs) == 0 { return ("return without call", nxt) }
        let p = cs.pop()
        return ("", p)
    } elif op == "print" {
        let a = st.pop()
        outs.append(str(a) + "\n")
    } elif op == "emit" {
        let a = st[n - 1]
        if a != 10 and (a < 32 or a > 126) { return ("bad character", nxt) }
        st.pop()
        outs.append(chr(a))
    } elif op == "read" {
        if len(data) == 0 { return ("end of input", nxt) }
        if n >= 1000 { return ("stack overflow", nxt) }
        st.append(data.pop(0))
    }
    return ("", nxt)
}

fn main() {
    let text = read_all()
    let lines = text.splitlines()
    let sep = len(lines)
    for i in range(len(lines)) {
        if lines[i] == "---" {
            sep = i
            break
        }
    }

    let plines: [PLine] = []
    for i in range(sep) {
        let toks = tokens(lines[i])
        let hasl = false
        let lbl = ""
        let ins: [str] = toks
        if len(toks) > 0 and toks[0].endswith(":") {
            hasl = true
            lbl = toks[0][0:len(toks[0]) - 1]
            ins = toks[1:]
        }
        plines.append(PLine(hasl, lbl, ins, i + 1))
    }

    let n = len(plines)
    let errs: [str] = []
    for i in range(n) {
        errs.append("")
    }
    let defined: {str: int} = {}
    for i in range(n) {
        let pl = plines[i]
        if pl.hasl {
            if not valid_label(pl.lbl) {
                errs[i] = "bad label"
            } elif pl.lbl in defined {
                errs[i] = "duplicate label " + pl.lbl
            } else {
                defined[pl.lbl] = i + 1
            }
        }
    }

    # constants, in line order (duplicates and bad values are per line)
    let consts: {str: int} = {}
    for i in range(n) {
        let pl = plines[i]
        if errs[i] == "" and len(pl.ins) > 0 and pl.ins[0] == "const" {
            errs[i] = check_const(pl.ins, consts)
        }
    }

    # instructions, after all constants are known
    for i in range(n) {
        let pl = plines[i]
        if errs[i] == "" and len(pl.ins) > 0 and pl.ins[0] != "const" {
            errs[i] = check_line(pl.ins, defined, consts)
        }
    }

    let nbad = 0
    for i in range(n) {
        if errs[i] != "" {
            nbad += 1
            let m = errs[i]
            print(f"error line {i + 1}: {m}")
        }
    }
    if nbad > 0 {
        print(f"failed: {nbad}")
        return
    }

    let labels: {str: int} = {}
    let pending: [str] = []
    let prog: [Ins] = []
    for i in range(n) {
        let pl = plines[i]
        if pl.hasl { pending.append(pl.lbl) }
        if len(pl.ins) > 0 and pl.ins[0] != "const" {
            let idx = len(prog)
            for p in pending {
                labels[p] = idx
            }
            pending = []
            prog.append(make_ins(pl.ins, pl.line, consts))
        }
    }
    for p in pending {
        labels[p] = len(prog)
    }

    let st: [int] = []
    let cs: [int] = []
    let mem: [int] = []
    for i in range(256) {
        mem.append(0)
    }
    let data: [int] = []
    for i in range(sep + 1, len(lines)) {
        for tok in tokens(lines[i]) {
            data.append(int(tok))
        }
    }
    let outs: [str] = []
    let pc = 0
    let steps = 0
    let maxd = 0
    let failed = false
    let fail_line = 0
    let fail_msg = ""
    while pc < len(prog) {
        if steps >= 100000 {
            failed = true
            fail_line = prog[pc].line
            fail_msg = "step limit"
            break
        }
        let ins = prog[pc]
        steps += 1
        if ins.op == "halt" { break }
        let err, nxt = run_op(ins, pc, st, cs, mem, data, outs, labels)
        if err != "" {
            failed = true
            fail_line = ins.line
            fail_msg = err
            break
        }
        pc = nxt
        if len(st) > maxd { maxd = len(st) }
    }

    let out_text = "".join(outs)
    if len(out_text) > 0 and not out_text.endswith("\n") { out_text = out_text + "\n" }
    print(out_text, end="")
    if failed {
        print(f"error line {fail_line}: {fail_msg}")
    } else {
        print("halted")
    }
    print(f"steps {steps} max {maxd}")
    let sp: [str] = []
    for v in st {
        sp.append(str(v))
    }
    if len(sp) == 0 {
        print("stack: empty")
    } else {
        print("stack: " + " ".join(sp))
    }
    let mp: [str] = []
    for k in range(256) {
        if mem[k] != 0 { mp.append(f"{k}={mem[k]}") }
    }
    if len(mp) == 0 {
        print("memory: empty")
    } else {
        print("memory: " + " ".join(mp))
    }
}
```