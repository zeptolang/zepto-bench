```zepto
class Att:
    wa: int = 0
    done: bool = False
    stime: int = 0
    tried: bool = False

class Prob:
    solvers: int = 0
    tried: int = 0
    first: str = "-"

def main():
    lines = read_lines()
    n = int(lines[0].strip())
    subs: list[tuple[int, str, str, str]] = []
    for i in range(1, n + 1):
        p = lines[i].split()
        subs.append((int(p[0]), p[1], p[2], p[3]))
    # stable sort by judging time
    subs.sort(key=lambda s: s[0])

    teams: dict[str, dict[str, Att]] = {}
    probs: dict[str, Prob] = {}
    for s in subs:
        t = s[1]
        pr = s[2]
        v = s[3]
        if t not in teams:
            teams[t] = {}
        if pr not in probs:
            probs[pr] = Prob()
        ta = teams[t]
        if pr not in ta:
            ta[pr] = Att()
        a = ta[pr]
        P = probs[pr]
        if v == "CE":
            continue
        if a.done:
            continue
        if not a.tried:
            a.tried = True
            P.tried += 1
        if v == "WA":
            a.wa += 1
        else:
            a.done = True
            a.stime = s[0]
            if P.solvers == 0:
                P.first = t
            P.solvers += 1

    rows: list[tuple[int, int, int, str, str]] = []
    for name in teams.keys():
        ta = teams[name]
        solved = 0
        pen = 0
        last = 0
        details: list[str] = []
        for pr in sorted(ta.keys()):
            a = ta[pr]
            if a.done:
                solved += 1
                pen += a.stime + 20 * a.wa
                if a.stime > last:
                    last = a.stime
                if a.wa == 0:
                    details.append(pr + ":+")
                else:
                    details.append(pr + ":+" + str(a.wa))
            elif a.tried:
                details.append(pr + ":-" + str(a.wa))
        det = ",".join(details)
        if len(details) == 0:
            det = "-"
        rows.append((-solved, pen, last, name, det))

    rows.sort()

    rank = 0
    prevkey: tuple[int, int, int] = (0, 0, 0)
    for i in range(len(rows)):
        r = rows[i]
        key = (r[0], r[1], r[2])
        if i == 0 or key != prevkey:
            rank = i + 1
            prevkey = key
        solved = -r[0]
        print(f"{rank} {r[3]} {solved} {r[1]} {r[4]}")

    print("==")
    for pr in sorted(probs.keys()):
        P = probs[pr]
        print(f"{pr} {P.solvers} {P.tried} {P.first}")

main()
```