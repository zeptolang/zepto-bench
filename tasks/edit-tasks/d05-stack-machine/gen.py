import random


def prog(text, data=""):
    return text.strip("\n") + "\n---\n" + data


def old_cases() -> list[str]:
    r = random.Random(205)
    cs = [
        "---\n",
        # labels at the end, label alone, own line, jump over
        prog("a:\n\nb: ; nothing\n jmp end\n halt\nend:", "1 2 3"),
        # many static errors, also defined labels on bad lines
        prog(
            """
x: push 9223372036854775808
y: push -9223372036854775808
z: push --5
:
 jmp x:
 jmp 1x
 call
 ret 5
a: b: add
 push 1;2
 store -1
 load 007
 load 0000000000000000000000255
 push +5
x: nonsense 1 2
 jz undefined_1
 jnz _ok ; fine
_ok: PRINT
	push	00012
 jmp x y
k-k: halt
 push 0x10
; ok: never defined
 jmp ok
"""
        ),
    ]
    # each runtime error in its own small program, several per family with priorities
    cs.append(prog(" push 5\n push 0\n mod"))
    cs.append(prog(" push -9223372036854775808\n dup\n push -1\n mod\n print\n push -1\n div"))
    cs.append(prog(" push 72\n emit\n push 105\n emit\n push 10\n emit\n push 33\n emit\n push 32\n emit\n push 127\n emit"))
    cs.append(prog("f: depth\n read\n storei\n push 1\n load 3\n add\n store 3\n call f", " ".join(str(x) for x in range(200, 320))))
    # stack overflow: dup at 1000 values; the maximum is 1000
    cs.append(prog("l: push 7\n depth\n push 999\n lt\n jnz l\n read\n pop\n dup\n dup", "-5"))
    # step limit, exactly at the limit and over
    cs.append(prog("l: push 1\n pop\n jmp l"))
    cs.append(prog(" push 49998\nl: push -1\n add\n dup\n jnz l2\n halt\nl2: jmp l\n"))
    # recursion: factorial with overflow at 21!, then memory table
    cs.append(
        prog(
            """
        ; print factorials until it overflows
main:   push 1
next:   dup
        call fact
        print
        push 1
        add
        jmp next
fact:   dup             ; n -> n!
        push 2
        lt
        jnz one
        dup
        push 1
        sub
        call fact
        mul
        ret
one:    pop
        push 1
        ret
"""
        )
    )
    # sieve of primes below 256 in memory, then a text line
    cs.append(
        prog(
            """
 push 2
outer: dup
 push 256
 lt
 jz show
 dup
 loadi
 jnz skip
 dup
 dup
 mul
inner: dup
 push 255
 gt
 jnz donei
 dup
 push 1
 swap
 storei
 over
 add
 jmp inner
donei: pop
 dup
 print
skip: push 1
 add
 jmp outer
show: pop
 push 79
 emit
 push 75
 emit
 ret
"""
        )
    )
    # bubble sort of the input data: count first
    cs.append(
        prog(
            """
 read
 store 255      ; n
 push 0
rd: dup
 load 255
 eq
 jnz sort
 dup
 read
 swap
 storei
 push 1
 add
 jmp rd
sort: pop
 load 255
 store 254
pass: load 254
 push 1
 sub
 dup
 store 254
 jz out
 push 0
cmp: dup
 load 254
 eq
 jnz endp
 dup
 loadi
 store 253
 dup
 push 1
 add
 loadi
 store 252
 load 253
 load 252
 gt
 jz keep
 dup
 load 252
 swap
 storei
 dup
 push 1
 add
 load 253
 swap
 storei
keep: push 1
 add
 jmp cmp
endp: pop
 jmp pass
out: halt
""",
            "20\n" + " ".join(str(r.randint(-(2**63), 2**63 - 1)) for _ in range(20)) + "\n",
        )
    )
    # random programs: straight-line blocks that keep track of the stack depth
    ops = ["dup", "swap", "over", "rot", "add", "sub", "mul", "div", "mod", "neg", "eq", "lt", "gt", "not", "depth", "print", "store", "load", "pop", "storei", "loadi"]
    for n in (60, 3000):
        ls = []
        d = 0
        for i in range(n):
            op = r.choice(ops)
            need = {"dup": 1, "over": 2, "rot": 3, "neg": 1, "not": 1, "print": 1, "pop": 1, "store": 1, "storei": 1, "depth": 0, "load": 0, "loadi": 0, "mul": 1, "div": 1, "mod": 1}.get(op, 2)
            if d < need or d < 2 or (d < 8 and r.random() < 0.3):
                ls.append(f" push {r.choice([r.randint(-9, 9), r.randint(-999, 999), r.randint(-(10**12), 10**12)])}")
                d += 1
            elif op == "mul":
                ls += [" push 100003", " mod", f" push {r.randint(-99999, 99999)}", " mul"]
            elif op in ("div", "mod"):
                ls += [f" push {r.choice([-7, -2, 2, 3, 10, -1000])}", f" {op}"]
            elif op in ("load", "store"):
                ls.append(f"L{i}: {op} {r.randint(0, 255)}")
                d += 1 if op == "load" else -1
            elif op in ("loadi", "storei"):
                ls += [f" push {r.randint(0, 255)}", f" {op}"]
                d += 1 if op == "loadi" else -1
            else:
                ls.append(f" {op}")
                d += {"dup": 1, "over": 1, "depth": 1, "print": -1, "pop": -1, "add": -1, "sub": -1, "eq": -1, "lt": -1, "gt": -1}.get(op, 0)
        cs.append(prog("\n".join(ls)))
    # a program with hundreds of bad lines
    ls = []
    for i in range(1500):
        ls.append(r.choice([f"l{r.randint(0, 400)}: push {i}", f" jmp l{r.randint(0, 600)}", f" load {r.randint(0, 400)}", f" {r.choice(ops)}", f"{i}: halt", f" call l{i} ; l{i}", f" {r.choice(ops)}x"]))
    cs.append(prog("\n".join(ls), "4"))
    return cs


NAMES = ["a", "b", "c1", "_x", "Big", "push", "const", "loop"]


def rand_const(r, bad):
    name = r.choice(NAMES) if r.random() > bad else r.choice(["1a", "-", "5", "a-b", "x:"])
    value = str(r.choice([0, 1, 7, 100, 255, 255, 256, -1, 2**63 - 1, -(2**63), r.randint(0, 255)]))
    if r.random() < bad:
        value = r.choice(["x", "a", "+1", "0x1", "9223372036854775808", "-", "--1", "1.0"])
    parts = ["const", name, value]
    if r.random() < bad / 2:
        parts = parts[: r.randint(1, 2)] if r.random() < 0.6 else parts + ["; 1"[r.choice([0, 2]):]]
    return " ".join(parts)


def rand_program(r, n, bad):
    """short programs that mix everything; most of them stop early if bad is 0"""
    plain = ["dup", "swap", "over", "add", "sub", "mul", "div", "eq", "lt", "not", "depth", "print", "pop", "loadi", "storei", "read", "neg"]
    ls = []
    used = set()
    for i in range(n):
        k = r.random()
        operand = r.choice(NAMES) if r.random() < 0.7 else str(r.randint(0, 255))
        s = " "
        if r.random() < 0.25:
            lab = r.choice(NAMES + [f"l{i}"])
            if lab not in used or r.random() < bad:
                s = lab + ": "
                used.add(lab)
        if k < 0.25:
            s += rand_const(r, bad)
        elif k < 0.5:
            s += "push " + operand
        elif k < 0.6:
            s += r.choice(["load ", "store "]) + (operand if r.random() > bad else r.choice(["-a", "256", "1a", "nope", "Nope2"]))
        elif k < 0.65:
            s += r.choice(["jmp ", "jz ", "jnz ", "call "]) + r.choice(sorted(used) or NAMES)
        elif k < 0.67:
            s += r.choice(["ret", "halt"])
        elif k > 1 - bad / 4:
            s += r.choice(["Const a 1", "const: const", "push", "push a b", "jmp 1", "add a", "consts"])
        elif k < 0.95:
            s += r.choice(plain)
        ls.append(s + r.choice(["", "", "", " ; const a 5"]))
    if not bad:
        # the first definition of every name, the others become pushes
        seen = set()
        for i, s in enumerate(ls):
            w = s.split(";")[0].split()
            if "const" in w and "push" not in w[:-2] and w[-3:-2] == ["const"]:
                if w[-2] in seen:
                    ls[i] = " push " + w[-2]
                seen.add(w[-2])
        ls += [f" const {x} {r.randint(0, 255)}" for x in NAMES if x not in seen]
    return prog("\n".join(ls), " ".join(str(r.randint(-9, 99)) for _ in range(5)) + "\n")


def fuzz(r):
    return rand_program(r, r.choice([4, 10, 30, 60]), r.choice([0, 0, 0.1, 0.3]))


def cases() -> list[str]:
    r = random.Random(8205)
    old = old_cases()
    cs = [old[0], old[1], old[6], old[11], old[12]]
    cs += [
        # positions, steps and labels on constant lines; a label and a constant with one name; constants named like instructions
        prog("""
end: const end 3
const push -0012 ; negative
 jmp go
const halt 255
l1:	const	l2	0
l2: const l1 1
 push 1
go: push push
 push halt
 store halt
 load halt
 load l2
 push end
 storei
 load end
 jnz l1
 const const 9223372036854775807
last: const low -9223372036854775808
"""),
        prog(" const n 5\n push n\n const n2 6\n const n3 7\n div\n push n3\nf: const x 1\n call f\n ret"),
        # all errors of constant lines and their order
        prog("""
const a 5
const a 6
const a
const
const a 5 6
const 5 a
const a a
const 1x 2y
const b 9223372036854775808
const b -9223372036854775809
const b +5
const b 5
const b x
const b 7
1: const c 1
 push c
x: const x 1
x: const d 1
 push d
const a: 1
const e 1:
 push e
Const f 1
const: const g 1 ; fine
 push g
 const g 1;2
"""),
        # operands: undefined, out of range, not a name; other instructions do not know constants
        prog("""
 load zero
 store top
 load over
 store minus
 push over
 push minus
 push nothing
 load nothing
 store nothing
 load Zero
 load 0zero
 push -zero
 push zero top
 jmp zero
 call top
 add zero
 push here
here: load here
 const zero 0
 const top 255
 const over 256
 const minus -1
 load bad
 const bad 1 2
"""),
        # a small program: sums multiples below a limit into a table
        prog("""
const LIMIT 3000
const STEP1 7
const STEP2 11
const SUM 200
const I 201
loop: load I
 push LIMIT
 lt
 jz done
 load I
 push STEP1
 mod
 jz hit
 load I
 push STEP2
 mod
 jnz next
hit: const unused 1
 load I
 load SUM
 add
 store SUM
 push 1
 load I
 push STEP1
 mod
 storei
next: load I
 push 1
 add
 store I
 jmp loop
done: const NL 10
 load SUM
 print
 push STEP2
 push STEP1
 sub
 print
 push NL
 emit
 push NL
 push LIMIT
 emit
"""),
        # the step limit is reached on a line after constants
        prog("const one 1\nl: const two 2\n push one\n const three 3\n pop\n jmp l"),
    ]
    cs.append(rand_program(r, 60, 0.3))
    cs.append(rand_program(r, 1500, 0.2))
    ls = [f"const k{i} {r.randint(-9, 9) or 1}" for i in range(300)] + [f" push k{r.randrange(300)}\n push k{r.randrange(300)}\n {r.choice(['add', 'sub', 'mul', 'div', 'mod', 'lt'])}" for _ in range(900)]
    r.shuffle(ls)
    cs.append(prog("\n".join(ls)))
    return cs
