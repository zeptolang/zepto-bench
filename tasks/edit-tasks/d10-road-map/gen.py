import random


def old_cases() -> list[str]:
    r = random.Random(210)
    cs = [
        "regions\ncritical\nnetwork\nroute a b\nnear a 5\ntown a\ntown a\nroute a b\nroute b a\nroute c b 3\nroute a a\nroute a a 0\nnear a 1000000000000000000\nregions\ncritical\nnetwork\nroad b b 5\nroute b a\nregions\n",
        "road a b 5\nroad b a 6\nroad a b 5 toll\nclose b a\nclose a b\nroad b a 1\nroute a b\nregions\nnetwork\ncritical\nopen b a\nopen b a\nremove b a\nremove b a\nopen a b\nclose a z\nremove z a\nroute a b\nroad b a 1 toll\nroute a b\nroute a b 0\nroute b a 1\n",
        # ties: many equal routes, names in byte order
        "road s 10 1\nroad s 9 1\nroad s B 1\nroad s a 1\nroad 10 t 2\nroad 9 t 1\nroad B t 1\nroad a t 1\nroute s t\nroute t s\nroad s t 2\nroute s t\nclose s t\nclose 9 t\nroute s t\nroad 10 A 1\nroad A t 1\nroute s t\nroute t s\nnear s 1\nnear s 2\nnear t 1\nnear t 0\ncritical\n",
        # tolls: the smaller name is only possible with enough tolls left
        "road s a 1 toll\nroad s b 1\nroad a t 1 toll\nroad b t 1 toll\nroad a u 1\nroad u t 1\nroad t z 1 toll\nroute s t\nroute s t 2\nroute s t 1\nroute s t 0\nroute s z 2\nroute s z 1\nroute s z 3\nroute z s 10\nroad s z 100\nroute s z 0\nroute s z 1\nroute s t 0\nroute u b 0\nroute u b 1\n",
        # long lengths
        "".join(f"road n{i} n{i + 1} 1000000000000000\n" for i in range(1500)) + "route n0 n1500\nnetwork\nnear n0 1000000000000000000\nnear n750 2999999999999999\ncritical\n",
    ]

    def rnd(nt, nroads, nq, wmax, ptoll, heavy, dens=0.5):
        names = []
        while len(names) < nt:
            n = r.choice(["", "T", "x", "Ab"]) + str(r.randrange(nt * 3))
            if n not in names:
                names.append(n)
        ls = []
        roads = []
        for i in range(nroads):
            a = r.randrange(nt)
            b = min(nt - 1, max(0, a + r.randint(-5, 5))) if r.random() < dens else r.randrange(nt)
            if a == b and r.random() < 0.95:
                b = a - 1 if a else 1
            ls.append(f"road {names[a]} {names[b]} {r.randint(1, wmax)}" + (" toll" if r.random() < ptoll else ""))
            roads.append((names[a], names[b]))
        for _ in range(nq):
            x = r.random()
            a, b = r.choice(roads) if roads and r.random() < 0.95 else (r.choice(names), r.choice(names))
            if r.random() < 0.5:
                a, b = b, a
            if x < 0.2:
                ls.append(f"close {a} {b}")
            elif x < 0.3:
                ls.append(f"open {a} {b}")
            elif x < 0.36:
                ls.append(f"remove {a} {b}")
            elif x < 0.44:
                ls.append(f"road {a} {b} {r.randint(1, wmax)}")
            elif x < 0.44 + heavy:
                q = r.random()
                a, b = r.choice(names), r.choice(names)
                if r.random() < 0.02:
                    a += "q"
                ls.append(
                    f"route {a} {b}" if q < 0.35 else f"route {a} {b} {r.choice([0, 1, 1, 2, 3, 10])}" if q < 0.65
                    else f"near {a} {r.randint(0, wmax * 4)}" if q < 0.85 else r.choice(["regions", "critical", "network"])
                )
        return "\n".join(ls) + "\nregions\ncritical\nnetwork\n"

    cs += [
        rnd(8, 14, 60, 3, 0.3, 0.5),
        rnd(12, 22, 200, 2, 0.5, 0.5),
        rnd(40, 70, 400, 4, 0.4, 0.5),
        rnd(40, 45, 300, 10**15, 0.3, 0.5, 0.9),
        rnd(300, 600, 300, 5, 0.3, 0.5, 0.9),
        rnd(4000, 7000, 3000, 1000, 0.2, 0.01, 0.8),
    ]
    # a grid with unit lengths: huge numbers of equally short routes
    ls = []
    for i in range(40):
        for j in range(40):
            for di, dj in ((0, 1), (1, 0)):
                if i + di < 40 and j + dj < 40:
                    ls.append(f"road c{i}x{j} c{i + di}x{j + dj} 1" + (" toll" if (i * 7 + j * 3) % 11 == 0 else ""))
    cs.append("\n".join(ls) + "\nroute c0x0 c39x39\nroute c39x39 c0x0 0\nroute c0x39 c39x0 1\nnear c20x20 4\ncritical\nnetwork\n")
    return cs


def traffic(r, nt, nroads, nq, wmax, ptoll, heavy, dens=0.5, limits=0.5, top=5):
    """like the old random maps, with limits from 1 to top and loads around them"""
    names = []
    while len(names) < nt:
        n = r.choice(["", "T", "x", "load", "limit"]) + str(r.randrange(nt * 3))
        if n not in names:
            names.append(n)
    ls = []
    roads = []

    def road(a, b):
        ls.append(f"road {a} {b} {r.randint(1, wmax)}" + (" toll" if r.random() < ptoll else "") + (f" limit={r.randint(1, top)}" if r.random() < limits else ""))

    for _ in range(nroads):
        a = r.randrange(nt)
        b = min(nt - 1, max(0, a + r.randint(-5, 5))) if r.random() < dens else r.randrange(nt)
        if a == b and r.random() < 0.95:
            b = a - 1 if a else 1
        road(names[a], names[b])
        roads.append((names[a], names[b]))
    for _ in range(nq):
        x = r.random()
        a, b = r.choice(roads) if r.random() < 0.95 else (r.choice(names), r.choice(names))
        if r.random() < 0.5:
            a, b = b, a
        if x < 0.1:
            ls.append(f"close {a} {b}")
        elif x < 0.16:
            ls.append(f"open {a} {b}")
        elif x < 0.2:
            ls.append(f"remove {a} {b}")
        elif x < 0.28:
            road(a, b)
        elif x < 0.45:
            ls.append(f"limit {a} {b} {r.choice(['none', r.randint(1, top), r.randint(1, top), r.randint(1, top)])}")
        elif x < 0.45 + heavy:
            q = r.random()
            a, b = r.choice(names), r.choice(names)
            if r.random() < 0.02:
                a += "q"
            s = (
                f"route {a} {b}" if q < 0.35 else f"route {a} {b} {r.choice([0, 1, 1, 2, 3, 10])}" if q < 0.65
                else f"near {a} {r.randint(0, wmax * 4)}" if q < 0.8 else r.choice(["regions", "critical", "network"])
            )
            ls.append(s + (f" load={r.randint(1, top + 1)}" if r.random() < 0.75 else ""))
    return "\n".join(ls) + "\n" + "".join(f"{q}{s}\n" for q in ("regions", "critical", "network") for s in ("", f" load={top // 2 + 1}", f" load={top}", f" load={top + 1}"))


def fuzz(r):
    nt = r.choice([4, 8, 12, 25])
    return traffic(r, nt, r.randint(nt, nt * 2), r.choice([30, 80, 200]), r.choice([1, 3, 50]), r.choice([0, 0.3, 0.6]), 0.5, r.choice([0.2, 0.6]), r.choice([0.2, 0.5, 0.9]), r.choice([2, 5, 10**9]))


def cases() -> list[str]:
    r = random.Random(8210)
    old = old_cases()
    cs = [old[1], old[2], old[3], old[7], old[9]]
    cs += [
        # limits on existing, closed, missing and new roads; errors of road do not change a limit; towns named like the new words
        "road a b 5 limit=3\nroad b a 6 limit=9\nroad a a 1 limit=1\nroute a b load=3\nroute a b load=4\nclose a b\nlimit b a 4\nroute a b load=4\nopen a b\nroute b a load=4\nroute b a load=5\nroute b a 0 load=4\nlimit a b none\nlimit a b none\nroute a b load=1000000000\nlimit b a 1000000000\nroute a b load=1000000000\nlimit a z 5\nlimit z y none\nlimit a a 1\nregions\n"
        "remove a b\nroad a b 7 toll\nroute a b load=999999999\nroute a b 0 load=1\nroute a b 1 load=1\nremove b a\nlimit a b 5\nroad load limit 3 limit=2\nroute load limit load=2\nroute limit load 5 load=3\nnear load 5 load=2\nnear load 5 load=3\nroad toll none 4 toll limit=7\nroute toll none 0 load=1\nroute none toll 1 load=7\nlimit none toll 6\nroute none toll 1 load=7\nregions load=7\n",
        # questions without towns and roads, unknown towns, the same town
        "regions load=5\ncritical load=5\nnetwork load=5\nroute a b load=5\nnear a 5 load=5\ntown a\nroute a b 3 load=5\nroute b a load=5\nroute a a load=5\nroute a a 0 load=5\nnear a 1000000000000000000 load=5\nregions load=5\nroad a b 1 limit=4\nroad b c 2 limit=5\nroad c a 4 limit=6\n"
        + "".join(f"{q} load={w}\n" for w in (4, 5, 6, 7) for q in ("regions", "critical", "network", "near a 9", "route a b", "route b c")) + "critical\nnetwork\nregions\n",
        # ties and tolls change with the load
        "road s 10 1 limit=1\nroad s 9 1 limit=3\nroad s B 1\nroad s a 1 toll limit=4\nroad 10 t 2\nroad 9 t 1 limit=2\nroad B t 1 limit=3\nroad a t 1\n" + "".join(f"route s t{k} load={w}\nroute t s{k} load={w}\n" for w in range(1, 6) for k in ("", " 0", " 1"))
        + "limit 10 s 5\nroad 10 A 1 limit=5\nroad A t 1 toll limit=5\nroute s t load=5\nroute t s 1 load=5\nroute s t 0 load=5\nnear s 3 load=5\nnear s 2 load=3\ncritical load=5\ncritical load=3\nnetwork load=3\n",
    ]
    cs += [
        traffic(r, 8, 14, 80, 3, 0.3, 0.5),
        traffic(r, 14, 26, 250, 2, 0.4, 0.5, top=3),
        traffic(r, 40, 80, 400, 4, 0.4, 0.5, limits=0.7),
        traffic(r, 40, 60, 300, 10**15, 0.3, 0.5, 0.9, top=10**9),
        traffic(r, 300, 700, 250, 5, 0.3, 0.5, 0.9, limits=0.4),
        traffic(r, 3000, 6000, 2500, 1000, 0.2, 0.01, 0.8, limits=0.3),
    ]
    return cs
