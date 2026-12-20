import random


def prog(text, data=""):
    return text.strip("\n") + "\n---\n" + data


def cases() -> list[str]:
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
