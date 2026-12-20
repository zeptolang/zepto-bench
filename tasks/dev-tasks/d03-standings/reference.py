import sys


def solve(data: str) -> str:
    lines = data.split("\n")
    n = int(lines[0])
    subs = []
    for i in range(1, n + 1):
        t, team, prob, v = lines[i].split()
        subs.append((int(t), i, team, prob, v))
    subs.sort()
    teams = {}  # team -> problem -> [wa count, ok time or None]
    probs = {}  # problem -> [solvers, tried, first]
    for t, _, team, prob, v in subs:
        tp = teams.setdefault(team, {})
        pr = probs.setdefault(prob, [0, 0, "-"])
        if v == "CE":
            continue
        st = tp.get(prob)
        if st is None:
            st = tp[prob] = [0, None]
            pr[1] += 1
        if st[1] is not None:
            continue
        if v == "WA":
            st[0] += 1
        else:
            st[1] = t
            if pr[0] == 0:
                pr[2] = team
            pr[0] += 1
    rows = []
    for team, tp in teams.items():
        solved = [s for s in tp.values() if s[1] is not None]
        pen = sum(s[1] + 20 * s[0] for s in solved)
        last = max((s[1] for s in solved), default=0)
        rows.append((-len(solved), pen, last, team))
    rows.sort()
    out = []
    rank = 0
    prev = None
    for i, (ns, pen, last, team) in enumerate(rows, 1):
        if (ns, pen, last) != prev:
            rank = i
            prev = (ns, pen, last)
        det = []
        for p, (wa, ok) in sorted(teams[team].items()):
            det.append(f"{p}:-{wa}" if ok is None else f"{p}:+{wa or ''}")
        out.append(f"{rank} {team} {-ns} {pen} {','.join(det) or '-'}")
    out.append("==")
    for p in sorted(probs):
        s, tr, f = probs[p]
        out.append(f"{p} {s} {tr} {f}")
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    sys.stdout.write(solve(sys.stdin.read()))
