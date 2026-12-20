# Changes

- **`const` lines:** a line whose instruction token is `const` defines a named constant. It is handled before the instruction arity check, so it never counts as an unknown instruction and never adds an op, which keeps labels pointing at the next real instruction.
- **Const errors:** checked in the requested order (operand count, NAME, VALUE, duplicate constant). Only error-free lines add to the `consts` map.
- **Constant references:** a `push`, `load` or `store` operand that has label-name form is a constant reference. Its value is resolved after the first pass, so constants can be used before they are defined. The `undefined constant X` check runs at the same point as `undefined label X`. For `load` and `store`, a value outside 0..255 gives `bad operand X` at that point.

```zepto
# Stack machine: assembler and simulator.

fn fits(r: big) -> bool {
    let hi = big(9223372036854775807)
    let lo = big(0) - hi - big(1)
    return r >= lo and r <= hi
}

fn valid_label(s: str) -> bool {
    let bs = s.bytes()
    if len(bs) == 0 { return false }
    for i in range(len(bs)) {
        let b = bs[i]
        let alpha = (b >= 65 and b <= 90) or (b >= 97 and b <= 122) or b == 95
        let digit = b >= 48 and b <= 57
        if i == 0 and not alpha { return false }
        if not alpha and not digit { return false }
    }
    return true
}

fn parse_num(s: str) -> int? {
    let bs = s.bytes()
    let neg = false
    let start = 0
    if len(bs) > 0 and bs[0] == 45 {
        neg = true
        start = 1
    }
    if start >= len(bs) { return none }
    for i in range(start, len(bs)) {
        if bs[i] < 48 or bs[i] > 57 { return none }
    }
    while start < len(bs) - 1 and bs[start] == 48 {
        start += 1
    }
    let nd = len(bs) - start
    if nd > 19 { return none }
    if nd == 19 {
        let bound = "9223372036854775807"
        if neg { bound = "9223372036854775808" }
        if s[start:] > bound { return none }
    }
    let v = 0
    for i in range(start, len(bs)) {
        let dg = bs[i] - 48
        if neg {
            v = v * 10 - dg
        } else {
            v = v * 10 + dg
        }
    }
    return v
}

fn parse_cell(s: str) -> int? {
    let bs = s.bytes()
    if len(bs) == 0 { return none }
    let v = 0
    for b in bs {
        if b < 48 or b > 57 { return none }
        if v < 1000 { v = v * 10 + (b - 48) }
    }
    if v > 255 { return none }
    return v
}

fn arity(op: str) -> int {
    let one = {"push", "load", "store", "jmp", "jz", "jnz", "call"}
    let zero = {"pop", "dup", "swap", "over", "rot", "add", "sub", "mul", "div", "mod", "neg", "eq", "lt", "gt", "not", "depth", "loadi", "storei", "ret", "print", "emit", "read", "halt"}
    if op in one { return 1 }
    if op in zero { return 0 }
    return -1
}

fn main() {
    let text = read_all()
    let all_lines = text.split("\n")
    let prog_lines: [str] = []
    let data_lines: [str] = []
    let seen_sep = false
    for ln in all_lines {
        if seen_sep {
            data_lines.append(ln)
        } elif ln == "---" {
            seen_sep = true
        } else {
            prog_lines.append(ln)
        }
    }
    let inputs: [int] = []
    for t in " ".join(data_lines).split() {
        let pv = parse_num(t)
        inputs.append(pv!)
    }

    # ---- assemble ----
    let nprog = len(prog_lines)
    let emsg: [str] = []
    let epend: [str] = []
    let ecref: [str] = []
    let ecop: [str] = []
    let ops: [str] = []
    let vals: [int] = []
    let jn: [str] = []
    let oc: [str] = []
    let ilines: [int] = []
    let labels: {str: int} = {}
    let consts: {str: int} = {}

    for i in range(nprog) {
        let lineno = i + 1
        let raw = prog_lines[i]
        let ci = raw.find(";")
        if ci >= 0 { raw = raw[0:ci] }
        let toks = raw.split()
        let msg = ""
        let pend = ""
        let pcref = ""
        let pcop = ""
        if len(toks) > 0 {
            let itoks = toks
            if toks[0].endswith(":") {
                let lname = toks[0][0:len(toks[0]) - 1]
                itoks = toks[1:]
                if not valid_label(lname) {
                    msg = "bad label"
                } elif lname in labels {
                    msg = "duplicate label " + lname
                } else {
                    labels[lname] = len(ops)
                }
            }
            if msg == "" and len(itoks) > 0 {
                let op = itoks[0]
                let nargs = len(itoks) - 1
                let ar = arity(op)
                if op == "const" {
                    if nargs != 2 {
                        msg = "wrong operand count"
                    } elif not valid_label(itoks[1]) {
                        msg = "bad operand " + itoks[1]
                    } else {
                        let cv = parse_num(itoks[2])
                        if cv == none {
                            msg = "bad operand " + itoks[2]
                        } elif itoks[1] in consts {
                            msg = "duplicate constant " + itoks[1]
                        } else {
                            consts[itoks[1]] = cv!
                        }
                    }
                } elif ar < 0 {
                    msg = "unknown instruction " + op
                } elif nargs != ar {
                    msg = "wrong operand count"
                } elif ar == 0 {
                    ops.append(op)
                    vals.append(0)
                    jn.append("")
                    oc.append("")
                    ilines.append(lineno)
                } else {
                    let a = itoks[1]
                    let vv = 0
                    let jname = ""
                    let cname = ""
                    if op == "push" {
                        if valid_label(a) {
                            cname = a
                        } else {
                            let pv = parse_num(a)
                            if pv == none {
                                msg = "bad operand " + a
                            } else {
                                vv = pv!
                            }
                        }
                    } elif op == "load" or op == "store" {
                        if valid_label(a) {
                            cname = a
                        } else {
                            let cv = parse_cell(a)
                            if cv == none {
                                msg = "bad operand " + a
                            } else {
                                vv = cv!
                            }
                        }
                    } else {
                        if valid_label(a) {
                            jname = a
                        } else {
                            msg = "bad operand " + a
                        }
                    }
                    if msg == "" {
                        ops.append(op)
                        vals.append(vv)
                        jn.append(jname)
                        oc.append(cname)
                        ilines.append(lineno)
                        if jname != "" { pend = jname }
                        if cname != "" {
                            pcref = cname
                            pcop = op
                        }
                    }
                }
            }
        }
        emsg.append(msg)
        epend.append(pend)
        ecref.append(pcref)
        ecop.append(pcop)
    }

    # ---- report errors ----
    let nerr = 0
    let report: [str] = []
    for i in range(nprog) {
        let m = emsg[i]
        if m == "" and epend[i] != "" and epend[i] not in labels {
            m = "undefined label " + epend[i]
        }
        if m == "" and ecref[i] != "" {
            if ecref[i] not in consts {
                m = "undefined constant " + ecref[i]
            } elif ecop[i] != "push" {
                let cvv = consts[ecref[i]]
                if cvv < 0 or cvv > 255 {
                    m = "bad operand " + ecref[i]
                }
            }
        }
        if m != "" {
            nerr += 1
            report.append(f"error line {i + 1}: {m}")
        }
    }
    if nerr > 0 {
        report.append(f"failed: {nerr}")
        print("\n".join(report))
        return
    }

    # ---- run ----
    let nops = len(ops)
    for j in range(nops) {
        if jn[j] != "" { vals[j] = labels[jn[j]] }
        if oc[j] != "" { vals[j] = consts[oc[j]] }
    }
    let stack: [int] = []
    let cstack: [int] = []
    let mem = [0] * 256
    let pc = 0
    let steps = 0
    let maxd = 0
    let outp: [str] = []
    let inp = 0
    let halted = false
    let err = ""

    while pc < nops {
        if steps >= 100000 {
            err = "step limit"
            break
        }
        steps += 1
        let op = ops[pc]
        let d = len(stack)
        let nxt = pc + 1
        err = ""

        if op == "push" {
            if d >= 1000 {
                err = "stack overflow"
            } else {
                stack.append(vals[pc])
            }
        } elif op == "pop" {
            if d < 1 {
                err = "stack underflow"
            } else {
                stack.pop()
            }
        } elif op == "dup" {
            if d < 1 {
                err = "stack underflow"
            } elif d >= 1000 {
                err = "stack overflow"
            } else {
                stack.append(stack[d - 1])
            }
        } elif op == "swap" {
            if d < 2 {
                err = "stack underflow"
            } else {
                let t = stack[d - 1]
                stack[d - 1] = stack[d - 2]
                stack[d - 2] = t
            }
        } elif op == "over" {
            if d < 2 {
                err = "stack underflow"
            } elif d >= 1000 {
                err = "stack overflow"
            } else {
                stack.append(stack[d - 2])
            }
        } elif op == "rot" {
            if d < 3 {
                err = "stack underflow"
            } else {
                let a = stack[d - 3]
                stack[d - 3] = stack[d - 2]
                stack[d - 2] = stack[d - 1]
                stack[d - 1] = a
            }
        } elif op == "add" or op == "sub" or op == "mul" or op == "div" or op == "mod" {
            if d < 2 {
                err = "stack underflow"
            } else {
                let a = stack[d - 2]
                let b = stack[d - 1]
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
                    if not fits(r) {
                        err = "integer overflow"
                    } else {
                        stack[d - 2] = int(r)
                        stack.pop()
                    }
                }
            }
        } elif op == "neg" {
            if d < 1 {
                err = "stack underflow"
            } else {
                let r = big(0) - big(stack[d - 1])
                if not fits(r) {
                    err = "integer overflow"
                } else {
                    stack[d - 1] = int(r)
                }
            }
        } elif op == "eq" or op == "lt" or op == "gt" {
            if d < 2 {
                err = "stack underflow"
            } else {
                let a = stack[d - 2]
                let b = stack[d - 1]
                let res = 0
                if (op == "eq" and a == b) or (op == "lt" and a < b) or (op == "gt" and a > b) {
                    res = 1
                }
                stack[d - 2] = res
                stack.pop()
            }
        } elif op == "not" {
            if d < 1 {
                err = "stack underflow"
            } else {
                let res = 0
                if stack[d - 1] == 0 { res = 1 }
                stack[d - 1] = res
            }
        } elif op == "depth" {
            if d >= 1000 {
                err = "stack overflow"
            } else {
                stack.append(d)
            }
        } elif op == "load" {
            if d >= 1000 {
                err = "stack overflow"
            } else {
                stack.append(mem[vals[pc]])
            }
        } elif op == "store" {
            if d < 1 {
                err = "stack underflow"
            } else {
                mem[vals[pc]] = stack.pop()
            }
        } elif op == "loadi" {
            if d < 1 {
                err = "stack underflow"
            } elif stack[d - 1] < 0 or stack[d - 1] > 255 {
                err = "bad address"
            } else {
                stack[d - 1] = mem[stack[d - 1]]
            }
        } elif op == "storei" {
            if d < 2 {
                err = "stack underflow"
            } elif stack[d - 1] < 0 or stack[d - 1] > 255 {
                err = "bad address"
            } else {
                mem[stack[d - 1]] = stack[d - 2]
                stack.pop()
                stack.pop()
            }
        } elif op == "jmp" {
            nxt = vals[pc]
        } elif op == "jz" {
            if d < 1 {
                err = "stack underflow"
            } else {
                let a = stack.pop()
                if a == 0 { nxt = vals[pc] }
            }
        } elif op == "jnz" {
            if d < 1 {
                err = "stack underflow"
            } else {
                let a = stack.pop()
                if a != 0 { nxt = vals[pc] }
            }
        } elif op == "call" {
            if len(cstack) >= 100 {
                err = "call stack overflow"
            } else {
                cstack.append(pc + 1)
                nxt = vals[pc]
            }
        } elif op == "ret" {
            if len(cstack) == 0 {
                err = "return without call"
            } else {
                nxt = cstack.pop()
            }
        } elif op == "print" {
            if d < 1 {
                err = "stack underflow"
            } else {
                outp.append(str(stack.pop()) + "\n")
            }
        } elif op == "emit" {
            if d < 1 {
                err = "stack underflow"
            } else {
                let c = stack[d - 1]
                if c == 10 or (c >= 32 and c <= 126) {
                    outp.append(chr(c))
                    stack.pop()
                } else {
                    err = "bad character"
                }
            }
        } elif op == "read" {
            if inp >= len(inputs) {
                err = "end of input"
            } elif d >= 1000 {
                err = "stack overflow"
            } else {
                stack.append(inputs[inp])
                inp += 1
            }
        } else {
            halted = true
        }

        if err != "" { break }
        if halted { break }
        pc = nxt
        if len(stack) > maxd { maxd = len(stack) }
    }

    # ---- output ----
    let outtext = "".join(outp)
    if len(outtext) > 0 and not outtext.endswith("\n") { outtext += "\n" }
    let status = "halted"
    if err != "" { status = f"error line {ilines[pc]}: {err}" }
    let sv: [str] = []
    for v in stack {
        sv.append(str(v))
    }
    let stack_line = "stack: empty"
    if len(sv) > 0 { stack_line = "stack: " + " ".join(sv) }
    let mv: [str] = []
    for k in range(256) {
        if mem[k] != 0 { mv.append(f"{k}={mem[k]}") }
    }
    let mem_line = "memory: empty"
    if len(mv) > 0 { mem_line = "memory: " + " ".join(mv) }
    let steps_line = f"steps {steps} max {maxd}"
    let final = outtext + status + "\n" + steps_line + "\n" + stack_line + "\n" + mem_line + "\n"
    print(final, end="")
}
```