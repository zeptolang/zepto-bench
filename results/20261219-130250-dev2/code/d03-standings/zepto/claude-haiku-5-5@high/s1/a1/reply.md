```zepto
struct Pr { wa: int = 0, solved: bool = false }
struct Team { name: str, solved: int = 0, pen: int = 0, last: int = 0, probs: {str: Pr} = {} }
struct PS { solvers: int = 0, tried: int = 0, first: str = "-" }

fn main() {
    let data = read_all().split()
    let n = int(data[0])
    let subs: [(int, str, str, str)] = []
    let idx = 1
    for _ in range(n) {
        subs.append((int(data[idx]), data[idx + 1], data[idx + 2], data[idx + 3]))
        idx += 4
    }
    # stable sort by time keeps input order for equal times
    let order = sorted(subs, key=x => x.0)
    let teams: {str: Team} = {}
    let probs: {str: PS} = {}
    for s in order {
        let t = s.0
        let team = s.1
        let prob = s.2
        let v = s.3
        if team not in teams {
            teams[team] = Team(name=team)
        }
        if prob not in probs {
            probs[prob] = PS()
        }
        let tm = teams[team]
        if v == "CE" {
            continue
        }
        if prob not in tm.probs {
            tm.probs[prob] = Pr()
            let ps0 = probs[prob]
            ps0.tried += 1
        }
        let pr = tm.probs[prob]
        if pr.solved {
            continue
        }
        if v == "WA" {
            pr.wa += 1
        } else {
            pr.solved = true
            tm.solved += 1
            tm.pen += t + 20 * pr.wa
            tm.last = t
            let ps = probs[prob]
            ps.solvers += 1
            if ps.solvers == 1 {
                ps.first = team
            }
        }
    }

    let order2 = sorted(teams.values(), key=x => (-x.solved, x.pen, x.last, x.name))
    let rank = 0
    let pk = (-1, -1, -1)
    for i, tm in enumerate(order2) {
        let k = (tm.solved, tm.pen, tm.last)
        if k != pk {
            rank = i + 1
            pk = k
        }
        let names = sorted(tm.probs.keys())
        let parts: [str] = []
        for p in names {
            let pr = tm.probs[p]
            if pr.solved {
                if pr.wa == 0 {
                    parts.append(f"{p}:+")
                } else {
                    parts.append(f"{p}:+{pr.wa}")
                }
            } else {
                parts.append(f"{p}:-{pr.wa}")
            }
        }
        let det = "-"
        if len(parts) > 0 {
            det = ",".join(parts)
        }
        print(f"{rank} {tm.name} {tm.solved} {tm.pen} {det}")
    }

    print("==")
    let pn = sorted(probs.keys())
    for p in pn {
        let ps = probs[p]
        print(f"{p} {ps.solvers} {ps.tried} {ps.first}")
    }
}
```