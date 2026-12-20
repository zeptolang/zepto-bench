```python
import sys


def main():
    data = sys.stdin.read().split()
    n = int(data[0]) if data else 0
    subs = []
    idx = 1
    for i in range(n):
        t = int(data[idx])
        team = data[idx + 1]
        prob = data[idx + 2]
        v = data[idx + 3]
        idx += 4
        subs.append((t, i, team, prob, v))
    subs.sort()

    teams = {}
    all_probs = set()
    solvers = {}
    tried = {}
    first = {}

    for t, _, team, prob, v in subs:
        if team not in teams:
            teams[team] = {'s': 0, 'p': 0, 'l': 0, 'pr': {}}
        all_probs.add(prob)
        if v == 'CE':
            continue
        st = teams[team]
        tp = st['pr'].get(prob)
        if tp is None:
            tp = [False, 0]  # solved, wa count
            st['pr'][prob] = tp
        tried.setdefault(prob, set()).add(team)
        if tp[0]:
            continue
        if v == 'WA':
            tp[1] += 1
        elif v == 'OK':
            tp[0] = True
            st['s'] += 1
            st['p'] += t + 20 * tp[1]
            if t > st['l']:
                st['l'] = t
            solvers[prob] = solvers.get(prob, 0) + 1
            if prob not in first:
                first[prob] = team

    order = sorted(teams.keys(),
                   key=lambda name: (-teams[name]['s'], teams[name]['p'],
                                     teams[name]['l'], name))

    out = []
    prev_key = None
    rank = 0
    for i, name in enumerate(order):
        st = teams[name]
        key = (-st['s'], st['p'], st['l'])
        if key != prev_key:
            rank = i + 1
            prev_key = key
        parts = []
        for prob in sorted(st['pr'].keys()):
            solved, wa = st['pr'][prob]
            if solved:
                if wa == 0:
                    parts.append(prob + ":+")
                else:
                    parts.append(prob + ":+" + str(wa))
            else:
                parts.append(prob + ":-" + str(wa))
        details = ",".join(parts) if parts else "-"
        out.append("%d %s %d %d %s" % (rank, name, st['s'], st['p'], details))

    out.append("==")
    for prob in sorted(all_probs):
        sv = solvers.get(prob, 0)
        tr = len(tried.get(prob, ()))
        fi = first.get(prob, "-")
        out.append("%s %d %d %s" % (prob, sv, tr, fi))

    sys.stdout.write("\n".join(out) + ("\n" if out else ""))


main()
```