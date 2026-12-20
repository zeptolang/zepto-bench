```zepto
class Cell:
    counted: bool = False
    solved: bool = False
    wrong: int = 0
    pen: int = 0

class Team:
    name: str
    solved: int = 0
    penalty: int = 0
    last: int = 0
    cells: dict[str, Cell] = {}

class Prob:
    solvers: int = 0
    tried: int = 0
    first: str = ""

def main():
    data = read_all().split()
    n = int(data[0])
    subs: list[tuple[int, int, str, str, str]] = []
    for i in range(n):
        subs.append((int(data[1 + 4 * i]), i, data[2 + 4 * i], data[3 + 4 * i], data[4 + 4 * i]))
    subs.sort(key=lambda s: (s[0], s[1]))

    teams: dict[str, Team] = {}
    probs: dict[str, Prob] = {}
    for s in subs:
        t = s[0]
        tn = s[2]
        pn = s[3]
        v = s[4]
        if tn not in teams:
            teams[tn] = Team(tn)
        if pn not in probs:
            probs[pn] = Prob()
        if v == "CE":
            continue
        team = teams[tn]
        prob = probs[pn]
        if pn not in team.cells:
            team.cells[pn] = Cell()
        cell = team.cells[pn]
        if cell.solved:
            continue
        if not cell.counted:
            cell.counted = True
            prob.tried += 1
        if v == "WA":
            cell.wrong += 1
        else:
            cell.solved = True
            cell.pen = t + 20 * cell.wrong
            team.solved += 1
            team.penalty += cell.pen
            team.last = t
            prob.solvers += 1
            if prob.first == "":
                prob.first = tn

    tlist: list[Team] = []
    for k in teams:
        tlist.append(teams[k])
    tlist.sort(key=lambda x: (-x.solved, x.penalty, x.last, x.name))

    rank: int = 0
    for i in range(len(tlist)):
        team = tlist[i]
        if i > 0 and team.solved == tlist[i - 1].solved and team.penalty == tlist[i - 1].penalty and team.last == tlist[i - 1].last:
            rank = rank
        else:
            rank = i + 1
        names: list[str] = []
        for k in team.cells:
            names.append(k)
        names.sort()
        parts: list[str] = []
        for k in names:
            c = team.cells[k]
            if c.solved:
                if c.wrong == 0:
                    parts.append(k + ":+")
                else:
                    parts.append(f"{k}:+{c.wrong}")
            elif c.counted:
                parts.append(f"{k}:-{c.wrong}")
        det = "-"
        if len(parts) > 0:
            det = ",".join(parts)
        print(f"{rank} {team.name} {team.solved} {team.penalty} {det}")

    print("==")
    pnames: list[str] = []
    for k in probs:
        pnames.append(k)
    pnames.sort()
    for k in pnames:
        p = probs[k]
        first = "-"
        if p.first != "":
            first = p.first
        print(f"{k} {p.solvers} {p.tried} {first}")

main()
```