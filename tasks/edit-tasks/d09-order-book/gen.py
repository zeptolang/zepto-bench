import random


def old_cases() -> list[str]:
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


def flow(r, n, mid, spread, qmax, ice, stops=0.05, dump=0.05, active=0.25):
    ls = []
    ids = []
    big = []  # iceberg orders
    for i in range(n):
        x = r.random()
        if ids and x < active:
            oid = r.choice(big[-25:]) if big and r.random() < 0.5 else r.choice(ids[-50:])
            y = r.random()
            if y < 0.2:
                ls.append(f"cancel {oid}")
            elif y < 0.5:
                ls.append(f"reduce {oid} {r.randint(1, qmax * r.choice([1, 1, 3]))}")
            elif y < 0.7:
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
            b = r.random() < 0.5
            side = "buy" if b else "sell"
            oid = r.choice(ids) if ids and r.random() < 0.01 else f"{r.choice('abXY')}{i}"
            ids.append(oid)
            p = max(1, mid + (-1 if b else 1) * r.randint(-spread // 3, spread))
            q = r.randint(1, qmax) * r.choice([1, 1, 1, 4])
            if r.random() < ice:
                q *= r.choice([1, 2, 5])
                big.append(oid)
                ls.append(f"{side} {oid} {q} {p} show {r.choice([q, q + 3, max(1, q // 2), max(1, q // 3), max(1, q // 10), max(1, q // 10)])}")
            elif r.random() < 0.08:
                ls.append(f"{side} {oid} {q} market")
            else:
                ls.append(f"{side} {oid} {q} {p}{r.choices(['', ' ioc', ' fok', ' post'], [12, 1, 3, 2])[0]}")
    return "\n".join(ls) + "\nbook 100\nstats\n"


def fuzz(r):
    return flow(r, r.choice([20, 60, 200]), r.choice([10, 100]), r.choice([3, 8]), r.choice([5, 20, 1000]), r.choice([0.15, 0.4, 0.8]), r.choice([0, 0.05, 0.15]))


def cases() -> list[str]:
    r = random.Random(8209)
    old = old_cases()
    cs = [old[1], old[2], old[3], old[5], old[9]]
    cs += [
        # the place in time: two iceberg orders and a plain one take turns; an incoming iceberg order; N not smaller than QTY
        "sell a 10 50 show 3\nsell b 7 50 show 5\nsell c 4 50\nsell d 2 49 show 9\nbook 5\nbuy x 8 50 ioc\nbook 5\nbuy y 11 50 ioc\norder a\norder b\norder c\nbook 5\nbuy z 100 51 show 6\nbook 5\norder z\nsell e 13 51\nsell f 1000 51 show 1000000000\nbook 5\norder z\nstats\n",
        # reduce: hidden part, both parts, everything; the place is kept; cancel; a filled iceberg order
        "buy a 20 10 show 5\nbuy b 5 10\nreduce a 12\nbook 1\norder a\nreduce a 4\nbook 1\nsell s1 2 10\nreduce a 1\nbook 1\nreduce a 1\nsell s2 1 10\nreduce a 1\norder a\nbuy c 9 10 show 2\nsell s3 1 10\nreduce c 6\nbook 1\nsell s4 5 10\nsell s5 1 10\norder c\nreduce c 1\ncancel c\nbuy d 9 11 show 4\nsell s6 3 11\nbook 2\ncancel d\norder d\nbuy e 9 11 show 4\nreduce e 9\nsell s7 2 1\nbook 2\nstats\n",
        # fok sees hidden quantities, post sees the price; reprice trades and starts again with N visible
        "sell a 30 100 show 1\nsell b 5 101 show 2\nbuy k1 36 101 fok\nbuy k2 31 100 fok\nbuy p 5 100 post\nbuy q 5 99 post show 3\n".replace(" post show 3", " show 3")
        + "buy k3 34 101 fok\nbook 9\nsell c 12 105 show 5\nsell c 1 1 show 1\nsell s 6 105\nbuy w 3 105\nbook 9\nreprice c 105\nbook 9\nbuy v 7 105\nbook 9\nreprice c 99\norder c\norder q\nbook 9\nreprice c 98\nbuy t 4 98 show 2\nreprice t 97\nsell u 3 97\nbook 9\norder t\nstats\n",
        # stop orders run into iceberg orders, and these change the latest price only through trades
        "sell a 12 100 show 4\nsell b 4 101 show 1\nsell c 10 103 show 3\nstopbuy s1 14 100\nstopbuy s2 5 103\nstopsell t1 4 99\nbuy d 6 99 show 2\nbuy e 6 98 show 5\nbuy f 1 100\nbook 9\nbuy g 8 103 ioc\nsell h 5 99\nbook 9\norder s1\norder t1\nstats\nstopsell t2 50 1000\nbook 9\nstats\n",
        # large quantities
        "sell a 1000000000 1000000 show 999999999\nbuy b 999999998 1000000 show 1\nbuy c 1 1000000\nbook 1\nbuy d 5 1000000\norder a\nstats\nsell e 1000000000 3 show 400000000\nbuy f 1000000000 4 show 1000000000\nbook 2\nstats\n",
    ]
    cs += [flow(r, 100, 20, 6, 10, 0.6, 0.1, 0.1), flow(r, 800, 100, 8, 30, 0.4), flow(r, 3000, 5000, 60, 1000, 0.3), flow(r, 9000, 400, 25, 200, 0.2, 0.03, 0.01, 0.2)]
    return cs
