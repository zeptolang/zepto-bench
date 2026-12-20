import random


def name(c, r):
    return "ABCDEFGHIJKLMNOPQRSTUVWXYZ"[c] + str(r)


class Maker:
    def __init__(self, r, cols, rows, base=0, acyclic=False, bools=0):
        self.bools = bools  # share of truth values and NOT
        self.r, self.cols, self.rows, self.base, self.acyclic = r, cols, rows, base, acyclic
        self.at = (0, 1)

    def ref(self):
        r = self.r
        c = r.randrange(self.cols)
        top = self.rows
        if self.acyclic and r.random() < 0.97:
            top = self.at[1] - 1
            if top < 1:
                return str(r.randint(0, 9))
        row = self.base + r.randint(1, max(1, top))
        s = r.choice(["", "", "", "$"]) + chr(65 + c) + r.choice(["", "", "", "$"]) + str(row)
        return s.lower() if r.random() < 0.15 else s

    def range(self):
        a, b = self.ref(), self.ref()
        if a[0].isdigit() or b[0].isdigit():
            return a
        return f"{a}{self.sp()}:{b}"

    def sp(self):
        return " " if self.r.random() < 0.08 else ""

    def expr(self, d):
        r = self.r
        if self.bools and r.random() < self.bools:
            k = r.random()
            if d <= 0 or k < 0.35:
                return r.choice(["TRUE", "FALSE", "true", "False"])
            if k < 0.7:
                return f"{r.choice(['NOT', 'NOT', 'not'])}{self.sp()}({self.sp()}{self.expr(d - 1)})"
            return f"({self.expr(d - 1)}{r.choice(['=', '<>', '<', '<=', '>', '>='])}{self.expr(d - 1)})"
        k = r.random()
        if d <= 0 or k < 0.3:
            k = r.random()
            if k < 0.6:
                return self.ref()
            if k < 0.9:
                return str(r.choice([0, 1, 2, 3, 7, 10, r.randint(0, 99)]))
            if k < 0.99:
                return r.choice(['"a"', '""', '"a b"', '"B,)"'])
            return "#REF!"
        a, b = self.expr(d - 1), self.expr(d - 1)
        s = self.sp
        if k < 0.6:
            return a + s() + r.choice("+++---*/&") + s() + b
        if k < 0.66:
            return "-" + a
        if k < 0.76:
            return f"({a}{s()}{r.choice(['=', '<>', '<', '<=', '>', '>='])}{s()}{b})"
        if k < 0.8:
            return f"({a})"
        if k < 0.87:
            return f"{r.choice(['IF', 'IF', 'if'])}({a},{s()}{b},{self.expr(d - 1)})"
        args = [self.range() if r.random() < 0.8 else self.expr(d - 1) for _ in range(r.randint(1, 2))]
        return f"{r.choice(['SUM', 'MIN', 'MAX', 'COUNT', 'Sum'])}{s()}({(s() + ',').join(args)})"

    def cell(self):
        self.at = (self.r.randrange(self.cols), self.r.randint(1, self.rows))
        return name(self.at[0], self.base + self.at[1])


def make(r, n, cols, rows, base=0, depth=2, wrong=0.03, mix=(10, 1, 5, 4, 1, 4, 1, 1), acyclic=False, bools=0):
    m = Maker(r, cols, rows, base, acyclic, bools)
    out = []
    area = f"{name(0, base + 1)}:{name(cols - 1, min(999, base + rows))}"
    for _ in range(n):
        k = r.choices(["set", "clear", "get", "formula", "show", "copy", "insert", "delete"], mix)[0]
        if k == "set":
            c = m.cell()
            x = r.random()
            if bools and r.random() < bools:
                s = r.choice(["TRUE", "FALSE", "true", "fAlSe", "TRUE ", "TRUE1", "TRUE FALSE", "-TRUE"]).strip()
            elif x < 0.25:
                s = str(r.randint(-20, 99))
            elif x < 0.32:
                s = r.choice(["a", "total sum", "12a", "-", "007", "-0", "1.5", "#REF!"])
            else:
                s = "=" + m.sp() + m.expr(depth)
                if r.random() < wrong:
                    i = r.randrange(1, len(s))
                    s = s[:i] + r.choice(["", "(", ")", ",", "1", "$", "<", '"', ":", "A", "!", " "]) + s[i + 1:]
                    s = s.rstrip()
            out.append(f"set {c} {s[:200].rstrip()}")
        elif k in ("insert", "delete"):
            out.append(f"{k} {base + r.randint(1, rows)}")
        elif k == "show":
            out.append("show " + area)
        elif k == "copy":
            out.append(f"copy {m.cell()} {m.cell()}")
        else:
            out.append(f"{k} {m.cell()}")
    out.append("show " + area)
    return "\n".join(out) + "\n"


def old_cases() -> list[str]:
    r = random.Random(7107)
    cs = [
        "get A1\nformula Z999\nshow A1:B2\ncopy A1 B1\ninsert 999\ndelete 1\nset Z999 x\ninsert 1\nget Z999\ndelete 1\nget Z998\nset A1 -0\nget A1\nset A1 0012\nformula A1\nset A1 1234567890123456\nset B1 =A1=\"1234567890123456\"\nget B1\nset A1 =000123456789012345\nformula A1\nget A1\nset A1 =000000000000012+$b$001\nset A1 =000000000000012-$b$1\nformula A1\nget A1\nset A1 =999999999999999\nget A1\n",
        # syntax
        "\n".join("set A1 " + s for s in [
            "=", "= -", "=1+", "=+1", "=--1", "=(1", "=1)", "=1=2=3", "=(1=2)=3", "=1 2", "=A0", "=A01", "=A1000", "=AA1", "=$$A1", "=A$1$", "=A1:B2", "=SUM(A1:B2)",
            "=SUM()", "=SUM(1,)", "=SUM((B1:B2))", "=SUM(B1:B2+1)", "=IF(1,2)", "=IF(1,2,3,4)", "=IF(B1:B2,1,2)", "=SUM", "=FOO(1)", '="a', '="a""b"', "=1 < = 2", "=1 <= 2", "=1 <> 2",
            "=#REF!", "=#REF", "=SUM(#REF!:B2)", "=1234567890123456", "=1.5", "=SUM (b1 : $c$2 , 1)", "=s um(1)", "=a 1", "=5%", "='a'", "=-(-B1)", "==1"]) + "\nformula A1\nset A2 =1\nset A2 =1+\nget A2\n",
        # types and the order of errors
        "set A1 5\nset A2 abc\nset A4 =1/0\nset A5 =\"x\"+1\nset A6 =A4+A5\nset A7 =A5+A4\nset A8 =A2+A4\nset A9 =A3&A1&A2\nset B1 =A3=0\nset B2 =A3=\"\"\nset B3 =A3=B9\nset B4 =A1=A2\nset B5 =A3\nset B6 =IF(A3,1,A3)\nset B7 =IF(A2,1,2)\nset B8 =IF(A4,1,2)\nset C1 =SUM(A1:A3)\nset C2 =SUM(A1:A5)\nset C3 =COUNT(A5,A1:A4)\nset C4 =MIN(A2)\nset C5 =MAX(A3,-3,-2)\nset C6 =-7/2\nset C7 =7/-2\nset C8 =-A2\nset C9 =\"Z\"<\"a\"\nset D1 =\"10\"=10\nset D2 =1&2\nset D3 =D2+1\nset D4 =IF(A1>3,A1,A4)\nset D5 =COUNT(D2,D2&1,1=1)\nset D6 =2-3-4\nset D7 =100/7/2*3\nset D8 =1+2&3+4\nset D9 =-2*-3\nshow A1:D9\n",
        # cycles: also through branches which are not chosen; cells that only point to a cycle are not on it
        "set A1 =A1\nset A2 =IF(1,5,A2)\nset B1 =B2\nset B2 =B3+1\nset B3 =SUM(B1:B2)\nset C1 =B1\nset C2 =IF(1,7,B1)\nset C3 =COUNT(C1:C2)\nset D1 =SUM(D1:E3)\nset E2 =C2\nset E1 =1/0\nset F1 =E1+D1\nset F2 =D1+E1\nshow A1:F3\nset B3 4\nshow A1:F3\nclear D1\nshow A1:F3\nset D1 =SUM(E1:E3)\nset E3 =F9\nset F9 =D1\nshow A1:F9\n",
        # adapting ranges
        "set A1 =SUM(B2:B4)\nset A2 =SUM(B4:B2)\nset A3 =SUM($B$2:C2)\nset A4 =B3+$B$3\nset A5 =SUM(B1:B999)\nset A6 =SUM(Z999:Y998)\nset A7 =A999\nset B3 8\nshow A1:B8\ninsert 3\n" + "".join(f"formula A{i}\n" for i in range(1, 9)) + "delete 2\n" + "".join(f"formula A{i}\n" for i in range(1, 8)) + "delete 3\n" + "".join(f"formula A{i}\n" for i in range(1, 7)) + "delete 2\ndelete 2\n" + "".join(f"formula A{i}\n" for i in range(1, 5)) + "copy A1 B1\nformula B1\ncopy A1 Z1\nformula Z1\nset M9 =SUM(L$8:$N10)+M9+$A$1\ncopy M9 A1\nformula A1\ncopy M9 Z999\nformula Z999\ncopy M9 N5\nformula N5\ncopy M9 M9\nformula M9\n",
    ]
    cs.append(make(r, 60, 3, 4))
    cs.append(make(r, 300, 4, 6, wrong=0.3))
    cs.append(make(r, 400, 4, 8, acyclic=True))
    cs.append(make(r, 400, 5, 9, base=990, mix=(10, 3, 5, 4, 1, 4, 1, 1)))
    cs.append(make(r, 600, 26, 12, depth=3, acyclic=True, mix=(12, 1, 4, 4, 0.2, 3, 0.5, 0.5)))
    cs.append(make(r, 900, 8, 40, depth=2, acyclic=True, mix=(12, 1, 4, 2, 0.1, 5, 0.3, 0.4)))
    # long chains of dependencies, through columns and rows
    rows = ["set A1 1"]
    for i in range(2, 901):
        rows.append(f"set A{i} =A{i - 1}+1")
    rows.append("set B900 =A900")
    for i in range(899, 0, -1):
        rows.append(f"set B{i} =B{i + 1}-IF(B{i + 1}>50,2,B{i + 1})")
    rows += ["get B1", "get B451", "set A1 100", "get B1", "get B450", "insert 450", "get B1", "formula A451", "set A450 7", "copy A449 A451", "copy B451 B450", "get A451", "formula B450", "get B1"]
    rows += ["set A1 =B1", "get A500", "set C1 =A500+1", "get C1", "delete 600", "get B1", "get A700", "get A300", "formula A600"]
    cs.append("\n".join(rows) + "\n")
    # running totals over ranges
    rows = [f"set A{i} {r.randint(-50, 99)}" for i in range(1, 121)]
    rows += ["set B1 =SUM(A$1:A1)", "set C1 =MAX(A1:B1)-MIN(A$1:$A1)"]
    rows += [f"copy {c}1 {c}{i}" for i in range(2, 121) for c in "BC"]
    for i in range(40):
        rows += [f"set A{r.randint(1, 120)} {r.randint(-50, 99)}", f"get B{r.randint(1, 125)}", f"get C{r.randint(1, 125)}"]
        if i % 8 == 0:
            rows.append(r.choice(["insert", "delete"]) + f" {r.randint(1, 120)}")
    rows += ["formula C60", "show A1:C125"]
    cs.append("\n".join(rows) + "\n")
    cs.append(make(r, 4900, 20, 80, depth=1, acyclic=True, mix=(30, 2, 0.6, 2, 0, 5, 0.06, 0.06)))
    return cs


def fuzz(r):
    k = r.random()
    return make(r, r.choice([30, 60, 120]), r.randint(2, 4), r.randint(3, 8), r.choice([0, 0, 993]), r.choice([1, 2, 3]), r.choice([0, 0.05, 0.3]), acyclic=k < 0.6, bools=r.choice([0.1, 0.25, 0.4]))


def no_comparisons(text):
    """an old case without the formulas that compare"""
    rows = [x for x in text.split("\n") if not (x.startswith("set") and any(c in x.partition("=")[2] for c in "=<>"))]
    return "\n".join(rows)


def cases() -> list[str]:
    r = random.Random(8107)
    old = old_cases()
    cs = [no_comparisons(old[0]), old[4], no_comparisons(old[7]), no_comparisons(old[10]), old[12]]
    # what is a truth value, what is a text, what is a wrong formula
    cs.append("\n".join(["set A1 tRuE", "get A1", "formula A1", "set A2 FALSE", "copy A2 B2", "formula B2", "set A3 TRUE FALSE", "set A4 TRUE1", "set A5 -TRUE", "set A6 \"TRUE\"", 'set A7 ="TRUE"', "set A8 = true", "set A9 =(false)"]
              + [f"set B{i} =A{i}=TRUE" for i in range(1, 11)] + [f"set C{i} =NOT(A{i})" for i in range(1, 11)] + ["show A1:C10"]
              + ["set D1 " + s for s in ["=TRUE()", "=TRUE FALSE", "=NOT TRUE", "=NOT()", "=NOT(1,2)", "=NOT(A1:A2)", "=NOT", "=-NOT(1)", "=NOT(NOT(not(A1)))", "=$TRUE", "=TRUE1", "=tru", "=T RUE", "=1=TRUE=1", "=SUM(TRUE:A1)", "=true+TRUE&true"]]
              + ["formula D1", "get D1", "formula A8", "formula A9", "insert 1", "delete 3", "show A1:D10", ""]))
    # every operator with every pair of kinds
    rows = ["set A1 2", "set A2 -1", "set A3 a", "set A4 TRUE", "set A5 =1=2", "set A7 =1/0", "set A8 0", 'set A9 =""']
    for c, o in zip("BCDEFGHIJKL", ["+", "-", "*", "/", "&", "=", "<>", "<", "<=", ">", ">="]):
        rows.append(f"set {c}1 =$A1{o}Z$1")
    for k in range(1, 10):
        rows += [f"copy A{k} Z1", "set M1 =-Z1", "set N1 =NOT(Z1)", 'set O1 =IF(Z1,"x","y")']
        rows += [f"copy {c}1 {c}{i}" for i in range(2, 10) for c in "BCDEFGHIJKL"]
        rows += ["show B1:O9"]
    rows += ["clear Z1", "show B1:O9", ""]
    cs.append("\n".join(rows))
    cs.append("\n".join(["set A1 TRUE", "set A2 3", "set A3 FALSE", "set A4 x", "set A5 -4", "set B1 =SUM(A1:A5)", "set B2 =COUNT(A1:A5)", "set B3 =MIN(A1,A3)", "set B4 =MAX(A1:A5,TRUE+TRUE)", "set B5 =COUNT(1=1,A2>A5,-TRUE)",
                         "set B6 =SUM(IF(A2>0,1,0),IF(A3,1,0))", "set B7 =SUM(A2>0)", "set C1 =C2", "set C3 =NOT(C3)", "set C4 =IF(TRUE,1,C4)", "set C5 =NOT(C4)=TRUE", "set C6 =NOT(1/0)&C3", "set C7 =C9", "set C8 =NOT(C9)", "set D1 =(A1=A3)=(A3=A1)", "set D2 =(1<2)<(2<1)",
                         "set D3 =(1<2)+(2<3)*10", "set D4 =7/TRUE", "set D5 =7/FALSE", "set D6 =TRUE&1=\"TRUE1\"", "set D7 =A1>A9", "set D8 =A9>=A3", "set D9 =A1=1", "show A1:D9", "insert 3", "set A3 TRUE", "show A1:D10", "formula D3", "formula C6", "delete 1", "show A1:D9", "copy C4 A1", "get A1", "formula A1", ""]))
    cs.append(make(r, 80, 3, 5, bools=0.3))
    cs.append(make(r, 300, 4, 7, acyclic=True, bools=0.3))
    cs.append(make(r, 300, 4, 6, wrong=0.3, bools=0.2))
    cs.append(make(r, 500, 5, 9, base=990, mix=(10, 3, 5, 4, 1, 4, 1, 1), acyclic=True, bools=0.25))
    cs.append(make(r, 800, 8, 30, depth=3, acyclic=True, mix=(12, 1, 4, 2, 0.1, 5, 0.3, 0.4), bools=0.2))
    # a long chain through truth values
    rows = ["set A1 FALSE"] + [f"set A{i} =NOT(A{i - 1})" for i in range(2, 900)] + ["get A899", "get A898", "set A1 1", "get A899", "set A500 =A499=TRUE", "get A500", "set A1 zero", "get A899", "insert 600", "get A899", "formula A601", "get A601", ""]
    cs.append("\n".join(rows))
    return cs
