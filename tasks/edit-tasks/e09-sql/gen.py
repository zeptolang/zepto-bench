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

    new = 0  # share of CASE and of DISTINCT in aggregates
    deep = 0  # CASE in CASE

    def case(self, d, agg, f):
        r, kw = self.r, self.kw
        self.deep += 1
        s = kw("CASE")
        for _ in range(r.choice([1, 1, 2, 3])):
            s += f" {kw('WHEN')} {self.cond(d - 1, agg)} {kw('THEN')} {f()}"
        if r.random() < 0.6:
            s += f" {kw('ELSE')} {f()}"
        self.deep -= 1
        return f"{s} {kw('END')}"

    def num(self, d, agg=False):
        r = self.r
        if self.deep < 2 and d > 0 and r.random() < self.new:
            return self.case(d, agg, lambda: self.num(d - 1, agg))
        k = r.random()
        if agg and k < 0.6:
            f = r.choice(["COUNT", "SUM", "MIN", "MAX"])
            if r.random() < 0.25:
                return self.kw("COUNT") + r.choice(["(*)", " ( * )"])
            once = self.kw("DISTINCT") + " " if self.new and r.random() < 0.5 else ""
            return f"{self.kw(f)}({once}{self.inner(lambda: self.num(d - 1 if not self.new else r.randint(0, 1)))})"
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
        if self.deep < 2 and r.random() < self.new / 2:
            return self.case(1, agg, lambda: self.text(agg) if r.random() < 0.4 else r.choice(["'x'", "'yes'", "NULL", "''''"]))
        if self.new and agg and r.random() < 0.2:
            return f"{r.choice(['MIN', 'max', 'Min'])}(distinct {self.inner(self.text)})"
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


def make(r, sizes, n, sources=3, wrong=0.02, limit=False, new=0, **kw):
    out = []
    for name, size in zip(SCHEMA, sizes):
        out += table(r, name, size, SCHEMA[name], **kw)
    g = Gen(r, SCHEMA, wrong)
    g.new = new
    out += [g.query(sources, limit) for _ in range(n)]
    return "\n".join(out) + "\n"


def old_cases() -> list[str]:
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


def fuzz(r):
    return make(r, [r.choice([0, 1, 4, 8, 12]) for _ in range(3)], 25, r.randint(1, 3), r.choice([0, 0, 0.05]), r.random() < 0.3, new=r.choice([0.1, 0.25, 0.4]), null=r.choice([0.1, 0.4]), span=r.choice([4, 12]))


def cases() -> list[str]:
    r = random.Random(8109)
    old = old_cases()
    cs = [old[1], old[3], old[4], old[6], old[7]]
    cs.append("table t 6\na:int b:int s:text\n1|10|x\n2||y\n|30|x\n2|10|\n||\n-3|5|Z\ntable e 0\na:int s:text\n" + "\n".join([
        "select case when a=1 then 'one' when a=2 then 'two' else 'many' end as w, a from t", "select a, case when a>0 then b end from t", "select case when null then 1 when a is null then 2 when not a=2 then 3 end as k from t",
        "select case when a>1 then 1 when a>0 then 2 when a<=2 then 3 else -1 end*10+1 as v from t", "select -case when a>0 then a else 0-a end from t", "select 1 from t where case when a is null then 0 else a end = 0",
        "select a from t where case when s='x' then b else a end in (10, 2, 30)", "select a, s from t order by case when s is null then 'a' else s end desc, case when a=2 then null else a end", "select case when case when a=2 then 1 else 0 end=1 then case when b is null then 'n' end else 'else' end from t",
        "select case when a between 1 and 2 and b=10 or s='Z' then s end as s from t order by s", "select distinct case when a>0 then 'p' when a<0 then 'n' end as sign from t order by sign desc", "select (case when 1=1 then a end) as a from t limit 2",
        "SELECT CASE WHEN a=1 THEN'x'WHEN a=2 THEN'y'ELSE'z'END FROM t", "select a from t x join e on case when x.a=1 then 1 end=1", "select x.a, y.b from t x left join t y on x.a=case when y.a=2 then 1 when y.a=1 then 2 end", "select case when a=1 then null else null end from t",
        "select case when s like 'x' then s else 'no ' end as q, count(*) from t group by s having case when s is null then 2 else count(*) end > 1"]) + "\n")
    cs.append("table t 8\ng:text v:int w:int\na|1|1\na|1|2\na|2|2\nb||3\nb||3\n|5|\n|5|5\na|-1|\n" + "\n".join([
        "select count(distinct g), count(g), count(distinct v), sum(distinct v), sum(v), min(distinct v), max(distinct g) from t", "select g, count(distinct v) as c, sum(distinct w) from t group by g order by c desc, g", "select count(distinct v+w), sum(distinct v*0), count(distinct 1), count(distinct null), sum(distinct null) from t",
        "select g from t group by g having count(distinct v)<count(v)", "select sum(case when g='a' then v else 0 end) as a, count(case when g='b' then 1 end) as b, count(distinct case when v>0 then 'p' when v<0 then 'n' end) as s from t", "select case when count(*)>3 then 'big' when sum(distinct v)=5 then 'five' else min(g) end as k, g from t group by g order by k",
        "select g, case when g is null then max(w) else sum(distinct v)-count(distinct w) end from t group by g order by case when g='b' then 0 else count(*) end", "select case when g='zz' then 1 end from t", "select sum(distinct case when v=1 then w when v=2 then w end) from t where g='a'", "select distinct count(distinct w) as n from t group by g order by n",
        "select count(distinct v) from t where 1=0", "select sum(DISTINCT(v)) from t", "select count(distinct-v) from t", "select case when count(distinct v)=3 then 'three' end from t having max(v)=5", "select 1 from t order by count(distinct v)"]) + "\n")
    # errors, also in parts that are never evaluated
    cs.append("table a 2\nid:int n:text\n1|x\n2|y\ntable b 2\nid:int a:int\n1|2\n2|\n" + "\n".join([
        "select case when 1=1 then 1 else zz end from a", "select case when yy=1 then zz end from a", "select case when 1=0 then id end from a join b on a.id=b.id", "select case when n='x' then id else b.q end from a join b on a.id=b.a", "select case when id=1 then n end from a group by id", "select case when id=1 then max(n) else n end from a group by id",
        "select case when count(*)>5 then n end from a", "select count(distinct q) from a", "select count(distinct id), n from a", "select sum(distinct id) from a join b on a.id=b.id", "select sum(distinct a.id) from a join b on a.id=b.id", "select n from a order by case when count(*)=1 then 1 end", "select n from a group by n order by case when id=1 then 1 end",
        "select n from a group by n having case when max(id)=1 then 1 else id end=1", "select id as n, case when n='x' then 1 end as m from a order by case when n='x' then 2 else 1 end", "select id as n from a order by n desc", "select case when a.n='x' then 'q' end as id from a order by id", "select id from a where case when c.id=1 then 1 end=1",
        "select id from a join b x on case when x.a=2 then a.id end=1 order by zz", "select a.id from a join b x on case when x.a=2 then a.id end=1", "select case when n='x' then id end, zz from q"]) + "\n")
    cs.append(make(r, [5, 4, 6], 40, new=0.4))
    cs.append(make(r, [12, 10, 9], 70, wrong=0, new=0.3, null=0.3))
    cs.append(make(r, [8, 6, 7], 70, wrong=0.1, new=0.3))
    cs.append(make(r, [20, 15, 12], 80, wrong=0, new=0.2, span=5, limit=True))
    cs.append(make(r, [1200, 900, 700], 25, sources=1, wrong=0, limit=True, span=60, new=0.3))
    big = table(r, "orders", 4000, [("id", "int"), ("customer", "int"), ("amount", "int"), ("state", "text")], null=0.03, span=400, texts=["open", "paid", "sent", "lost"])
    big += [
        "SELECT state, COUNT(DISTINCT customer) AS n, SUM(DISTINCT amount) AS total FROM orders GROUP BY state ORDER BY total DESC",
        "SELECT customer, SUM(CASE WHEN state='paid' THEN amount WHEN state='lost' THEN -amount ELSE 0 END) AS s FROM orders GROUP BY customer HAVING COUNT(DISTINCT state) = 4 ORDER BY s DESC, customer LIMIT 15",
        "SELECT CASE WHEN amount<100 THEN 'small' WHEN amount<300 THEN 'middle' WHEN amount IS NOT NULL THEN 'big' END AS size, id FROM orders ORDER BY size, id DESC LIMIT 10 OFFSET 100",
    ]
    cs.append("\n".join(big) + "\n")
    return cs
