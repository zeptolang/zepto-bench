```zepto
def main():
    data = read_all().split()
    n = int(data[0])
    subs: list[tuple[int, str, str, str]] = []
    for i in range(n):
        base = 1 + 4 * i
        subs.append((int(data[base]), data[base + 1], data[base + 2], data[base + 3]))
    # stable sort by judging time keeps input order for equal times
    subs = sorted(subs, key=lambda s: s[0])

    tsolved: dict[str, int] = {}
    tpen: dict[str, int] = {}
    tlast: dict[str, int] = {}
    tprobs: dict[str, list[str]] = {}
    wa: dict[str, int] = {}
    solved: dict[str, bool] = {}
    attempted: dict[str, bool] = {}
    psolv: dict[str, int] = {}
    ptried: dict[str, int] = {}
    pfirst: dict[str, str] = {}

    for t, team, prob, verdict in subs:
        if team not in tsolved:
            tsolved[team] = 0
            tpen[team] = 0
            tlast[team] = 0
            tprobs[team] = []
        if prob not in psolv:
            psolv[prob] = 0
            ptried[prob] = 0
        if verdict == "CE":
            continue
        key = team + " " + prob
        if key in solved:
            continue
        if key not in attempted:
            attempted[key] = True
            tprobs[team].append(prob)
            ptried[prob] += 1
        if verdict == "WA":
            wa[key] = wa.get(key, 0) + 1
        else:
            solved[key] = True
            w = wa.get(key, 0)
            tsolved[team] += 1
            tpen[team] += t + 20 * w
            tlast[team] = t
            psolv[prob] += 1
            if prob not in pfirst:
                pfirst[prob] = team

    names = sorted(list(tsolved.keys()), key=lambda x: (-tsolved[x], tpen[x], tlast[x], x))

    rank = 0
    ps = 0
    pp = 0
    pl = 0
    for i in range(len(names)):
        team = names[i]
        s = tsolved[team]
        pen = tpen[team]
        l = tlast[team]
        if i == 0 or s != ps or pen != pp or l != pl:
            rank = i + 1
        ps = s
        pp = pen
        pl = l
        probs = sorted(tprobs[team])
        parts: list[str] = []
        for q in probs:
            key = team + " " + q
            w = wa.get(key, 0)
            if key in solved:
                if w == 0:
                    parts.append(q + ":+")
                else:
                    parts.append(q + ":+" + str(w))
            else:
                parts.append(q + ":-" + str(w))
        details = "-"
        if len(parts) > 0:
            details = ",".join(parts)
        print(f"{rank} {team} {s} {pen} {details}")

    print("==")
    pnames = sorted(list(psolv.keys()))
    for q in pnames:
        first = pfirst.get(q, "-")
        print(f"{q} {psolv[q]} {ptried[q]} {first}")

main()
```