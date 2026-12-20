```zepto
struct Rec { wa: int = 0, solved: bool = false, stime: int = 0 }

struct Row { name: str, nsolved: int, penalty: int, last: int, details: str }

fn main() {
    let lines = read_lines()
    let n = int(lines[0].strip())
    let subs: [(int, str, str, str)] = []
    for i in range(1, n + 1) {
        let parts = lines[i].strip().split()
        subs.append((int(parts[0]), parts[1], parts[2], parts[3]))
    }
    # stable sort by time keeps input order for equal times
    let ss = sorted(subs, key=s => s.0)
    let recs: {(str, str): Rec} = {}
    let teams: {str} = set()
    let probs: {str} = set()
    let firstt: {str: str} = {}
    for s in ss {
        let tm, team, prob, verdict = s
        teams.add(team)
        probs.add(prob)
        if verdict == "CE" { continue }
        let key = (team, prob)
        if key not in recs { recs[key] = Rec() }
        let rc = recs[key]
        if rc.solved { continue }
        if verdict == "WA" {
            rc.wa += 1
        } else {
            rc.solved = true
            rc.stime = tm
            if prob not in firstt { firstt[prob] = team }
        }
    }

    let psorted = sorted(probs)
    let rows: [Row] = []
    for t in teams {
        let nsolved = 0
        let pen = 0
        let last = 0
        let parts: [str] = []
        for p in psorted {
            let key = (t, p)
            if key in recs {
                let r = recs[key]
                if r.solved {
                    nsolved += 1
                    pen += r.stime + 20 * r.wa
                    if r.stime > last { last = r.stime }
                    if r.wa == 0 {
                        parts.append(p + ":+")
                    } else {
                        parts.append(p + ":+" + str(r.wa))
                    }
                } else {
                    parts.append(p + ":-" + str(r.wa))
                }
            }
        }
        let det = "-"
        if len(parts) > 0 { det = ",".join(parts) }
        rows.append(Row(t, nsolved, pen, last, det))
    }

    let ordered = sorted(rows, key=r => (-r.nsolved, r.penalty, r.last, r.name))
    let rank = 0
    let idx = 0
    let pn = -1
    let pp = -1
    let pl = -1
    for r in ordered {
        idx += 1
        if r.nsolved != pn or r.penalty != pp or r.last != pl {
            rank = idx
            pn = r.nsolved
            pp = r.penalty
            pl = r.last
        }
        print(f"{rank} {r.name} {r.nsolved} {r.penalty} {r.details}")
    }

    print("==")
    let solv: {str: int} = {}
    let tried: {str: int} = {}
    for k, r in recs.items() {
        let p = k.1
        tried[p] = tried.get(p, 0) + 1
        if r.solved { solv[p] = solv.get(p, 0) + 1 }
    }
    for p in psorted {
        let sv = solv.get(p, 0)
        let tr = tried.get(p, 0)
        let fs = firstt.get(p, "-")
        print(f"{p} {sv} {tr} {fs}")
    }
}
```