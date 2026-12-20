```zepto
class Cell:
    team: str
    prob: str
    wa: int = 0
    solved: bool = False

class Team:
    name: str
    solved: int = 0
    pen: int = 0
    last: int = 0

class Prob:
    name: str
    solvers: int = 0
    tried: int = 0
    first: str = "-"

def main():
    lines = read_lines()
    n = int(lines[0].strip())
    subs: list[tuple[int, int, str, str, str]] = []
    for i in range(n):
        parts = lines[i + 1].strip().split(" ")
        tm0 = int(parts[0])
        subs.append((tm0 * 30000 + i, tm0, parts[1], parts[2], parts[3]))
    subs.sort(key=lambda e: e[0])

    teams: dict[str, Team] = {}
    tlist: list[Team] = []
    probs: dict[str, Prob] = {}
    plist: list[Prob] = []
    cells: dict[str, Cell] = {}
    clist: list[Cell] = []
    det: dict[str, list[str]] = {}

    for sb in subs:
        time = sb[1]
        tname = sb[2]
        pname = sb[3]
        verdict = sb[4]
        if tname not in teams:
            nt = Team(tname)
            teams[tname] = nt
            tlist.append(nt)
            det[tname] = []
        if pname not in probs:
            np = Prob(pname)
            probs[pname] = np
            plist.append(np)
        if verdict == "CE":
            continue
        pr = probs[pname]
        tm = teams[tname]
        ckey = tname + " " + pname
        if ckey not in cells:
            nc = Cell(tname, pname)
            cells[ckey] = nc
            clist.append(nc)
            pr.tried += 1
        cl = cells[ckey]
        if cl.solved:
            continue
        if verdict == "WA":
            cl.wa += 1
        else:
            cl.solved = True
            tm.solved += 1
            tm.pen += time + 20 * cl.wa
            tm.last = time
            pr.solvers += 1
            if pr.solvers == 1:
                pr.first = tname

    clist.sort(key=lambda e: e.prob)
    for cl in clist:
        if cl.solved:
            if cl.wa == 0:
                dstr = cl.prob + ":+"
            else:
                dstr = cl.prob + ":+" + str(cl.wa)
        else:
            dstr = cl.prob + ":-" + str(cl.wa)
        det[cl.team].append(dstr)

    tlist.sort(key=lambda e: (-e.solved, e.pen, e.last, e.name))
    rank = 0
    for i in range(len(tlist)):
        tm = tlist[i]
        if i == 0:
            rank = 1
        else:
            pv = tlist[i - 1]
            if pv.solved != tm.solved or pv.pen != tm.pen or pv.last != tm.last:
                rank = i + 1
        ds = det[tm.name]
        if len(ds) > 0:
            dtext = ",".join(ds)
        else:
            dtext = "-"
        print(f"{rank} {tm.name} {tm.solved} {tm.pen} {dtext}")

    print("==")
    plist.sort(key=lambda e: e.name)
    for p in plist:
        print(f"{p.name} {p.solvers} {p.tried} {p.first}")

main()
```