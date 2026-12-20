```zepto
struct Ins {
    line: int,
    name: str,
    arg: int,
    sarg: str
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
        if first and not alpha {
            return false
        }
        if not alpha and not digit {
            return false
        }
        first = false
    }
    return true
}

fn parse_num(s: str) -> int? {
    let body = s
    let neg = false
    if s.startswith("-") {
        neg = true
        body = s[1:]
    }
    if len(body) == 0 {
        return none
    }
    let v = big(0)
    for c in body {
        let d = ord(c) - 48
        if d < 0 or d > 9 {
            return none
        }
        v = v * big(10) + big(d)
    }
    if neg {
        v = big(0) - v
    }
    if v < big(-9223372036854775807) - big(1) or v > big(9223372036854775807) {
        return none
    }
    return int(v)
}

fn parse_addr(s: str) -> int {
    if len(s) == 0 {
        return -1
    }
    let v = 0
    for c in s {
        let d = ord(c) - 48
        if d < 0 or d > 9 {
            return -1
        }
        v = v * 10 + d
        if v > 255 {
            v = 256
        }
    }
    if v > 255 {
        return -1
    }
    return v
}

fn arity_of(nm: str) -> int {
    if nm in ["push", "load", "store", "jmp", "jz", "jnz", "call"] {
        return 1
    }
    if nm in ["pop", "dup", "swap", "over", "rot", "add", "sub", "mul", "div", "mod", "neg", "eq", "lt", "gt", "not", "depth", "loadi", "storei", "ret", "print", "emit", "read", "halt"] {
        return 0
    }
    return -1
}

fn need_of(nm: str) -> int {
    if nm in ["rot"] {
        return 3
    }
    if nm in ["swap", "over", "add", "sub", "mul", "div", "mod", "eq", "lt", "gt", "storei"] {
        return 2
    }
    if nm in ["pop", "dup", "neg", "not", "store", "loadi", "jz", "jnz", "print", "emit"] {
        return 1
    }
    return 0
}

fn produce_of(nm: str) -> int {
    if nm in ["dup", "swap"] {
        return 2
    }
    if nm in ["over", "rot"] {
        return 3
    }
    if nm in ["push", "depth", "load", "read", "loadi", "add", "sub", "mul", "div", "mod", "neg", "eq", "lt", "gt", "not"] {
        return 1
    }
    return 0
}

fn exact_op(nm: str, a: int, b: int) -> int? {
    let r = big(0)
    if nm == "add" {
        r = big(a) + big(b)
    } elif nm == "sub" {
        r = big(a) - big(b)
    } elif nm == "mul" {
        r = big(a) * big(b)
    } else {
        r = big(0) - big(a)
    }
    if r < big(-9223372036854775807) - big(1) or r > big(9223372036854775807) {
        return none
    }
    return int(r)
}

fn spec_err(nm: str, st: [int], cs_len: int, inp_left: int) -> str {
    let sz = len(st)
    let minv = -9223372036854775807 - 1
    if nm == "add" or nm == "sub" or nm == "mul" {
        if exact_op(nm, st[sz - 2], st[sz - 1]) == none {
            return "integer overflow"
        }
        return ""
    }
    if nm == "div" or nm == "mod" {
        if st[sz - 1] == 0 {
            return "division by zero"
        }
        if nm == "div" and st[sz - 2] == minv and st[sz - 1] == -1 {
            return "integer overflow"
        }
        return ""
    }
    if nm == "neg" {
        if exact_op("neg", st[sz - 1], 0) == none {
            return "integer overflow"
        }
        return ""
    }
    if nm == "loadi" or nm == "storei" {
        let k = st[sz - 1]
        if k < 0 or k > 255 {
            return "bad address"
        }
        return ""
    }
    if nm == "emit" {
        let c = st[sz - 1]
        if c == 10 or (c >= 32 and c <= 126) {
            return ""
        }
        return "bad character"
    }
    if nm == "call" {
        if cs_len >= 100 {
            return "call stack overflow"
        }
        return ""
    }
    if nm == "ret" {
        if cs_len == 0 {
            return "return without call"
        }
        return ""
    }
    if nm == "read" {
        if inp_left <= 0 {
            return "end of input"
        }
        return ""
    }
    return ""
}

fn main() {
    let lines = read_lines()
    let sep = -1
    let i = 0
    while i < len(lines) {
        if sep < 0 and lines[i] == "---" {
            sep = i
        }
        i += 1
    }
    let prog: [str] = lines
    let data: [int] = []
    if sep >= 0 {
        prog = lines[:sep]
        for j in range(sep + 1, len(lines)) {
            for t in lines[j].split() {
                let v = parse_num(t)
                if v != none {
                    data.append(v ?? 0)
                }
            }
        }
    }

    let instrs: [Ins] = []
    let labels: {str: int} = {}
    let lerr: [str] = []
    let lchk: [str] = []
    for li in range(len(prog)) {
        let ln = li + 1
        let text = prog[li]
        let ci = text.find(";")
        if ci >= 0 {
            text = text[:ci]
        }
        let toks = text.split()
        let msg = ""
        let rest = toks
        let chk = ""
        if len(toks) > 0 and toks[0].endswith(":") {
            let name = toks[0][:len(toks[0]) - 1]
            rest = toks[1:]
            if not valid_label(name) {
                msg = "bad label"
            } elif name in labels {
                msg = "duplicate label " + name
            } else {
                labels[name] = len(instrs)
            }
        }
        if len(rest) > 0 {
            let nm = rest[0]
            let ops = rest[1:]
            let arg = 0
            let sarg = ""
            if msg == "" {
                let ar = arity_of(nm)
                if ar < 0 {
                    msg = "unknown instruction " + nm
                } elif len(ops) != ar {
                    msg = "wrong operand count"
                } elif nm == "push" {
                    let pv = parse_num(ops[0])
                    if pv == none {
                        msg = "bad operand " + ops[0]
                    } else {
                        arg = pv ?? 0
                    }
                } elif nm == "load" or nm == "store" {
                    let pa = parse_addr(ops[0])
                    if pa < 0 {
                        msg = "bad operand " + ops[0]
                    } else {
                        arg = pa
                    }
                } elif nm == "jmp" or nm == "jz" or nm == "jnz" or nm == "call" {
                    if valid_label(ops[0]) {
                        sarg = ops[0]
                        chk = ops[0]
                    } else {
                        msg = "bad operand " + ops[0]
                    }
                }
            }
            instrs.append(Ins(ln, nm, arg, sarg))
        }
        lerr.append(msg)
        lchk.append(chk)
    }

    let nerr = 0
    for li in range(len(prog)) {
        if lerr[li] == "" and lchk[li] != "" and not (lchk[li] in labels) {
            lerr[li] = "undefined label " + lchk[li]
        }
        if lerr[li] != "" {
            nerr += 1
        }
    }
    if nerr > 0 {
        for li in range(len(prog)) {
            let le = lerr[li]
            if le != "" {
                print("error line " + str(li + 1) + ": " + le)
            }
        }
        print("failed: " + str(nerr))
        return
    }

    let n = len(instrs)
    let st: [int] = []
    let cs: [int] = []
    let mem = [0] * 256
    let parts: [str] = []
    let pc = 0
    let steps = 0
    let maxd = 0
    let inp = 0
    let errline = 0
    let errmsg = ""
    let stop = false
    while pc < n and not stop {
        if steps >= 100000 {
            errline = instrs[pc].line
            errmsg = "step limit"
            break
        }
        let ins = instrs[pc]
        let nm = ins.name
        let sz = len(st)
        steps += 1
        let need = need_of(nm)
        let msg = ""
        if sz < need {
            msg = "stack underflow"
        } else {
            msg = spec_err(nm, st, len(cs), len(data) - inp)
        }
        if msg == "" and sz - need + produce_of(nm) > 1000 {
            msg = "stack overflow"
        }
        if msg != "" {
            errline = ins.line
            errmsg = msg
            break
        }
        let npc = pc + 1
        if nm == "push" {
            st.append(ins.arg)
        } elif nm == "pop" {
            st.pop()
        } elif nm == "dup" {
            st.append(st[sz - 1])
        } elif nm == "swap" {
            let t = st[sz - 1]
            st[sz - 1] = st[sz - 2]
            st[sz - 2] = t
        } elif nm == "over" {
            st.append(st[sz - 2])
        } elif nm == "rot" {
            let ra = st[sz - 3]
            st[sz - 3] = st[sz - 2]
            st[sz - 2] = st[sz - 1]
            st[sz - 1] = ra
        } elif nm == "add" or nm == "sub" or nm == "mul" {
            let r = exact_op(nm, st[sz - 2], st[sz - 1]) ?? 0
            st.pop()
            st.pop()
            st.append(r)
        } elif nm == "div" or nm == "mod" {
            let a = st[sz - 2]
            let b = st[sz - 1]
            let r = 0
            if nm == "div" {
                r = trunc_div(a, b)
            } elif b == -1 {
                r = 0
            } else {
                r = trunc_mod(a, b)
            }
            st.pop()
            st.pop()
            st.append(r)
        } elif nm == "neg" {
            let r = exact_op("neg", st[sz - 1], 0) ?? 0
            st.pop()
            st.append(r)
        } elif nm == "eq" or nm == "lt" or nm == "gt" {
            let a = st[sz - 2]
            let b = st[sz - 1]
            let r = 0
            if nm == "eq" and a == b {
                r = 1
            }
            if nm == "lt" and a < b {
                r = 1
            }
            if nm == "gt" and a > b {
                r = 1
            }
            st.pop()
            st.pop()
            st.append(r)
        } elif nm == "not" {
            let a = st[sz - 1]
            st.pop()
            if a == 0 {
                st.append(1)
            } else {
                st.append(0)
            }
        } elif nm == "depth" {
            st.append(sz)
        } elif nm == "load" {
            st.append(mem[ins.arg])
        } elif nm == "store" {
            let v = st[sz - 1]
            st.pop()
            mem[ins.arg] = v
        } elif nm == "loadi" {
            let k = st[sz - 1]
            st.pop()
            st.append(mem[k])
        } elif nm == "storei" {
            let v = st[sz - 2]
            let k = st[sz - 1]
            st.pop()
            st.pop()
            mem[k] = v
        } elif nm == "jmp" {
            npc = labels[ins.sarg]
        } elif nm == "jz" or nm == "jnz" {
            let a = st[sz - 1]
            st.pop()
            let jump = false
            if nm == "jz" and a == 0 {
                jump = true
            }
            if nm == "jnz" and a != 0 {
                jump = true
            }
            if jump {
                npc = labels[ins.sarg]
            }
        } elif nm == "call" {
            cs.append(pc + 1)
            npc = labels[ins.sarg]
        } elif nm == "ret" {
            let rv = cs[len(cs) - 1]
            cs.pop()
            npc = rv
        } elif nm == "print" {
            let a = st[sz - 1]
            st.pop()
            parts.append(str(a) + "\n")
        } elif nm == "emit" {
            let a = st[sz - 1]
            st.pop()
            parts.append(chr(a))
        } elif nm == "read" {
            st.append(data[inp])
            inp += 1
        } elif nm == "halt" {
            stop = true
        }
        pc = npc
        if len(st) > maxd {
            maxd = len(st)
        }
    }

    let out = "".join(parts)
    if len(out) > 0 and not out.endswith("\n") {
        out += "\n"
    }
    print(out, end="")

    if errmsg == "" {
        print("halted")
    } else {
        print("error line " + str(errline) + ": " + errmsg)
    }
    print("steps " + str(steps) + " max " + str(maxd))
    if len(st) == 0 {
        print("stack: empty")
    } else {
        let sv: [str] = []
        for x in st {
            sv.append(str(x))
        }
        print("stack: " + " ".join(sv))
    }
    let mv: [str] = []
    for k in range(256) {
        if mem[k] != 0 {
            mv.append(str(k) + "=" + str(mem[k]))
        }
    }
    if len(mv) == 0 {
        print("memory: empty")
    } else {
        print("memory: " + " ".join(mv))
    }
}
```