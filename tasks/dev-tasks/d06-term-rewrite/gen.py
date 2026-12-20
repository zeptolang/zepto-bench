import random

PEANO = """rule (add z ?y) => ?y
rule (add (s ?x) ?y) => (s (add ?x ?y))
rule (mul z ?y) => z
rule (mul (s ?x) ?y) => (add ?y (mul ?x ?y))
"""
LISTS = """rule (if true ?a ?b) => ?a
rule (if false ?a ?b) => ?b
rule (append (list ?*a) (list ?*b)) => (list ?*a ?*b)
rule (rev (list)) => (list)
rule (rev (list ?x ?*r)) => (append (rev (list ?*r)) (list ?x))
rule (insert ?x (list)) => (list ?x)
rule (insert ?x (list ?y ?*r)) => (if (< ?x ?y) (list ?x ?y ?*r) (cons ?y (insert ?x (list ?*r))))
rule (cons ?x (list ?*r)) => (list ?x ?*r)
rule (sort (list)) => (list)
rule (sort (list ?x ?*r)) => (insert ?x (sort (list ?*r)))
"""


def peano(n):
    return "z" if n == 0 else f"(s {peano(n - 1)})"


def cases() -> list[str]:
    r = random.Random(206)
    cs = [
        "\n   \nrules\ndrop 1\neval x\neval ()\ntrace  ( a( b )c )\n",
        # every error, with priorities
        "\n".join(
            [
                "rule", "rule a", "rule a b", "rule a =>", "rule a => )", "rule ) => a", "rule (a => b", "rule (a) ) => b",
                "rule => => =>", "eval =>", "rule a => b c", "rule ?x => ?y", "rule ?*x => a", "rule a => ?*x", "rule (f ?*x a) => ?*y",
                "rule (f ?*x) => ?*x", "rule (f ?*x) => (?*x ?*x ?x)", "rule (f ?x) => (?*x)", "rule (f ?X) => (", "rule (f ?*) => ?",
                "match", "match a", "match a b c", "match ?*a b", "match (?*a ?b) ?c", "match ?a (b ?c ?d)", "match (a ?) ?b-c",
                "eval", "eval ?x", "eval (a ?*b)", "eval a b", "eval a)", "eval ((a)", "trace )", "eval (?a", "rules",
                "eval (=> =>)", "drop 2", "drop 1", "drop 1", "rule a => a", "rules", "eval a", "eval b",
            ]
        )
        + "\n",
        # matching
        "\n".join(
            [
                "match a a", "match a b", "match () ()", "match (?*a) ()", "match (?*a) a", "match ?a (x (y))", "match (?a ?a) (b b)",
                "match (?a ?a) (b c)", "match (?a ?a) ((b c) (b  c))", "match ((?*r) (?*r)) ((1 2) (1 2))", "match ((?*r) (?*r)) ((1 2) (1 2 3))",
                "match (?x ?*x) (1 2 3)", "match (?a ?b ?*c) (1)", "match (?a ?b ?*c) (1 2)", "match (?b ?a ?*b ) (1 2 () (()))",
                "match (?a10 ?a9 ?a ?*z ) (p q r s)", "match (f (g ?x) ?x) (f (g (h)) (h))", "match (f (g ?x) ?x) (f (g (h)) h)", "match 1 01", "match (a) a", "match a (a)",
            ]
        )
        + "\n",
        # integers near the limits
        "\n".join(
            [
                "eval (+ 9223372036854775807 0)", "eval (+ 9223372036854775807 1)", "eval (- -9223372036854775808 1)", "eval (- 0 -9223372036854775808)",
                "eval (- -1 -9223372036854775808)", "eval (* -1 -9223372036854775808)", "eval (* 3037000500 3037000500)", "eval (* 3037000499 3037000499)",
                "eval (* -4294967296 2147483648)", "eval (* 4294967296 4294967296)", "eval (+ -0 1)", "eval (+ 01 1)", "eval (+ 9223372036854775808 -1)",
                "eval (+ -9223372036854775809 1)", "eval (< -5 -4)", "eval (< 5 5)", "eval (< a 5)", "eval (+ 1 2 3)", "eval (+ 1)", "eval (/ 4 2)",
                "trace (+ (* 2 3) (- (+ 1 1) 5))", "eval (- 5 5)", "eval (* 0 -5)", "eval ((+ 1 2) + (< 1 2))", "eval (-- 1 2)",
            ]
        )
        + "\n",
        # order of rules, atoms as rules, built-ins first, dropping
        "rule (+ 1 2) => wrong\nrule (+ ?a b) => (plus ?a)\nrule plus => minus\nrule + => plus\ntrace (+ (+ 1 2) b)\ntrace (+ x y)\n"
        "rule (f ?*x) => general\nrule (f a) => special\neval (f a)\ndrop 5\neval (f a)\neval (f b)\nrule (f ?*x) => (g ?*x end ?*x)\ntrace (f)\ntrace (f b (f c))\ntrace (f a)\nrules\n",
        # limits
        "rule (loop) => (loop)\nrule (grow ?x) => (grow (?x ?x))\nrule (up ?n) => (up (+ ?n 1))\nrule (down 0) => done\nrule (down ?n) => (down (- ?n 1))\nrule (w ?*x) => (w a ?*x)\n"
        "eval (loop)\neval (grow a)\ntrace (grow a)\neval (up 0)\neval (down 149)\neval (down 150)\neval (x (w))\neval (x (w) (w " + "b " * 800 + "))\neval (id " + "(c) " * 600 + ")\neval ((down 0) " + "(c) " * 600 + ")\n",
        PEANO + f"trace (add {peano(3)} {peano(2)})\neval (mul {peano(4)} {peano(5)})\neval (mul {peano(11)} {peano(12)})\neval (mul {peano(20)} {peano(20)})\n",
        LISTS + "trace (rev (list a b c))\ntrace (sort (list 3 1 2))\neval (sort (list 5 -3 9 0 22 -17 4 4 1))\neval (rev (list " + " ".join(str(i) for i in range(80)) + "))\n",
        # symbolic derivative with simplification; nonlinear patterns
        "rule (d ?x ?x) => 1\nrule (d (+ ?a ?b) ?x) => (+ (d ?a ?x) (d ?b ?x))\nrule (d (* ?a ?b) ?x) => (+ (* (d ?a ?x) ?b) (* ?a (d ?b ?x)))\nrule (d ?c ?x) => 0\n"
        "rule (+ 0 ?a) => ?a\nrule (+ ?a 0) => ?a\nrule (* 0 ?a) => 0\nrule (* ?a 0) => 0\nrule (* 1 ?a) => ?a\nrule (* ?a 1) => ?a\nrule (+ ?a ?a) => (* 2 ?a)\n"
        "trace (d (+ (* x x) (* 3 x)) x)\neval (d (* (* x y) (+ x (* 5 y))) y)\neval (d (* x (* x (* x (* x x)))) x)\n",
    ]

    def term(depth, vs):
        x = r.random()
        if depth == 0 or x < 0.45:
            return r.choice(["a", "b", "f", "g", "1", "2", "-3"] + vs)
        n = r.choice([0, 1, 2, 2, 3, 3, 4])
        return "(" + " ".join(term(depth - 1, vs) for _ in range(n)) + ")"

    def rnd(n):
        ls = []
        for _ in range(n):
            x = r.random()
            if x < 0.12:
                head = r.choice("fg")
                ls.append(f"rule ({head} {term(1, ['?x', '?y'])} {r.choice(['?x', '?*r', '?y ?*r', 'a'])}) => {term(2, ['?x', '?x', '?y'])}")
            elif x < 0.17:
                ls.append(f"drop {r.randint(1, max(1, n // 20))}")
            elif x < 0.19:
                ls.append("rules")
            elif x < 0.45:
                ls.append(f"match {term(2, ['?x', '?y', '?z'])} {term(3, [])}")
            elif x < 0.6:
                ls.append(f"match ({r.choice('fg')} ?x ?*r) (f {' '.join(term(2, []) for _ in range(r.randint(0, 3)))})")
            elif x < 0.63:
                ls.append("eval " + term(3, []).replace(")", r.choice(["", ")", "))"]), 1))
            else:
                ls.append(("trace " if r.random() < 0.3 else "eval ") + f"({r.choice('fg')} {term(2, [])} {term(3, [])})")
        return "\n".join(ls) + "\n"

    cs += [rnd(60), rnd(400), rnd(1500)]
    return cs
