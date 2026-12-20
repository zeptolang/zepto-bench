```zepto
# Stack machine: assembler and simulator.

fn strip_cr(s: str) -> str {
    if len(s) > 0 and s[len(s) - 1] == "\x0d" {
        return s[:len(s) - 1]
    }
    return s
}

fn valid_label(s: str) -> bool {
    if len(s) == 0 {
        return false
    }
    for i in range(len(s)) {
        let c = s[i]
        let ok = (c >= "a" and c <= "z") or (c >= "A" and c <= "Z") or c == "_"
        if i > 0 and c >= "0" and c <= "9" {
            ok = true
        }
        if not ok {
            return false
        }
    }
    return true
}

fn parse_num(s: str) -> int? {
    let neg = false
    let d = s
    if len(s) > 0 and s[0] == "-" {
        neg = true
        d = s[1:]
    }
    if len(d) == 0 {
        return none
    }
    for c in d {
        if c < "0" or c > "9" {
            return none
        }
    }
    let i = 0
    while i < len(d) - 1 and d[i] == "0" {
        i += 1
    }
    let m = d[i:]
    let lim = "9223372036854775807"
    if neg {
        lim = "9223372036854775808"
    }
    if len(m) > len(lim) or (len(m) == len(lim) and m > lim) {
        return none
    }
    let v = 0
    for c in m {
        let dig = ord(c) - 48
        if neg {
            v = v * 10 - dig
        } else {
            v = v * 10 + dig
        }
    }
    return v
}

fn parse_cell(s: str) -> int? {
    if len(s) == 0 {
        return none
    }
    for c in s {
        if c < "0" or c > "9" {
            return none
        }
    }
    let i = 0
    while i < len(s) - 1 and s[i] == "0" {
        i += 1
    }
    let m = s[i:]
    if len(m) > 3 {
        return none
    }
    let v = 0
    for c in m {
        v = v * 10 + ord(c) - 48
    }
    if v > 255 {
        return none
    }
    return v
}

fn arity(name: str) -> int {
    let ones = ["push", "load", "store", "jmp", "jz", "jnz", "call"]
    let zeros = ["pop", "dup", "swap", "over", "rot", "add", "sub", "mul", "div", "mod", "neg", "eq", "lt", "gt", "not", "depth", "loadi", "storei", "ret", "print", "emit", "read", "halt"]
    if name in ones {
        return 1
    }
    if name in zeros {
        return 0
    }
    return -1
}

fn is_jump(name: str) -> bool {
    return name == "jmp" or name == "jz" or name == "jnz" or name == "call"
}

fn stackop(st: [int], name: str) -> str {
    let d = len(st)
    if name == "pop" {
        if d < 1 {
            return "stack underflow"
        }
        st.pop()
        return ""
    }
    if name == "dup" {
        if d < 1 {
            return "stack underflow"
        }
        if d + 1 > 1000 {
            return "stack overflow"
        }
        st.append(st[d - 1])
        return ""
    }
    if name == "over" {
        if d < 2 {
            return "stack underflow"
        }
        if d + 1 > 1000 {
            return "stack overflow"
        }
        st.append(st[d - 2])
        return ""
    }
    if name == "swap" {
        if d < 2 {
            return "stack underflow"
        }
        let t = st[d - 1]
        st[d - 1] = st[d - 2]
        st[d - 2] = t
        return ""
    }
    if name == "rot" {
        if d < 3 {
            return "stack underflow"
        }
        let t = st[d - 3]
        st[d - 3] = st[d - 2]
        st[d - 2] = st[d - 1]
        st[d - 1] = t
        return ""
    }
    if name == "neg" or name == "not" {
        if d < 1 {
            return "stack underflow"
        }
        let a = st[d - 1]
        if name == "not" {
            if a == 0 {
                st[d - 1] = 1
            } else {
                st[d - 1] = 0
            }
        } else {
            if a == -9223372036854775807 - 1 {
                return "integer overflow"
            }
            st[d - 1] = -a
        }
        return ""
    }
    if d < 2 {
        return "stack underflow"
    }
    let a = st[d - 2]
    let b = st[d - 1]
    if name == "add" or name == "sub" or name == "mul" {
        let x = big(a)
        let y = big(b)
        let z = x + y
        if name == "sub" {
            z = x - y
        } elif name == "mul" {
            z = x * y
        }
        if z > big(9223372036854775807) or z < big(-9223372036854775807 - 1) {
            return "integer overflow"
        }
        st.pop()
        st.pop()
        st.append(int(z))
        return ""
    }
    if name == "div" or name == "mod" {
        if b == 0 {
            return "division by zero"
        }
        let q = 0
        if name == "div" {
            if b == -1 and a == -9223372036854775807 - 1 {
                return "integer overflow"
            }
            q = trunc_div(a, b)
        } else {
            if b == -1 {
                q = 0
            } else {
                q = trunc_mod(a, b)
            }
        }
        st.pop()
        st.pop()
        st.append(q)
        return ""
    }
    if name == "eq" or name == "lt" or name == "gt" {
        let t = 0
        if name == "eq" and a == b {
            t = 1
        } elif name == "lt" and a < b {
            t = 1
        } elif name == "gt" and a > b {
            t = 1
        }
        st.pop()
        st.pop()
        st.append(t)
        return ""
    }
    return ""
}

fn main() {
    let raw_lines = read_all().split("\n")
    let prog_lines: [str] = []
    let data_lines: [str] = []
    let seen = false
    for ln in raw_lines {
        if seen {
            data_lines.append(ln)
        } elif strip_cr(ln) == "---" {
            seen = true
        } else {
            prog_lines.append(ln)
        }
    }

    let errmsg: [str] = []
    let jname: [str] = []
    let inames: [str] = []
    let iargs: [str] = []
    let ivals: [int] = []
    let ilines: [int] = []
    let labels: {str: int} = {}

    for j in range(len(prog_lines)) {
        let line = strip_cr(prog_lines[j])
        let p = line.find(";")
        if p >= 0 {
            line = line[:p]
        }
        let inst = line.split()
        let err = ""
        let jn = ""
        let iv = 0
        if len(inst) > 0 and inst[0].endswith(":") {
            let lname = inst[0][:len(inst[0]) - 1]
            inst = inst[1:]
            if not valid_label(lname) {
                err = "bad label"
            } elif lname in labels {
                err = "duplicate label " + lname
            } else {
                labels[lname] = len(inames)
            }
        }
        let name = ""
        if len(inst) > 0 {
            name = inst[0]
        }
        if err == "" and len(inst) > 0 {
            let ar = arity(name)
            if ar < 0 {
                err = "unknown instruction " + name
            } elif len(inst) - 1 != ar {
                err = "wrong operand count"
            } elif name == "push" {
                let pv = parse_num(inst[1])
                if pv == none {
                    err = "bad operand " + inst[1]
                } else {
                    iv = pv!
                }
            } elif name == "load" or name == "store" {
                let cv = parse_cell(inst[1])
                if cv == none {
                    err = "bad operand " + inst[1]
                } else {
                    iv = cv!
                }
            } elif is_jump(name) {
                if valid_label(inst[1]) {
                    jn = inst[1]
                } else {
                    err = "bad operand " + inst[1]
                }
            }
        }
        if err == "" and len(inst) > 0 {
            inames.append(name)
            iargs.append(jn)
            ivals.append(iv)
            ilines.append(j + 1)
        }
        errmsg.append(err)
        jname.append(jn)
    }

    for k in range(len(errmsg)) {
        if errmsg[k] == "" and jname[k] != "" and jname[k] not in labels {
            errmsg[k] = "undefined label " + jname[k]
        }
    }

    let nerr = 0
    for k in range(len(errmsg)) {
        if errmsg[k] != "" {
            nerr += 1
            print("error line " + str(k + 1) + ": " + errmsg[k])
        }
    }
    if nerr > 0 {
        print("failed: " + str(nerr))
        return
    }

    let inp: [int] = []
    for ln in data_lines {
        for tok in ln.split() {
            let v = parse_num(tok)
            if v != none {
                inp.append(v!)
            }
        }
    }

    let st: [int] = []
    let mem: [int] = [0] * 256
    let cs: [int] = []
    let pc = 0
    let steps = 0
    let maxd = 0
    let n = len(inames)
    let err = ""
    let eline = 0
    let ipos = 0
    let last = -1

    while pc < n {
        if steps >= 100000 {
            err = "step limit"
            eline = ilines[pc]
            break
        }
        let name = inames[pc]
        let d = len(st)
        let arg = ivals[pc]
        let ferr = ""
        let nextpc = pc + 1
        let jt = 0
        if iargs[pc] != "" {
            jt = labels[iargs[pc]]
        }

        if name == "push" {
            if d + 1 > 1000 {
                ferr = "stack overflow"
            } else {
                st.append(arg)
            }
        } elif name == "depth" {
            if d + 1 > 1000 {
                ferr = "stack overflow"
            } else {
                st.append(d)
            }
        } elif name == "load" {
            if d + 1 > 1000 {
                ferr = "stack overflow"
            } else {
                st.append(mem[arg])
            }
        } elif name == "store" {
            if d < 1 {
                ferr = "stack underflow"
            } else {
                mem[arg] = st.pop()
            }
        } elif name == "loadi" {
            if d < 1 {
                ferr = "stack underflow"
            } elif st[d - 1] < 0 or st[d - 1] > 255 {
                ferr = "bad address"
            } else {
                st[d - 1] = mem[st[d - 1]]
            }
        } elif name == "storei" {
            if d < 2 {
                ferr = "stack underflow"
            } elif st[d - 1] < 0 or st[d - 1] > 255 {
                ferr = "bad address"
            } else {
                let k = st.pop()
                mem[k] = st.pop()
            }
        } elif name == "jmp" {
            nextpc = jt
        } elif name == "jz" {
            if d < 1 {
                ferr = "stack underflow"
            } else {
                let v = st.pop()
                if v == 0 {
                    nextpc = jt
                }
            }
        } elif name == "jnz" {
            if d < 1 {
                ferr = "stack underflow"
            } else {
                let v = st.pop()
                if v != 0 {
                    nextpc = jt
                }
            }
        } elif name == "call" {
            if len(cs) >= 100 {
                ferr = "call stack overflow"
            } else {
                cs.append(pc + 1)
                nextpc = jt
            }
        } elif name == "ret" {
            if len(cs) == 0 {
                ferr = "return without call"
            } else {
                nextpc = cs.pop()
            }
        } elif name == "print" {
            if d < 1 {
                ferr = "stack underflow"
            } else {
                let v = st.pop()
                print(str(v))
                last = 10
            }
        } elif name == "emit" {
            if d < 1 {
                ferr = "stack underflow"
            } elif not (st[d - 1] == 10 or (st[d - 1] >= 32 and st[d - 1] <= 126)) {
                ferr = "bad character"
            } else {
                let v = st.pop()
                print(chr(v), end="")
                last = v
            }
        } elif name == "read" {
            if ipos >= len(inp) {
                ferr = "end of input"
            } elif d + 1 > 1000 {
                ferr = "stack overflow"
            } else {
                st.append(inp[ipos])
                ipos += 1
            }
        } elif name == "halt" {
            steps += 1
            break
        } else {
            ferr = stackop(st, name)
        }

        if ferr != "" {
            err = ferr
            eline = ilines[pc]
            steps += 1
            break
        }
        steps += 1
        pc = nextpc
        if len(st) > maxd {
            maxd = len(st)
        }
    }

    if last != -1 and last != 10 {
        print("")
    }
    if err == "" {
        print("halted")
    } else {
        print("error line " + str(eline) + ": " + err)
    }
    print("steps " + str(steps) + " max " + str(maxd))
    if len(st) == 0 {
        print("stack: empty")
    } else {
        let parts: [str] = []
        for v in st {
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