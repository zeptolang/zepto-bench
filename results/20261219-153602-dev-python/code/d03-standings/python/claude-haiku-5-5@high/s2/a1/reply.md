```python
import sys


def main():
    data = sys.stdin.read().split()
    if not data:
        n = 0
    else:
        n = int(data[0])
    subs = []
    idx = 1
    for i in range(n):
        t = int(data[idx])
        team = data[idx + 1]
        p = data[idx + 2]
        v = data[idx + 3]
        idx += 4
        subs.append((t, i, team, p, v))
    subs.sort()

    teams = {}
    problems = {}

    for t, _, team, p, v in subs:
        T = teams.get(team)
        if T is None:
            T = {'solved': 0, 'pen': 0, 'last': 0, 'pr': {}}
            teams[team] = T
        P = problems.get(p)
        if P is None:
            P = {'solvers': 0, 'tried': set(), 'first': None}
            problems[p] = P
        if v == 'CE':
            continue
        s = T['pr'].get(p)
        if s is None:
            s = [0, False]
            T['pr'][p] = s
        if s[1]:
            continue
        P['tried'].add(team)
        if v == 'WA':
            s[0] += 1
        else:  # OK
            s[1] = True
            T['solved'] += 1
            T['pen'] += t + 20 * s[0]
            if t > T['last']:
                T['last'] = t
            P['solvers'] += 1
            if P['first'] is None:
                P['first'] = team

    order = sorted(teams.keys(),
                   key=lambda name: (-teams[name]['solved'],
                                     teams[name]['pen'],
                                     teams[name]['last'],
                                     name))

    out = []
    prev_key = None
    prev_rank = 0
    for i, name in enumerate(order):
        T = teams[name]
        key = (T['solved'], T['pen'], T['last'])
        if key == prev_key:
            rank = prev_rank
        else:
            rank = i + 1
        prev_key = key
        prev_rank = rank

        parts = []
        for p in sorted(T['pr'].keys()):
            wa, solved = T['pr'][p]
            if solved:
                if wa == 0:
                    parts.append(p + ":+")
                else:
                    parts.append(p + ":+" + str(wa))
            else:
                parts.append(p + ":-" + str(wa))
        details = ",".join(parts) if parts else "-"
        out.append("%d %s %d %d %s" % (rank, name, T['solved'], T['pen'], details))

    out.append("==")
    for p in sorted(problems.keys()):
        P = problems[p]
        first = P['first'] if P['first'] is not None else "-"
        out.append("%s %d %d %s" % (p, P['solvers'], len(P['tried']), first))

    sys.stdout.write("\n".join(out) + ("\n" if out else ""))


main()
```