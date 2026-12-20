```zepto
import sys

class Res:
    name: str
    solved: int
    pen: int
    last: int
    details: str

def main() -> None:
    data: list[str] = sys.stdin.read().split()
    n: int = int(data[0])
    times: list[int] = []
    teams_l: list[str] = []
    probs_l: list[str] = []
    verdicts: list[str] = []
    for i in range(n):
        base = 1 + 4 * i
        times.append(int(data[base]))
        teams_l.append(data[base + 1])
        probs_l.append(data[base + 2])
        verdicts.append(data[base + 3])

    order: list[int] = sorted(range(n), key=lambda j: times[j])

    team_seen: dict[str, bool] = {}
    team_list: list[str] = []
    team_probs: dict[str, list[str]] = {}

    prob_seen: dict[str, bool] = {}
    prob_list: list[str] = []
    solvers: dict[str, int] = {}
    tried: dict[str, int] = {}
    first: dict[str, str] = {}

    solve_t: dict[str, int] = {}
    wa: dict[str, int] = {}

    for idx in order:
        t = times[idx]
        tm = teams_l[idx]
        p = probs_l[idx]
        v = verdicts[idx]
        if tm not in team_seen:
            team_seen[tm] = True
            team_list.append(tm)
            team_probs[tm] = []
        if p not in prob_seen:
            prob_seen[p] = True
            prob_list.append(p)
            solvers[p] = 0
            tried[p] = 0
            first[p] = "-"
        if v == "CE":
            continue
        key = tm + " " + p
        if key in solve_t:
            continue
        if key not in wa:
            wa[key] = 0
            team_probs[tm].append(p)
            tried[p] = tried[p] + 1
        if v == "OK":
            solve_t[key] = t
            solvers[p] = solvers[p] + 1
            if first[p] == "-":
                first[p] = tm
        else:
            wa[key] = wa[key] + 1

    res: list[Res] = []
    for tm in team_list:
        solved = 0
        pen = 0
        last = 0
        parts: list[str] = []
        for p in sorted(team_probs[tm]):
            key = tm + " " + p
            k = wa[key]
            if key in solve_t:
                st = solve_t[key]
                solved += 1
                pen += st + 20 * k
                if st > last:
                    last = st
                if k == 0:
                    parts.append(p + ":+")
                else:
                    parts.append(p + ":+" + str(k))
            else:
                parts.append(p + ":-" + str(k))
        details = "-"
        if len(parts) > 0:
            details = ",".join(parts)
        res.append(Res(tm, solved, pen, last, details))

    res.sort(key=lambda r: (-r.solved, r.pen, r.last, r.name))

    out: list[str] = []
    rank = 0
    for j in range(len(res)):
        r = res[j]
        if j == 0:
            rank = 1
        else:
            q = res[j - 1]
            if q.solved != r.solved or q.pen != r.pen or q.last != r.last:
                rank = j + 1
        out.append(str(rank) + " " + r.name + " " + str(r.solved) + " " + str(r.pen) + " " + r.details)

    out.append("==")

    prob_list.sort()
    for p in prob_list:
        out.append(p + " " + str(solvers[p]) + " " + str(tried[p]) + " " + first[p])

    print("\n".join(out))

main()
```