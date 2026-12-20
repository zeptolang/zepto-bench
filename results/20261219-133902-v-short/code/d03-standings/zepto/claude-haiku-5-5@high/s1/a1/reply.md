```zepto
struct Sub {
    time: int
    idx: int
    team: str
    prob: str
    verdict: str
}

struct Cell {
    wa: int = 0
    solved: bool = false
    tried: bool = false
}

struct TeamStat {
    name: str
    solved: int = 0
    penalty: int = 0
    last: int = 0
    plist: [str] = []
}

struct ProbStat {
    name: str
    solvers: int = 0
    tried: int = 0
    first: str = "-"
}

fn main() {
    let lines = read_lines()
    let n = int(lines[0].strip())
    let subs: [Sub] = []
    for i in range(n) {
        let parts = lines[i + 1].strip().split(" ")
        subs.append(Sub(int(parts[0]), i, parts[1], parts[2], parts[3]))
    }
    subs.sort(key=s => (s.time, s.idx))
    let tstats: {str: TeamStat} = {}
    let team_order: [str] = []
    let pstats: {str: ProbStat} = {}
    let prob_order: [str] = []
    let cells: {(str, str): Cell} = {}
    for s in subs {
        if s.team not in tstats {
            tstats[s.team] = TeamStat(s.team)
            team_order.append(s.team)
        }
        if s.prob not in pstats {
            pstats[s.prob] = ProbStat(s.prob)
            prob_order.append(s.prob)
        }
        let ts = tstats[s.team]
        let ps = pstats[s.prob]
        let key = (s.team, s.prob)
        if key not in cells {
            cells[key] = Cell()
        }
        let c = cells[key]
        if s.verdict != "CE" and not c.solved {
            if not c.tried {
                c.tried = true
                ts.plist.append(s.prob)
                ps.tried += 1
            }
            if s.verdict == "WA" {
                c.wa += 1
            } else {
                c.solved = true
                ts.solved += 1
                ts.penalty += s.time + 20 * c.wa
                ts.last = s.time
                if ps.solvers == 0 {
                    ps.first = s.team
                }
                ps.solvers += 1
            }
        }
    }

    let tl: [TeamStat] = [tstats[nm] for nm in team_order]
    tl.sort(key=t => (-t.solved, t.penalty, t.last, t.name))
    let rank = 0
    for i in range(len(tl)) {
        let t = tl[i]
        let same = false
        if i > 0 {
            let pv = tl[i - 1]
            same = pv.solved == t.solved and pv.penalty == t.penalty and pv.last == t.last
        }
        if not same {
            rank = i + 1
        }
        t.plist.sort(key=p => p)
        let parts: [str] = []
        for p in t.plist {
            let c = cells[(t.name, p)]
            if c.solved {
                if c.wa == 0 {
                    parts.append(f"{p}:+")
                } else {
                    parts.append(f"{p}:+{c.wa}")
                }
            } else {
                parts.append(f"{p}:-{c.wa}")
            }
        }
        let det = "-"
        if len(parts) > 0 {
            det = ",".join(parts)
        }
        print(rank, t.name, t.solved, t.penalty, det)
    }
    print("==")
    prob_order.sort(key=p => p)
    for nm in prob_order {
        let ps = pstats[nm]
        print(ps.name, ps.solvers, ps.tried, ps.first)
    }
}
```