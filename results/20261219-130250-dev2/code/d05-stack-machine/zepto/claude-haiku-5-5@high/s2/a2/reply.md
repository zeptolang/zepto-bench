The bug was in the parser: it checked undefined labels while reading the program, so a jump to a label defined later (like `done` here) was flagged. I've split parsing into two passes. The first pass collects every label and its address, and the second pass checks the instructions, so forward references work.

```zepto
# Stack machine: assembler and simulator

fn is_letter(c: str) -> bool {
    return (c >= "a" and c <= "z") or (c >= "A" and c <= "Z")
}

fn is_digit(c: str) -> bool {
    return c >= "0" and c <= "9"
}

fn all_digits(s: str) -> bool {
    if len(s) == 0 {
        return false
    }
    for i in range(len(s)) {
        if not is_digit(s[i]) {
            return false
        }
    }
    return true
}

fn strip_zeros(s: str) -> str {
    let i = 0
    while i < len(s) - 1 and s[i] == "0" {
        i += 1
    }
    return s[i:]
}

fn valid_int(s: str) -> bool {
    let body = s
    let neg = false
    if len(s) > 0 and s[0] == "-" {
        neg = true
        body = s[1:]
    }
    if not all_digits(body) {
        return false
    }
    let d = strip_zeros(body)
    if len(d) > 19 {
        return false
    }
    if len(d) < 19 {
        return true
    }
    if neg {
        return d <= "9223372036854775808"
    }
    return d <= "9223372036854775807"
}

fn valid_cell(s: str) -> bool {
    if not all_digits(s) {
        return false
    }
    let d = strip_zeros(s)
    if len(d) > 3 {
        return false
    }
    return len(d) < 3 or d <= "255"
}

fn valid_label(s: str) -> bool {
    if len(s) == 0 {
        return false
    }
    if not (is_letter(s[0]) or s[0] == "_") {
        return false
    }
    for i in range(1, len(s)) {
        let c = s[i]
        if not (is_letter(c) or is_digit(c) or c == "_") {
            return false
        }
    }
    return true
}

fn arity(op: str) -> int {
    let one = {"push", "load", "store", "jmp", "jz", "jnz", "call"}
    let zero = {"pop", "dup", "swap", "over", "rot", "add", "sub", "mul", "div", "mod", "neg", "eq", "lt", "gt", "not", "depth", "loadi", "storei", "ret", "print", "emit", "read", "halt"}
    if op in one {
        return 1
    }
    if op in zero {
        return 0
    }
    return -1
}

fn need_of(op: str) -> int {
    let n0 = {"push", "depth", "load", "jmp", "call", "ret", "read", "halt"}
    let n1 = {"pop", "dup", "neg", "not", "store", "loadi", "jz", "jnz", "print", "emit"}
    if op in n0 {
        return 0
    }
    if op in n1 {
        return 1
    }
    if op == "rot" {
        return 3
    }
    return 2
}

fn fits(r: big) -> bool {
    return r >= big(-9223372036854775807) - 1 and r <= big(9223372036854775807)
}

fn main() {
    let lines = read_lines()
    let sep = 0
    while sep < len(lines) and lines[sep] != "---" {
        sep += 1
    }
    let plines = lines[:sep]
    let inp: [int] = []
    if sep + 1 < len(lines) {
        for ln in lines[sep + 1:] {
            for t in ln.split() {
                inp.append(int(t))
            }
        }
    }

    # ---- pass 1: labels ----
    let labels: {str: int} = {}
    let lab_msgs: [str] = []
    let ins_src: [str] = []
    let ninstr = 0
    for i in range(len(plines)) {
        let code = plines[i]
        let ci = code.find(";")
        if ci >= 0 {
            code = code[:ci]
        }
        let toks = code.split()
        let ins = toks
        let lm = ""
        if len(toks) > 0 and toks[0].endswith(":") {
            let lab = toks[0][:len(toks[0]) - 1]
            ins = toks[1:]
            if not valid_label(lab) {
                lm = "bad label"
            } elif lab in labels {
                lm = "duplicate label " + lab
            } else {
                labels[lab] = ninstr
            }
        }
        lab_msgs.append(lm)
        ins_src.append(" ".join(ins))
        if len(ins) > 0 {
            ninstr += 1
        }
    }

    # ---- pass 2: instructions ----
    let ops: [str] = []
    let args: [str] = []
    let lns: [int] = []
    let errs: [str] = []
    for i in range(len(plines)) {
        let lineno = i + 1
        let msg = lab_msgs[i]
        let ins = ins_src[i].split()
        if msg == "" and len(ins) > 0 {
            let name = ins[0]
            let ar = arity(name)
            let a = ""
            if ar < 0 {
                msg = "unknown instruction " + name
            } elif len(ins) - 1 != ar {
                msg = "wrong operand count"
            } elif ar == 1 {
                a = ins[1]
                if name == "push" {
                    if not valid_int(a) {
                        msg = "bad operand " + a
                    }
                } elif name == "load" or name == "store" {
                    if not valid_cell(a) {
                        msg = "bad operand " + a
                    }
                } else {
                    if not valid_label(a) {
                        msg = "bad operand " + a
                    } elif not (a in labels) {
                        msg = "undefined label " + a
                    }
                }
            }
            if msg == "" {
                ops.append(name)
                args.append(a)
                lns.append(lineno)
            }
        }
        if msg != "" {
            errs.append("error line " + str(lineno) + ": " + msg)
        }
    }

    let nbad = len(errs)
    if nbad > 0 {
        for e in errs {
            print(e)
        }
        print("failed: " + str(nbad))
        return
    }

    # ---- run ----
    let n = len(ops)
    let st: [int] = []
    let cs: [int] = []
    let mem: [int] = [0] * 256
    let out: [str] = []
    let pc = 0
    let steps = 0
    let maxd = 0
    let pos = 0
    let status = "halted"
    while pc < n {
        if steps >= 100000 {
            status = "error line " + str(lns[pc]) + ": step limit"
            break
        }
        let op = ops[pc]
        let line = lns[pc]
        let k = len(st)
        let need = need_of(op)
        let err = ""
        let nxt = pc + 1
        if k < need {
            err = "stack underflow"
        } elif op == "push" {
            if k >= 1000 {
                err = "stack overflow"
            } else {
                st.append(int(args[pc]))
            }
        } elif op == "pop" {
            st.pop()
        } elif op == "dup" {
            if k >= 1000 {
                err = "stack overflow"
            } else {
                st.append(st[k - 1])
            }
        } elif op == "swap" {
            let t = st[k - 1]
            st[k - 1] = st[k - 2]
            st[k - 2] = t
        } elif op == "over" {
            if k >= 1000 {
                err = "stack overflow"
            } else {
                st.append(st[k - 2])
            }
        } elif op == "rot" {
            let a = st[k - 3]
            let b = st[k - 2]
            let c = st[k - 1]
            st[k - 3] = b
            st[k - 2] = c
            st[k - 1] = a
        } elif op == "add" or op == "sub" or op == "mul" or op == "div" or op == "mod" {
            let a = st[k - 2]
            let b = st[k - 1]
            if (op == "div" or op == "mod") and b == 0 {
                err = "division by zero"
            } else {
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
                if fits(r) {
                    st.pop()
                    st[k - 2] = int(r)
                } else {
                    err = "integer overflow"
                }
            }
        } elif op == "eq" or op == "lt" or op == "gt" {
            let a = st[k - 2]
            let b = st[k - 1]
            let r = 0
            if op == "eq" and a == b {
                r = 1
            } elif op == "lt" and a < b {
                r = 1
            } elif op == "gt" and a > b {
                r = 1
            }
            st.pop()
            st[k - 2] = r
        } elif op == "not" {
            if st[k - 1] == 0 {
                st[k - 1] = 1
            } else {
                st[k - 1] = 0
            }
        } elif op == "neg" {
            let r = big(0) - big(st[k - 1])
            if fits(r) {
                st[k - 1] = int(r)
            } else {
                err = "integer overflow"
            }
        } elif op == "depth" {
            if k >= 1000 {
                err = "stack overflow"
            } else {
                st.append(k)
            }
        } elif op == "load" {
            if k >= 1000 {
                err = "stack overflow"
            } else {
                st.append(mem[int(args[pc])])
            }
        } elif op == "store" {
            let v = st.pop()
            mem[int(args[pc])] = v
        } elif op == "loadi" {
            let a = st[k - 1]
            if a < 0 or a > 255 {
                err = "bad address"
            } else {
                st[k - 1] = mem[a]
            }
        } elif op == "storei" {
            let a = st[k - 1]
            let v = st[k - 2]
            if a < 0 or a > 255 {
                err = "bad address"
            } else {
                st.pop()
                st.pop()
                mem[a] = v
            }
        } elif op == "jmp" {
            nxt = labels[args[pc]]
        } elif op == "jz" {
            let v = st.pop()
            if v == 0 {
                nxt = labels[args[pc]]
            }
        } elif op == "jnz" {
            let v = st.pop()
            if v != 0 {
                nxt = labels[args[pc]]
            }
        } elif op == "call" {
            if len(cs) >= 100 {
                err = "call stack overflow"
            } else {
                cs.append(pc + 1)
                nxt = labels[args[pc]]
            }
        } elif op == "ret" {
            if len(cs) == 0 {
                err = "return without call"
            } else {
                nxt = cs.pop()
            }
        } elif op == "print" {
            let v = st.pop()
            out.append(str(v) + "\n")
        } elif op == "emit" {
            let a = st[k - 1]
            if a == 10 or (a >= 32 and a <= 126) {
                st.pop()
                out.append(chr(a))
            } else {
                err = "bad character"
            }
        } elif op == "read" {
            if pos >= len(inp) {
                err = "end of input"
            } elif k >= 1000 {
                err = "stack overflow"
            } else {
                st.append(inp[pos])
                pos += 1
            }
        }

        if err != "" {
            status = "error line " + str(line) + ": " + err
            steps += 1
            break
        }
        if op == "halt" {
            steps += 1
            break
        }
        steps += 1
        if len(st) > maxd {
            maxd = len(st)
        }
        pc = nxt
    }

    # ---- output ----
    let text = "".join(out)
    if len(text) > 0 and not text.endswith("\n") {
        text = text + "\n"
    }
    print(text, end="")
    print(status)
    print("steps " + str(steps) + " max " + str(maxd))
    let sp: [str] = []
    for v in st {
        sp.append(str(v))
    }
    if len(st) == 0 {
        print("stack: empty")
    } else {
        print("stack: " + " ".join(sp))
    }
    let mp: [str] = []
    for c in range(256) {
        if mem[c] != 0 {
            mp.append(str(c) + "=" + str(mem[c]))
        }
    }
    if len(mp) == 0 {
        print("memory: empty")
    } else {
        print("memory: " + " ".join(mp))
    }
}
```