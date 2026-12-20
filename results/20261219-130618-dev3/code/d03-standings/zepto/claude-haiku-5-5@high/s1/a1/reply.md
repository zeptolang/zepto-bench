```zepto
struct Cell {
    wa: int = 0
    att: bool = false
    solved: bool = false
    stime: int = 0
}

struct Row {
    team: str
    solved: int
    pen: int
    last: int
    details: str
}

fn main() {
    let lines = read_lines()
    let n = int(lines[0].strip())
    let subs: [(int, str, str, str)] = []
    for i in range(1, n + 1) {
        let p = lines[i].strip().split(" ")
        subs.append((int(p[0]), p[1], p[2], p[3]))
    }
    subs.sort(key=s => s[0])

    let cells: {(str, str): Cell} = {}
    let teamProbs: {str: [str]} = {}
    let teams: [str] = []
    let teamSeen: {str: bool} = {}
    let solvers: {str: int} = {}
    let tried: {str: int} = {}
    let first: {str: str} = {}
    let probs: [str] = []

    for s in subs {
        let t0, team, prob, verdict = s
        if team not in teamSeen {
            teamSeen[team] = true
            teams.append(team)
        }
        if prob not in tried {
            tried[prob] = 0
            solvers[prob] = 0
            first[prob] = "-"
            probs.append(prob)
        }
        if verdict == "CE" { continue }
        let key = (team, prob)
        if key not in cells { cells[key] = Cell(0, false, false, 0) }
        let c = cells[key]
        if c.solved { continue }
        if not c.att {
            c.att = true
            tried[prob] = tried[prob] + 1
            if team not in teamProbs { teamProbs[team] = [] }
            teamProbs[team].append(prob)
        }
        if verdict == "WA" {
            c.wa = c.wa + 1
        } else {
            c.solved = true
            c.stime = t0
            solvers[prob] = solvers[prob] + 1
            if first[prob] == "-" { first[prob] = team }
        }
    }

    let rows: [Row] = []
    for team in teams {
        let ns = 0
        let pen = 0
        let last = 0
        let parts: [str] = []
        if team in teamProbs {
            let ps = teamProbs[team]
            ps.sort()
            for p in ps {
                let c = cells[(team, p)]
                if c.solved {
                    ns = ns + 1
                    pen = pen + c.stime + 20 * c.wa
                    if c.stime > last { last = c.stime }
                    if c.wa == 0 {
                        parts.append(p + ":+")
                    } else {
                        parts.append(p + ":+" + str(c.wa))
                    }
                } else {
                    parts.append(p + ":-" + str(c.wa))
                }
            }
        }
        let det = "-"
        if len(parts) > 0 { det = ",".join(parts) }
        rows.append(Row(team, ns, pen, last, det))
    }

    rows.sort(key=r => (-r.solved, r.pen, r.last, r.team))

    let out: [str] = []
    let rank = 0
    for i in range(len(rows)) {
        let r = rows[i]
        if i == 0 {
            rank = 1
        } else {
            let q = rows[i - 1]
            if q.solved != r.solved or q.pen != r.pen or q.last != r.last {
                rank = i + 1
            }
        }
        out.append(f"{rank} {r.team} {r.solved} {r.pen} {r.details}")
    }

    out.append("==")
    probs.sort()
    for p in probs {
        let sv = solvers[p]
        let tr = tried[p]
        let fs = first[p]
        out.append(f"{p} {sv} {tr} {fs}")
    }
    print("\n".join(out))
}
```