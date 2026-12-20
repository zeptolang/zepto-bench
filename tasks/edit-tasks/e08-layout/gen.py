import random

WORDS = ["ok", "cancel", "name:", "a", "", "total 15", "x y z", "status", "Lorem ipsum dolor", "[ ]", "screen", "100%", "#", "~"]


NEW = [0, 0]  # probabilities of margin and hidden


def attrs(r, text, size, tight, number):
    a = []
    if NEW[0] and r.random() < NEW[0]:
        a.append(f"margin={r.choice([0, 1, 1, 1, 2, 2, 3, size])}")
    if NEW[1] and r.random() < NEW[1]:
        a.append("hidden")
    if r.random() < 0.5:
        a.append(f"id=n{number[0]}")
        number[0] += 1
    if r.random() < (0.3 if tight else 0.15):
        a.append(f"w={r.randint(0, size)}")
    if r.random() < (0.2 if tight else 0.1):
        a.append(f"h={r.randint(0, max(1, size // 2))}")
    if r.random() < 0.4:
        a.append(f"grow={r.choice([0, 1, 1, 2, 3, 7])}")
        if r.random() < 0.4:
            a.append(f"max={r.randint(0, size)}")
    if r.random() < 0.2:
        a.append(f"min={r.randint(0, size // 2)}")
    if not text:
        if r.random() < 0.3:
            a.append(f"pad={r.randint(0, 2)}")
        if r.random() < 0.4:
            a.append(f"gap={r.randint(0, 3)}")
        if r.random() < 0.4:
            a.append("border")
        if r.random() < 0.6:
            a.append("justify=" + r.choice(["start", "center", "end", "between", "between"]))
    if r.random() < 0.6:
        a.append("align=" + r.choice(["start", "center", "end"] + ([] if text else ["stretch"])))
    r.shuffle(a)
    return a


def tree(r, level, depth, kids, size, tight, number, out):
    text = level > 0 and (level >= depth or r.random() < 0.35)
    parts = ["text" if text else r.choice(["row", "col"])] + attrs(r, text, size, tight, number)
    if text:
        parts.append('"' + "\\n".join(" ".join(r.choice(WORDS) for _ in range(r.randint(1, 2))) for _ in range(r.choice([1, 1, 1, 2, 3]))) + '"')
    out.append("  " * level + " ".join(parts))
    if not text:
        for _ in range(r.randint(0 if level else 1, kids)):
            tree(r, level + 1, depth, kids, size, tight, number, out)


def screen(r, w, h, depth, kids, size, tight=False):
    out = [f"screen {w} {h}"]
    tree(r, 0, depth, kids, size, tight, [1], out)
    return out


def old_cases() -> list[str]:
    r = random.Random(7108)
    j = lambda *ss: "\n".join(x for s in ss for x in s) + "\n"
    cs = [
        'screen 1 1\nrow\nscreen 1 1\ncol border\n  text id=t "x"\nscreen 2 2\ncol border id=r\n  text id=t "x"\nscreen 3 1\ntext id=t w=1 h=7 align=center "abcd\\nx"\nscreen 4 2\ntext align=end "ab\\n"\nscreen 7 3\ntext align=center " a  \\n\\n screen 1 1"\n',
        # growing with limits: several rounds, and what is left over
        'screen 40 2\nrow justify=between\n  text grow=1 max=3 id=a "a"\n  text grow=1 max=10 id=b "b"\n  text grow=2 id=c "c"\n  text grow=3 max=1 id=d "d"\n  text id=e "e"\nscreen 41 1\nrow justify=between gap=1\n  text grow=1 max=9 id=a "a"\n  text grow=5 max=9 id=b "b"\n  text grow=9 max=5 id=c "c"\n  text id=d "d"\nscreen 10 1\nrow\n  text grow=3 id=a ""\n  text grow=3 id=b ""\n  text grow=3 id=c ""\n  text grow=0 id=d ""\nscreen 11 1\nrow\n  text grow=1 id=a ""\n  text grow=1000 id=b ""\n  text grow=1 id=c ""\n  text grow=1 id=d ""\nscreen 12 1\nrow\n  text grow=1 max=4 id=a ""\n  text grow=1 max=5 id=b ""\n  text grow=1 id=c ""\n',
        # shrinking
        'screen 20 1\nrow gap=1\n  text id=a "aaaaaaaaaa"\n  text id=b "bbbbbbbbbbbb"\n  text id=c "cccc"\n  text id=d w=3 "dddd"\nscreen 9 1\nrow\n  text id=a min=6 "aaaaaaaaaa"\n  text id=b "bbbbbbbbbbbb"\n  text id=c min=5 "cccc"\n  text id=d w=5 "dddd"\nscreen 4 3\ncol gap=2\n  text id=a "a\\na"\n  text id=b "b\\nb"\n  text id=c "c\\nc"\nscreen 5 1\nrow\n  text id=a w=4 "aaaaa"\n  text id=b w=4 "bbbbb"\n  text id=c "ccc"\n',
        # cutting off, small borders, cross sizes larger than the parent
        'screen 12 6\nrow border pad=1 align=center\n  col border w=3 h=9 id=tall\n    text id=t "in\\nside"\n  text h=0 id=zero "zero"\n  col border w=2 h=2 id=two\n    text id=u "u"\n  col border w=1 id=one\n    text id=v "v"\n  col border w=9 h=3 id=wide\n    text id=x "wide text"\nscreen 8 4\ncol align=end pad=1\n  row border h=1 id=p\n    text id=q "q"\n  text w=20 id=r "abcdefghijklmnop"\nscreen 6 5\ncol border pad=3 id=deep\n  text id=s "s"\n',
        'screen 11 7\ncol justify=between align=center\n  text id=a "1"\n  text id=b "22"\n  text id=c "333"\n  text id=d "4444"\nscreen 11 7\ncol justify=center gap=1 align=end\n  text id=a "1"\n  row id=b\n  text id=c "333"\nscreen 11 7\nrow justify=between align=start\n  text id=a "1"\nscreen 11 7\nrow justify=end align=stretch\n  col id=z justify=end\n    text id=a "1"\n  col w=2 border id=e\n',
    ]
    cs.append(j(*[screen(r, r.randint(3, 25), r.randint(2, 9), 2, 3, 8) for _ in range(12)]))
    cs.append(j(*[screen(r, r.randint(10, 40), r.randint(4, 14), 3, 4, 12, True) for _ in range(12)]))
    cs.append(j(*[screen(r, r.randint(30, 80), r.randint(10, 25), 4, 4, 20) for _ in range(12)]))
    cs.append(j(*[screen(r, 100, 40, 5, 4, 30) for _ in range(8)]))
    cs.append(j(*[screen(r, 120, 50, 6, 5, 25, True) for _ in range(5)]))
    # deep nesting
    deep = ["screen 90 45"]
    for i in range(39):
        deep.append("  " * i + f"{'row' if i % 3 else 'col'} border grow=1 id=d{i}" + (" align=center justify=end" if i % 5 == 4 else ""))
        if i % 4 == 2:
            deep.append("  " * (i + 1) + f'text "{i}"')
    cs.append("\n".join(deep) + "\n")
    # a big table and a long list that does not fit
    table = ["screen 300 300", "col border gap=0 id=table"]
    for y in range(120):
        table.append(f"  row gap=1 grow={y % 3} id=r{y}")
        for x in range(16):
            table.append(f'    text grow={(x * y) % 4} max={10 + x} align={["start", "center", "end"][x % 3]} "{"abcdefghijklmnopqrstuvwxyz"[:r.randint(0, 26)]}"')
    cs.append("\n".join(table) + "\n")
    return cs


def new_screens(r, margin, hidden, screens):
    """screens() with the new attributes in use"""
    NEW[:] = margin, hidden
    out = "\n".join(x for s in screens() for x in s) + "\n"
    NEW[:] = 0, 0
    return out


def fuzz(r):
    size = r.choice([4, 8, 12, 20])
    return new_screens(r, r.choice([0, 0.2, 0.5]), r.choice([0, 0.05, 0.2]), lambda: [
        screen(r, r.randint(1, size * 4), r.randint(1, size * 2), r.randint(1, 4), r.randint(1, 5), size, r.random() < 0.5) for _ in range(6)])


def cases() -> list[str]:
    r = random.Random(8108)
    old = old_cases()
    cs = [old[1], old[2], old[3], old[6], old[11]]
    cs += [
        # natural sizes and cross direction
        'screen 14 7\nrow align=center id=r\n  text margin=1 id=a "a"\n  col border margin=1 id=b\n    text margin=1 id=c "cc\\nc"\n  text margin=3 id=d "d"\n  text margin=4 id=e "e"\n'
        'screen 9 5\ncol align=end margin=7 id=root\n  text margin=1 id=a "a"\n  text margin=1 w=20 id=b "bbbbbbbbbbbbbb"\n  text margin=0 id=c "c"\n'
        'screen 9 5\nrow pad=1\n  col margin=1 id=s\n    text id=t "tall\\ntall"\n  col h=9 w=2 border margin=1 id=u\n'
        'screen 6 4\nrow align=start\n  text margin=1000 id=far "x"\n  text id=lost "y"\n',
        # growing, shrinking and free space
        'screen 30 3\nrow justify=between gap=1\n  text grow=1 max=5 margin=1 id=a "a"\n  text margin=2 id=b "b"\n  text grow=2 max=4 id=c "c"\nscreen 30 3\nrow justify=center\n  text margin=2 id=a "a"\n  text margin=1 id=b "b"\n'
        'screen 30 3\nrow justify=end gap=2\n  text margin=1 id=a "a"\n  text id=b "b"\n  text margin=3 id=c "c"\nscreen 12 3\nrow\n  text margin=1 id=a "aaaaaa"\n  text margin=1 id=b min=2 "bbbbbb"\n  text id=c w=3 margin=1 "ccc"\n'
        'screen 10 9\ncol\n  text margin=1 grow=1 id=a "a\\na"\n  text grow=1 id=b "b\\nb"\n  text margin=1 grow=2 max=1 id=c "c"\n',
        # hidden: gaps, space between, ids below, the root, natural sizes without the hidden child
        'screen 21 3\nrow justify=between gap=2\n  text hidden id=a "a"\n  text id=b "b"\n  text id=c hidden w=9 grow=5 "c"\n  text id=d "d"\n  row hidden border id=e\n    text id=f "f"\n    col id=g\n      text hidden id=h "h"\n  text id=i "i"\n'
        'screen 5 2\ncol hidden border id=root\n  text id=x "x"\nscreen 8 4\nrow justify=between\n  text id=x "x"\n  text hidden id=y "y"\nscreen 12 6\nrow align=start id=r\n  col border id=box\n    text hidden "a long line"\n    text id=s "s"\n  col border id=none\n    text hidden "a"\n    text hidden "b"\n'
        'screen 4 1\ntext hidden id=only "only"\nscreen 4 1\ntext margin=1 id=only "only hidden"\n',
        # margins together with cut off boxes and small borders
        'screen 16 7\nrow border pad=1 id=o\n  col border margin=1 grow=1 id=p\n    text margin=1 id=q "inner text"\n  col border w=1 margin=1 id=s\n    text id=t "t"\n  row margin=1 align=stretch border id=u\n    text margin=2 id=v "v"\n',
    ]
    cs.append(new_screens(r, 0.4, 0, lambda: [screen(r, r.randint(5, 30), r.randint(3, 14), 2, 3, 8) for _ in range(12)]))
    cs.append(new_screens(r, 0, 0.2, lambda: [screen(r, r.randint(10, 40), r.randint(4, 14), 3, 4, 12, True) for _ in range(12)]))
    cs.append(new_screens(r, 0.3, 0.1, lambda: [screen(r, r.randint(30, 80), r.randint(10, 35), 4, 4, 12) for _ in range(15)]))
    cs.append(new_screens(r, 0.2, 0.05, lambda: [screen(r, 120, 50, 6, 5, 25, True) for _ in range(5)]))
    cs.append(new_screens(r, 0.6, 0.02, lambda: [screen(r, 100, 60, 5, 4, 6) for _ in range(8)]))
    return cs
