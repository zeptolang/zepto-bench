import random

TEXTS = ["red", "blue", "Green", "a b", "it's", "50%", "a_b", "axb", "Red", "redred", "10", "9"]


def table(r, name, rows, cols, null=0.15, span=12, texts=TEXTS):
    out = [f"table {name} {rows}", " ".join(f"{c}:{t}" for c, t in cols)]
    for i in range(rows):
        vals = []
        for c, t in cols:
            if c == "id":
                vals.append(str(i + 1))
            elif r.random() < null:
                vals.append("")
            elif t == "int":
                vals.append(str(r.randint(-span // 4, span)))
            else:
                vals.append(r.choice(texts))
        out.append("|".join(vals))
    return out


class Gen:
    """random queries that keep to the types"""

    def __init__(self, r, schema, wrong=0.02, texts=TEXTS):
        self.r, self.schema, self.wrong, self.texts = r, schema, wrong, texts

    def kw(self, s):
        k = self.r.random()
        return s.lower() if k < 0.3 else s.title() if k < 0.35 else s

    def col(self, typ):
        r = self.r
        if r.random() < self.wrong:
            return r.choice(["nope", "t9.id", "zz.x", self.known[0][0] + ".nope"] + (["id", "val", "a"] if typ == "int" else []))
        if self.only is not None:
            opts = [x for x in self.only if x[2] == typ]
        else:
            opts = [(n, c, t) for n, tab in self.known for c, t in self.schema[tab] if t == typ]
        if not opts:
            return None
        n, c, _ = r.choice(opts)
        single = sum(c == c2 for _, tab in self.known for c2, _ in self.schema[tab]) == 1
        if r.random() < (0.7 if single else 0.02):
            return c
        return f"{n}.{c}" if r.random() < 0.95 else f"{n} . {c}"

    def num(self, d, agg=False):
        r = self.r
        k = r.random()
        if agg and k < 0.6:
            f = r.choice(["COUNT", "SUM", "MIN", "MAX"])
            if r.random() < 0.25:
                return self.kw("COUNT") + r.choice(["(*)", " ( * )"])
            return f"{self.kw(f)}({self.inner(lambda: self.num(d - 1))})"
        if d > 0 and k < 0.75 and k > 0.5:
            a, b = self.num(d - 1, agg), self.num(d - 1, agg)
            o = r.choice(["+", "-", "*", " + ", " - ", " * "])
            return f"({a}{o}{b})" if r.random() < 0.4 else f"{a}{o}{b}"
        if k < 0.8:
            c = self.col("int")
            if c:
                return c
        if k > 0.97:
            return self.kw("NULL")
        return r.choice(["", "", "", "-"]) + str(r.randint(0, 12))

    def inner(self, f):
        keep, self.only = self.only, None
        s = f()
        self.only = keep
        return s

    def text(self, agg=False):
        r = self.r
        if agg and r.random() < 0.5:
            return f"{r.choice(['MIN', 'max'])}({self.inner(self.text)})"
        c = self.col("text") if r.random() < 0.8 else None
        return c or "'" + r.choice(self.texts).replace("'", "''") + "'"

    def cond(self, d, agg=False):
        r = self.r
        k = r.random()
        if d > 0 and k < 0.45:
            a, b = self.cond(d - 1, agg), self.cond(d - 1, agg)
            s = f"{a} {self.kw(r.choice(['AND', 'OR']))} {b}"
            return f"({s})" if r.random() < 0.4 else s
        if d > 0 and k < 0.55:
            return f"{self.kw('NOT')} {self.cond(d - 1, agg)}"
        no = self.kw("NOT") + " " if r.random() < 0.3 else ""
        cmp = r.choice(["=", "<>", "<", "<=", ">", ">=", " = ", " <> "])
        if r.random() < 0.6:
            a = self.num(1, agg)
            k = r.random()
            if k < 0.6:
                return f"{a}{cmp}{self.num(1, agg)}"
            if k < 0.75:
                return f"{a} {no}{self.kw('IN')} ({', '.join(self.num(0, agg) for _ in range(r.randint(1, 4)))})"
            if k < 0.9:
                return f"{a} {no}{self.kw('BETWEEN')} {self.num(0, agg)} {self.kw('AND')} {self.num(0, agg)}"
            return f"{a} {self.kw('IS')} {no}{self.kw('NULL')}"
        a = self.text(agg)
        k = r.random()
        if k < 0.4:
            return f"{a}{cmp}{self.text(agg)}"
        if k < 0.55:
            return f"{a} {no}{self.kw('IN')}({','.join(self.text(agg) for _ in range(r.randint(1, 3)))})"
        if k < 0.9:
            p = r.choice(["%e%", "_ed", "%", "a_b", "%b", "r%d", "", "%''%", "_%_", "%\\%", "50%", "r%e%d"])
            return f"{a} {no}{self.kw('LIKE')} '{p}'"
        return f"{a} {self.kw('IS')} {no}{self.kw('NULL')}"

    def query(self, sources=3, limit=False):
        r = self.r
        kw = self.kw
        names = [r.choice(sorted(self.schema))]
        while len(names) < sources and r.random() < 0.45:
            names.append(r.choice(sorted(self.schema)))
        self.known = []
        frm = ""
        self.only = None
        for i, t in enumerate(names):
            alias = None
            if r.random() < 0.4 or t in [n for n, _ in self.known]:
                alias = f"{'xyz'[i]}{r.choice(['', '1'])}"
            src = (t if r.random() > self.wrong else "ghost") + ((" AS " if r.random() < 0.5 else " ") + alias if alias else "")
            self.known.append((alias or t, t))
            if i == 0:
                frm = src
            else:
                a, b = self.known[-1], self.known[r.randrange(i)]
                k = r.random()
                if k < 0.7:
                    ints = lambda t: [c for c, ty in self.schema[t] if ty == "int"]
                    on = f"{a[0]}.{r.choice(ints(a[1]))}={b[0]}.{r.choice(ints(b[1]))}"
                    if r.random() < 0.2:
                        on += f" {kw('AND')} {self.cond(0)}"
                else:
                    on = self.cond(1)
                frm += (" " + kw("LEFT") if r.random() < 0.4 else "") + f" {kw('JOIN')} {src} {kw('ON')} {on}"
        where = f" {kw('WHERE')} {self.cond(2)}" if r.random() < 0.6 else ""
        grouped = r.random() < 0.45
        group = ""
        if grouped:
            self.only = []
            cols = []
            if r.random() < 0.85:
                for _ in range(r.randint(1, 2)):
                    n, t = r.choice(self.known)
                    c, ty = r.choice(self.schema[t])
                    self.only.append((n, c, ty))
                    cols.append(f"{n}.{c}")
                group = f" {kw('GROUP')} {kw('BY')} {', '.join(cols)}"
            if r.random() < 0.4:
                group += f" {kw('HAVING')} {self.cond(1, True)}"
        distinct = r.random() < 0.2
        items, aliases = [], []
        if not grouped and r.random() < 0.2:
            items = ["*"]
            distinct = False
        else:
            for i in range(r.randint(1, 4)):
                s = self.num(1, grouped) if r.random() < 0.6 else self.text(grouped)
                if r.random() < 0.5:
                    aliases.append(r.choice([f"c{i}", f"n{i}", "val" if "val" not in aliases else f"v{i}"]))
                    s += f" {kw('AS')} {aliases[-1]}"
                items.append(s)
            if grouped and not group and not any("(" in s for s in items):
                items.append("COUNT(*)")
        tail = ""
        if r.random() < 0.6 or limit:
            keys = []
            for _ in range(r.randint(1, 3)):
                if aliases and (distinct or r.random() < 0.5):
                    k = r.choice(aliases)
                elif distinct:
                    continue
                else:
                    k = self.num(1, grouped) if r.random() < 0.6 else self.text(grouped)
                keys.append(k + r.choice(["", "", " ASC", " DESC", " desc"]))
            if keys:
                tail += f" {kw('ORDER')} {kw('BY')} {', '.join(keys)}"
        if limit or r.random() < 0.25:
            tail += f" {kw('LIMIT')} {r.randint(0, 8)}"
            if r.random() < 0.5:
                tail += f" {kw('OFFSET')} {r.randint(0, 5)}"
        self.only = None
        return f"{kw('SELECT')} {kw('DISTINCT') + ' ' if distinct else ''}{', '.join(items)} {kw('FROM')} {frm}{where}{group}{tail}"


SCHEMA = {
    "t1": [("id", "int"), ("a", "int"), ("b", "text"), ("val", "int")],
    "t2": [("id", "int"), ("a", "int"), ("c", "text")],
    "items": [("sku", "text"), ("val", "int"), ("k", "int"), ("b", "text")],
}


def make(r, sizes, n, sources=3, wrong=0.02, limit=False, **kw):
    out = []
    for name, size in zip(SCHEMA, sizes):
        out += table(r, name, size, SCHEMA[name], **kw)
    g = Gen(r, SCHEMA, wrong)
    out += [g.query(sources, limit) for _ in range(n)]
    return "\n".join(out) + "\n"


def cases() -> list[str]:
    r = random.Random(7109)
    cs = [
        "table e 0\nx:int y:text\nselect * from e\nselect count(*), count(x), sum(x), min(y) from e\nselect x, count(*) from e group by x\nselect sum(x) as s from e having count(*)=0\nselect x from e having 1=1\nselect 1 from e\nselect max(x)+1 from e having count(*)>0\nselect * from e a left join e b on a.x=b.x\n",
        # three-valued logic, seen through NOT, and text patterns
        "table t 4\nn:int s:text\n1|a\n2|\n|b\n|\n" + "\n".join("SELECT n, s FROM t WHERE " + c for c in [
            "n = n", "NOT n = 1", "n <> 1 OR s = 'a'", "NOT (n = 1 AND s = 'b')", "n IN (1, NULL)", "n NOT IN (1, NULL)", "n NOT IN (3)", "NOT n BETWEEN 2 AND NULL",
            "n NOT BETWEEN 0 AND NULL", "n BETWEEN NULL AND 0 OR s IS NULL", "n IS NOT NULL AND NOT s IS NULL", "n + NULL IS NULL", "s LIKE '%'", "NOT s LIKE 'b'", "s NOT LIKE NULL", "NOT NOT n=1",
            "NULL IS NULL", "n*0=0", "n=1 OR n=2 AND s='a'", "(n=1 OR n=2) AND s='a'", "-n<-1", "- - n = 2", "3-1-1=n", "1+1*1=n"]) + "\n",
        "table p 9\nw:text\nabc\naXc\nac\na%c\nABC\na_c\na.c\nit's\n 'a'\n" + "\n".join(f"select w from p where w like '{p}'" for p in [
            "a_c", "a%c", "%", "_", "", "%b%", "a.c", "%''%", "a%%c", "%_c", "___", "%c%c", "''"]) + "\nselect w,w as v from p order by w desc limit 3 offset 2\nselect min(w),max(w) from p\nselect w from p where w>'a' and w<'ab'\n",
        # names, errors and their order
        "table a 2\nid:int n:text\n1|x\n2|y\ntable b 2\nid:int a:int\n1|2\n2|\n" + "\n".join([
            "select id from a join b on a.id=b.a", "select z from a join q on 1=1", "select z from q join w on 1=1", "select a.z, id from a join b on a.id=b.id", "select a.id from a x", "select x.id from a x",
            "select n from a join b on c.id=1 join b c on 1=1", "select n from a join b on c.id=1 join b c on id=1 where id=1", "select a from a join b on a.id=a", "select n from a join b y on id=1",
            "select id as n from a order by n", "select id as n, n as k from a order by n desc", "select -id as n from a order by a.n desc", "select -id as a from b order by a+0", "select -id as a from b order by a", "select -id as n from a order by -id, n",
            "select n from a group by id", "select a.n, count(*) from a group by n order by a.id", "select count(n) from a order by id", "select n from a having id=1", "select zz from a group by yy order by xx", "select n from a where yy=1 order by xx",
            "select count(*) from a group by n having max(id)>1 and a . id>0", "select id, a from b where B=1 order by 1".replace("B", "b"), "select (id), ((a.n)), id+0, id as id, 'id' from a", "select a . n from a", "SELECT a.id,b.id FROM a JOIN b ON a.id=b.id",
            "select a.* from a".replace("a.*", "a.id"), "select id from a where n='x'order by id", "select id,sum(id)from a group by id having(sum(id)=2)"]) + "\n",
        "table s 8\ng:text v:int w:int\nb|1|5\na||5\n|3|\nb||1\n|4|2\na||7\nB|-1|\nb|1|5\n" + "\n".join([
            "select g, count(*), count(v), sum(v), min(v), max(w) from s group by g", "select g, v, count(*) as c from s group by v, g order by c desc, v, g desc", "select distinct g as g, v as v from s order by v desc, g", "select distinct v as v from s limit 2 offset 1",
            "select sum(v*w), sum(v)*sum(w), sum(v+1) from s", "select g from s group by g having sum(v) is null", "select g from s group by g having not sum(v) > 1", "select * from s order by g, v desc, w", "select * from s order by w limit 0", "select * from s order by w limit 5 offset 7",
            "select count(1), count(null), count(g) from s where v is null", "select max(g), min(g) from s", "select g,w from s group by g,w order by max(v) desc, count(*)"]) + "\n",
    ]
    cs.append(make(r, [5, 4, 6], 30))
    cs.append(make(r, [8, 6, 7], 60, wrong=0.1))
    cs.append(make(r, [12, 10, 9], 60, wrong=0))
    cs.append(make(r, [0, 5, 3], 40))
    cs.append(make(r, [20, 15, 12], 80, wrong=0, null=0.4, limit=True))
    cs.append(make(r, [40, 30, 35], 40, sources=2, wrong=0, limit=True))
    cs.append(make(r, [1500, 1200, 800], 25, sources=1, wrong=0, limit=True, span=100))
    big = []
    big += table(r, "orders", 5000, [("id", "int"), ("customer", "int"), ("amount", "int"), ("state", "text")], null=0.03, span=400, texts=["open", "paid", "sent", "lost"])
    big += table(r, "people", 40, [("id", "int"), ("name", "text"), ("city", "text")], null=0.1, texts=["Rome", "Oslo", "Lima", "Kyiv", "Bonn"])
    big += [
        "SELECT state, COUNT(*) AS n, SUM(amount) AS total FROM orders GROUP BY state ORDER BY total DESC",
        "SELECT customer, SUM(amount) AS s FROM orders WHERE state <> 'lost' GROUP BY customer HAVING COUNT(*) > 8 ORDER BY s DESC, customer LIMIT 10",
        "SELECT p.city, COUNT(*) AS n FROM orders o JOIN people p ON o.customer = p.id GROUP BY p.city ORDER BY n DESC, city",
        "SELECT id, amount FROM orders WHERE state IS NULL ORDER BY amount DESC, id DESC LIMIT 12 OFFSET 3",
        "SELECT DISTINCT state AS s, amount AS a FROM orders ORDER BY a DESC, s LIMIT 20",
    ]
    cs.append("\n".join(big) + "\n")
    return cs
