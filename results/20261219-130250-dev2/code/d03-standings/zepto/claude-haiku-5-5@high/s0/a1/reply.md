```zepto
# Contest standings: process submissions in judged order, then rank teams and problems.

struct Sub { time: int, team: str, prob: str, verdict: str }

struct PS { wa: int = 0, solved: bool = false }

struct Team {
    name: str,
    solved: int = 0,
    penalty: int = 0,
    last: int = 0,
    probs: {str: PS} = {}
}

fn main() {
    let lines = read_lines()
    let n = int(lines[0].strip())
    let subs: [Sub] = []
    for i in range(n) {
        let parts = lines[i + 1].split()
        subs.append(Sub(int(parts[0]), parts[1], parts[2], parts[3]))
    }

    # Stable sort by time keeps input order for equal times.
    let ordered = sorted(subs, key=s => s.time)

    let teams: {str: Team} = {}
    let probs: {str: bool} = {}
    let firstOk: {str: str} = {}

    for s in ordered {
        if s.team not in teams {
            teams[s.team] = Team(s.team)
        }
        probs[s.prob] = true
        if s.verdict == "CE" {
            continue
        }
        let tm = teams[s.team]
        if s.prob not in tm.probs {
            tm.probs[s.prob] = PS()
        }
        let ps = tm.probs[s.prob]
        if ps.solved {
            continue
        }
        if s.verdict == "WA" {
            ps.wa += 1
        } else {
            ps.solved = true
            tm.solved += 1
            tm.penalty += s.time + 20 * ps.wa
            if s.time > tm.last {
                tm.last = s.time
            }
            if s.prob not in firstOk {
                firstOk[s.prob] = s.team
            }
        }
    }

    let order = sorted(teams.values(), key=t => (-t.solved, t.penalty, t.last, t.name))

    let rank = 1
    for i in range(len(order)) {
        let t = order[i]
        if i > 0 {
            let pr = order[i - 1]
            if t.solved != pr.solved or t.penalty != pr.penalty or t.last != pr.last {
                rank = i + 1
            }
        }
        let det: [str] = []
        for pn in sorted(t.probs.keys()) {
            let ps = t.probs[pn]
            if ps.solved {
                if ps.wa == 0 {
                    det.append(pn + ":+")
                } else {
                    det.append(pn + ":+" + str(ps.wa))
                }
            } else {
                det.append(pn + ":-" + str(ps.wa))
            }
        }
        let ds = "-"
        if len(det) > 0 {
            ds = ",".join(det)
        }
        print(rank, t.name, t.solved, t.penalty, ds)
    }

    print("==")

    for pn in sorted(probs.keys()) {
        let solvers = 0
        let tried = 0
        for tm in teams.values() {
            if pn in tm.probs {
                let ps = tm.probs[pn]
                if ps.solved {
                    solvers += 1
                }
                tried += 1
            }
        }
        let first = firstOk.get(pn, "-")
        print(pn, solvers, tried, first)
    }
}
```