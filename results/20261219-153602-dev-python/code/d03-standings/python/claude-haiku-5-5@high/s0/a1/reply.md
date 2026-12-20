```python
import sys


def main():
    data = sys.stdin.read().split()
    if not data:
        return
    n = int(data[0])
    events = []
    idx = 1
    for i in range(n):
        t = int(data[idx])
        team = data[idx + 1]
        prob = data[idx + 2]
        verdict = data[idx + 3]
        idx += 4
        events.append((t, i, team, prob, verdict))
    events.sort(key=lambda e: (e[0], e[1]))

    teams = {}
    probs = {}

    for t, _, team, prob, v in events:
        if team not in teams:
            teams[team] = {'solved': 0, 'pen': 0, 'last': 0, 'probs': {}}
        if prob not in probs:
            probs[prob] = {'solvers': 0, 'tried': set(), 'first': None}
        if v == 'CE':
            continue
        tm = teams[team]
        pr = probs[prob]
        st = tm['probs'].get(prob)
        if st is None:
            st = {'solved': False, 'time': 0, 'wa': 0, 'attempted': False}
            tm['probs'][prob] = st
        if st['solved']:
            continue
        st['attempted'] = True
        pr['tried'].add(team)
        if v == 'WA':
            st['wa'] += 1
        else:
            # OK
            st['solved'] = True
            st['time'] = t
            tm['solved'] += 1
            tm['pen'] += t + 20 * st['wa']
            if t > tm['last']:
                tm['last'] = t
            pr['solvers'] += 1
            if pr['first'] is None:
                pr['first'] = team

    order = sorted(
        teams.keys(),
        key=lambda name: (-teams[name]['solved'], teams[name]['pen'], teams[name]['last'], name)
    )

    out = []
    prev_key = None
    prev_rank = 0
    for i, name in enumerate(order):
        tm = teams[name]
        key3 = (-tm['solved'], tm['pen'], tm['last'])
        if i > 0 and key3 == prev_key:
            rank = prev_rank
        else:
            rank = i + 1
        prev_key = key3
        prev_rank = rank

        parts = []
        for pname in sorted(tm['probs'].keys()):
            st = tm['probs'][pname]
            if not st['attempted']:
                continue
            if st['solved']:
                if st['wa'] > 0:
                    parts.append(f"{pname}:+{st['wa']}")
                else:
                    parts.append(f"{pname}:+")
            else:
                parts.append(f"{pname}:-{st['wa']}")
        details = ",".join(parts) if parts else "-"
        out.append(f"{rank} {name} {tm['solved']} {tm['pen']} {details}")

    out.append("==")
    for pname in sorted(probs.keys()):
        pr = probs[pname]
        first = pr['first'] if pr['first'] is not None else "-"
        out.append(f"{pname} {pr['solvers']} {len(pr['tried'])} {first}")

    sys.stdout.write("\n".join(out) + "\n")


if __name__ == "__main__":
    main()
```