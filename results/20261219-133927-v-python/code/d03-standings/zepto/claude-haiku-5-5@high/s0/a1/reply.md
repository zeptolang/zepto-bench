```zepto
def main():
    data = read_lines()
    n = 0
    if len(data) > 0:
        n = int(data[0].strip())
    subs: list[tuple[int, int, str, str, str]] = []
    for i in range(n):
        p = data[i + 1].strip().split(" ")
        subs.append((int(p[0]), i, p[1], p[2], p[3]))
    subs.sort(key=lambda r: (r[0], r[1]))

    team_seen: dict[str, bool] = {}
    prob_seen: dict[str, bool] = {}
    wa: dict[tuple[str, str], int] = {}
    solved: dict[tuple[str, str], int] = {}
    tried: dict[tuple[str, str], bool] = {}
    team_probs: dict[str, list[str]] = {}
    t_solved: dict[str, int] = {}
    t_pen: dict[str, int] = {}
    t_last: dict[str, int] = {}
    p_solvers: dict[str, int] = {}
    p_tried: dict[str, int] = {}
    p_first: dict[str, str] = {}

    for r in subs:
        t = r[0]
        team = r[2]
        prob = r[3]
        v = r[4]
        team_seen[team] = True
        prob_seen[prob] = True
        if v == "CE":
            continue
        key = (team, prob)
        if key in solved:
            continue
        if key not in tried:
            tried[key] = True
            p_tried[prob] = p_tried.get(prob, 0) + 1
            if team in team_probs:
                team_probs[team].append(prob)
            else:
                team_probs[team] = [prob]
        if v == "WA":
            wa[key] = wa.get(key, 0) + 1
        else:
            w = wa.get(key, 0)
            pen = t + 20 * w
            solved[key] = pen
            t_solved[team] = t_solved.get(team, 0) + 1
            t_pen[team] = t_pen.get(team, 0) + pen
            t_last[team] = t
            p_solvers[prob] = p_solvers.get(prob, 0) + 1
            if prob not in p_first:
                p_first[prob] = team

    rows: list[tuple[int, int, int, str]] = []
    for name in team_seen:
        rows.append((t_solved.get(name, 0), t_pen.get(name, 0), t_last.get(name, 0), name))
    rows.sort(key=lambda x: (-x[0], x[1], x[2], x[3]))

    rank = 0
    for i in range(len(rows)):
        row = rows[i]
        if i == 0:
            rank = 1
        else:
            prev = rows[i - 1]
            if prev[0] != row[0] or prev[1] != row[1] or prev[2] != row[2]:
                rank = i + 1
        ps: list[str] = team_probs.get(row[3], [])
        ps.sort()
        parts: list[str] = []
        for pr in ps:
            key = (row[3], pr)
            k = wa.get(key, 0)
            if key in solved:
                if k == 0:
                    parts.append(pr + ":+")
                else:
                    parts.append(pr + ":+" + str(k))
            else:
                parts.append(pr + ":-" + str(k))
        details = "-"
        if len(parts) > 0:
            details = ",".join(parts)
        print(f"{rank} {row[3]} {row[0]} {row[1]} {details}")

    print("==")
    pnames: list[str] = []
    for pr in prob_seen:
        pnames.append(pr)
    pnames.sort()
    for pr in pnames:
        first = p_first.get(pr, "-")
        print(f"{pr} {p_solvers.get(pr, 0)} {p_tried.get(pr, 0)} {first}")
```