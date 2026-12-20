```zepto
class Cell:
    wa: int = 0
    solved: bool = False
    attempted: bool = False
    time: int = 0

class Stat:
    name: str
    solved: int = 0
    penalty: int = 0
    last: int = 0
    parts: list[tuple[str, str]] = []

def main():
    lines = read_lines()
    if len(lines) == 0:
        return
    n = int(lines[0].strip())
    subs: list[tuple[int, str, str, str]] = []
    for i in range(1, n + 1):
        p = lines[i].split()
        subs.append((int(p[0]), p[1], p[2], p[3]))
    subs = sorted(subs, key=lambda s: s[0])

    team_set: set[str] = set()
    probs: set[str] = set()
    cells: dict[tuple[str, str], Cell] = {}
    first_solver: dict[str, str] = {}

    for t, team, prob, v in subs:
        team_set.add(team)
        probs.add(prob)
        key = (team, prob)
        if key not in cells:
            cells[key] = Cell()
        c = cells[key]
        if v == "CE":
            continue
        if c.solved:
            continue
        c.attempted = True
        if v == "WA":
            c.wa += 1
        else:
            c.solved = True
            c.time = t
            if prob not in first_solver:
                first_solver[prob] = team

    stats: dict[str, Stat] = {}
    for name in team_set:
        stats[name] = Stat(name)

    solvers: dict[str, int] = {}
    tried: dict[str, int] = {}

    for key, c in cells.items():
        team, prob = key
        if not c.attempted:
            continue
        st = stats[team]
        tried[prob] = tried.get(prob, 0) + 1
        text = ""
        if c.solved:
            st.solved += 1
            st.penalty += c.time + 20 * c.wa
            if c.time > st.last:
                st.last = c.time
            solvers[prob] = solvers.get(prob, 0) + 1
            if c.wa == 0:
                text = prob + ":+"
            else:
                text = prob + ":+" + str(c.wa)
        else:
            text = prob + ":-" + str(c.wa)
        st.parts.append((prob, text))

    order = sorted(stats.values(), key=lambda st: (-st.solved, st.penalty, st.last, st.name))

    rank = 0
    ps = -1
    pp = -1
    pl = -1
    for i in range(len(order)):
        st = order[i]
        if st.solved != ps or st.penalty != pp or st.last != pl:
            rank = i + 1
            ps = st.solved
            pp = st.penalty
            pl = st.last
        st.parts.sort(key=lambda p: p[0])
        if len(st.parts) == 0:
            det = "-"
        else:
            det = ",".join([p[1] for p in st.parts])
        print(f"{rank} {st.name} {st.solved} {st.penalty} {det}")

    print("==")
    plist = sorted(probs)
    for p in plist:
        sv = solvers.get(p, 0)
        tr = tried.get(p, 0)
        fs = first_solver.get(p, "-")
        print(f"{p} {sv} {tr} {fs}")

main()
```