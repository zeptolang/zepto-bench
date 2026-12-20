The program reads the log, sorts submissions by time (the sort is stable, so equal times keep input order), and tracks per-team and per-problem state in maps keyed by `(team, problem)`. It then builds the standings with the tie-breaks and shared ranks from the spec, and prints the problem summary. I traced it by hand against the example and it reproduces the expected output. I have not compiled it.

```zepto
struct Row { name: str, solved: int, pen: int, last: int, details: str }

fn main() {
    let lines = read_lines()
    let n = int(lines[0].strip())
    let subs: [(int, str, str, str)] = []
    for i in range(n) {
        let p = lines[i + 1].split()
        subs.append((int(p[0]), p[1], p[2], p[3]))
    }
    let order = sorted(subs, key=s => s.0)

    let wa: {(str, str): int} = {}
    let solvedPen: {(str, str): int} = {}
    let solvedTime: {(str, str): int} = {}
    let attempted: {(str, str)} = set()
    let teams: {str} = set()
    let probs: {str} = set()
    let firstTeam: {str: str} = {}
    let probSolvers: {str: int} = {}
    let probTried: {str: int} = {}

    for s in order {
        let t = s.0
        let tm = s.1
        let pr = s.2
        let v = s.3
        teams.add(tm)
        probs.add(pr)
        if v == "CE" { continue }
        let key = (tm, pr)
        if key in solvedPen { continue }
        if key not in attempted {
            attempted.add(key)
            probTried[pr] = probTried.get(pr, 0) + 1
        }
        if v == "WA" {
            wa[key] = wa.get(key, 0) + 1
        } else {
            solvedPen[key] = t + 20 * wa.get(key, 0)
            solvedTime[key] = t
            if pr not in firstTeam { firstTeam[pr] = tm }
            probSolvers[pr] = probSolvers.get(pr, 0) + 1
        }
    }

    let sprobs = sorted(list(probs))
    let rows: [Row] = []
    for tm in teams {
        let solved = 0
        let pen = 0
        let last = 0
        let parts: [str] = []
        for pr in sprobs {
            let key = (tm, pr)
            if key in solvedPen {
                solved += 1
                pen += solvedPen[key]
                if solvedTime[key] > last { last = solvedTime[key] }
                let k = wa.get(key, 0)
                let suf = if k > 0 { str(k) } else { "" }
                parts.append(pr + ":+" + suf)
            } else if key in attempted {
                parts.append(pr + ":-" + str(wa.get(key, 0)))
            }
        }
        let det = if len(parts) == 0 { "-" } else { ",".join(parts) }
        rows.append(Row(name=tm, solved=solved, pen=pen, last=last, details=det))
    }

    let srt = sorted(rows, key=r => (-r.solved, r.pen, r.last, r.name))
    let rank = 0
    let i = 0
    let ps = -1
    let pp = -1
    let pl = -1
    for r in srt {
        i += 1
        if r.solved != ps or r.pen != pp or r.last != pl {
            rank = i
            ps = r.solved
            pp = r.pen
            pl = r.last
        }
        print(str(rank) + " " + r.name + " " + str(r.solved) + " " + str(r.pen) + " " + r.details)
    }
    print("==")
    for pr in sprobs {
        let tried = probTried.get(pr, 0)
        let sv = probSolvers.get(pr, 0)
        print(pr + " " + str(sv) + " " + str(tried) + " " + firstTeam.get(pr, "-"))
    }
}
```