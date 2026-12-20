```zepto
# Contest standings: rank teams by solved count, penalty, last solve time, then name.

struct Sub { t: int, team: str, prob: str, verdict: str }

struct Cell {
    team: str
    prob: str
    wa: int = 0
    solved: bool = false
    tried: bool = false
    pen: int = 0
    solvetime: int = 0
}

struct Stat {
    name: str
    solved: int = 0
    pen: int = 0
    last: int = 0
    cells: [Cell] = []
}

fn main() {
    let lines = read_lines()
    if len(lines) == 0 { return }
    let n = int(lines[0].strip())

    let subs: [Sub] = []
    for line in lines[1:1 + n] {
        let p = line.split()
        subs.append(Sub(int(p[0]), p[1], p[2], p[3]))
    }

    # stable sort keeps input order for equal times
    let order = sorted(subs, key=s => s.t)

    let cells: {str: Cell} = {}
    let teams: {str} = set()
    let probs: {str} = set()
    let firstOf: {str: str} = {}

    for s in order {
        teams.add(s.team)
        probs.add(s.prob)
        let c = cells.setdefault(s.team + " " + s.prob, Cell(s.team, s.prob))
        if s.verdict == "CE" { continue }
        if c.solved { continue }
        c.tried = true
        if s.verdict == "WA" {
            c.wa += 1
        } else {
            c.solved = true
            c.solvetime = s.t
            c.pen = s.t + 20 * c.wa
            if s.prob not in firstOf {
                firstOf[s.prob] = s.team
            }
        }
    }

    let stats: {str: Stat} = {}
    for name in teams {
        stats[name] = Stat(name)
    }
    for c in cells.values() {
        let st = stats[c.team]
        if c.tried { st.cells.append(c) }
        if c.solved {
            st.solved += 1
            st.pen += c.pen
            st.last = max(st.last, c.solvetime)
        }
    }

    let rows = stats.values()
    rows.sort(key=r => (-r.solved, r.pen, r.last, r.name))

    let rank = 0
    for i, r in enumerate(rows) {
        if i == 0 or (r.solved, r.pen, r.last) != (rows[i - 1].solved, rows[i - 1].pen, rows[i - 1].last) {
            rank = i + 1
        }
        let cs = sorted(r.cells, key=c => c.prob)
        let parts: [str] = []
        for c in cs {
            if c.solved {
                if c.wa == 0 {
                    parts.append(c.prob + ":+")
                } else {
                    parts.append(c.prob + ":+" + str(c.wa))
                }
            } else {
                parts.append(c.prob + ":-" + str(c.wa))
            }
        }
        let det = "-" if len(parts) == 0 else ",".join(parts)
        print(rank, r.name, r.solved, r.pen, det)
    }

    print("==")

    let psolv: {str: int} = {}
    let ptry: {str: int} = {}
    for c in cells.values() {
        if c.tried { ptry[c.prob] = ptry.get(c.prob, 0) + 1 }
        if c.solved { psolv[c.prob] = psolv.get(c.prob, 0) + 1 }
    }
    for p in sorted(probs) {
        print(p, psolv.get(p, 0), ptry.get(p, 0), firstOf.get(p, "-"))
    }
}
```