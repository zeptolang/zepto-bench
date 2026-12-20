import random


def cases() -> list[str]:
    r = random.Random(209)
    cs = [
        "stats\nbook 3\ncancel x\nreduce x 5\nreprice x 5\norder x\nsell x 5 market\norder x\nsell x 5 5\nbuy y 1 5 fok\nbuy z 1 5 ioc\nstats",
        # time priority: partial fills, reduce keeps the place, reprice to the same price loses it
        "buy a 10 100\nbuy b 10 100\nbuy c 10 100\nsell s1 4 100\nreduce a 5\nreprice b 100\nbook 2\nsell s2 5 99\nsell s3 5 100\norder a\norder c\nreduce c 3\norder c\nreduce c 3\norder c\nreduce b 11\nreduce b 1\nbook 9\nstats\n",
        # flags
        "sell a 5 10\nsell b 5 11\nsell c 5 12\nbuy d 11 11 fok\nbuy d 1 1\nbuy e 10 11 fok\nbuy f 5 11 post\nbuy g 1 12 post\nbuy g 1 11 post\nsell h 9 11 ioc\nsell i 3 5 post\nsell i 3 6 post\nsell A 2 5 ioc\nbook 100\nbuy z 100 market\norder h\norder z\norder d\nstats\n",
        # a chain of stops, with the price going up and down again
        "sell s1 5 100\nsell s2 5 101\nsell s3 5 102\nsell s4 5 110\nbuy b1 5 95\nbuy b2 5 90\nbuy b3 5 80\nstopbuy t1 5 101\nstopbuy t2 4 100\nstopsell u1 12 101\nstopbuy t3 1 80\nstopsell u2 2 85\ncancel t3\nstopbuy t4 3 102\nstopbuy t2 1 1\nreduce t4 1\nreprice t4 5\norder t4\nbuy go 5 market\nbook 9\norder u1\norder t4\norder u2\nstopsell v 3 1000000000000\nstopbuy v2 3 1000000000000\norder v\nstats\ncancel t4\ncancel v2",
        # triggered at once; a stop that stops being triggerable
        "sell a 1 50\nbuy b 1 50\nstopbuy c 5 50\nsell d 10 60\nstopbuy e 5 51\nstopsell f 5 49\nbuy g 5 40\nbuy h 1 60\nstopsell i 1 60\nstats\nbook 1\nstopbuy j 2 40\nstats\norder f\n",
        # the notional near 2^63 and rounding of the average
        "sell a 999999999 1000000000000\nbuy b 9000000 market\nstats\nbuy c 222336 1000000000000\nstats\nbuy d 1 1\nsell e 1 1\nstats\n",
        "sell a 20000 1\nbuy a1 1 1\nstats\nbuy b 2 1\nstats\nsell c 1 2\nreduce a 20000\nbuy d 1 2\nstats\nsell e 60000 1\nbuy f 19996 1\nstats\nsell g 1 3\nreprice e 4\nbuy h 1 3\nstats\n",
        "stopsell x 1 5\nbuy m 3 5\nbuy n 3 4\nsell o 1 5 ioc\nreprice n 5\nsell p 4 5\nreprice p 5\nbuy q 2 7\nreprice q 8\nreprice m 2\nreprice n 6\nsell q2 1 6 fok\nsell r 9 1\nreprice r 9\nbook 5\nstats\n",
    ]

    def rnd(n, mid, spread, qmax, stops=0.04, dump=0.03, active=0.2):
        ls = []
        ids = []
        for i in range(n):
            x = r.random()
            if ids and x < active:
                oid = r.choice(ids[-60:]) if r.random() < 0.9 else r.choice(ids)
                y = r.random()
                if y < 0.35:
                    ls.append(f"cancel {oid}")
                elif y < 0.5:
                    ls.append(f"reduce {oid} {r.randint(1, qmax)}")
                elif y < 0.75:
                    ls.append(f"reprice {oid} {max(1, mid + r.randint(-spread, spread))}")
                else:
                    ls.append(f"order {oid}")
            elif x < active + stops:
                ids.append(f"s{i}")
                b = r.random() < 0.5
                ls.append(f"{'stopbuy' if b else 'stopsell'} s{i} {r.randint(1, qmax)} {max(1, mid + (1 if b else -1) * r.randint(-spread // 8, spread))}")
            elif x < active + stops + dump:
                ls.append(r.choice([f"book {r.randint(1, 8)}", "stats"]))
            else:
                oid = r.choice(ids) if ids and r.random() < 0.01 else f"{r.choice('abXY')}{i}"
                ids.append(oid)
                b = r.random() < 0.5
                q = r.randint(1, qmax) * (4 if r.random() < 0.05 else 1)
                if r.random() < 0.06:
                    ls.append(f"{'buy' if b else 'sell'} {oid} {q} market")
                    continue
                p = max(1, mid + (-1 if b else 1) * r.randint(-spread // 3, spread))
                fl = r.choices(["", " ioc", " fok", " post"], [16, 1, 2, 2])[0]
                ls.append(f"{'buy' if b else 'sell'} {oid} {q} {p}{fl}")
                if r.random() < 0.05:
                    mid = max(spread + 1, mid + r.randint(-spread // 4, spread // 4))
        return "\n".join(ls) + "\nbook 100\nstats\n"

    cs += [rnd(80, 20, 8, 10, 0.12, 0.1), rnd(1000, 100, 12, 20), rnd(3000, 5000, 300, 1000), rnd(14000, 10**10, 10**6, 10000, 0.03, 0.01), rnd(20000, 500, 40, 100, 0.03, 0.005, 0.1)]
    return cs
