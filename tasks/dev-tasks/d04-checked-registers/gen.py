import random

MIN, MAX = -(2**63), 2**63 - 1


def cases() -> list[str]:
    r = random.Random(204)
    edge = [MIN, MIN + 1, -(2**62), -(2**32), -(2**31), -10, -3, -2, -1, 0, 1, 2, 3, 10, 2**31, 2**32 - 1, 2**32, 3037000499, 3037000500, 2**62, MAX - 1, MAX]
    cs = ["print a\n", "hex z\nneg z\nprint z"]
    # every pair of edge values through every operation, per mode
    for mode in ("trap", "wrap", "sat"):
        ls = [f"mode {mode}"]
        for op in ("add", "sub", "mul", "div", "rem"):
            for p in edge:
                for q in edge:
                    if op == "mul" or r.random() < 0.5:
                        ls += [f"set a {p}", f"{op} a {q}", "print a"]
        cs.append("\n".join(ls) + "\n")
    ls = []
    for p in edge:
        for k in (0, 1, 31, 32, 62, 63):
            ls += [f"set q {p}", f"shl q {k}", "hex q", f"set q {p}", f"shr q {k}", "print q"]
        ls += [f"set q {p}", "neg q", "print q", "mode wrap", f"set q {p}", "neg q", "hex q", "mode sat", "neg q", "print q", "mode trap"]
    cs.append("\n".join(ls) + "\n")
    cs.append("\n".join(f"set b {p}\n{op} b b\nprint b\nhex b" for p in edge for op in ("add", "sub", "mul", "div", "rem", "and", "xor")) + "\n")
    # linear congruential generator, wrapping
    cs.append("mode wrap\nset s 42\nset m 6364136223846793005\n" + "mul s m\nadd s 1442695040888963407\nset t s\nshr t 33\nxor t s\nprint t\n" * 800)

    def rnd(n, regs):
        ls = []
        for _ in range(n):
            op = r.choice(["set", "set", "add", "add", "sub", "mul", "mul", "div", "rem", "neg", "shl", "shr", "and", "xor", "print", "print", "hex", "mode"])
            a = r.choice(regs)
            if op == "mode":
                if r.random() < 0.3:
                    ls.append("mode " + r.choice(["trap", "wrap", "sat"]))
                continue
            if op in ("print", "hex", "neg"):
                ls.append(f"{op} {a}")
            elif op in ("shl", "shr"):
                ls.append(f"{op} {a} {r.choice([0, 1, 3, 8, 31, 32, 33, 63, r.randint(0, 63)])}")
            else:
                x = r.choice([r.choice(regs), str(r.choice(edge)), str(r.randint(MIN, MAX)), str(r.randint(-100, 100))])
                ls.append(f"{op} {a} {x}")
        return "\n".join(ls) + "\n"

    cs += [rnd(30, "ab"), rnd(300, "abc"), rnd(3000, "abcxyz"), rnd(60000, "abcdefghijklmnopqrstuvwxyz")]
    return cs
