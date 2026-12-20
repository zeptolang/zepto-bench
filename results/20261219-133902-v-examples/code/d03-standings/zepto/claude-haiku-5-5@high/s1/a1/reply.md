```zepto
# Contest standings: penalty scoring over a time-ordered submission log.
struct Sub { time: int, idx: int, team: str, prob: str, verdict: str }

struct Team { name: str, solved: int, pen: int, last: int, details: str }

fn main() {
    let toks = read_all().split()
    let n = int(toks[0])
    let subs: [Sub] = []
    for i in range(n) {
        let b = 1 + 4 * i
        subs.append(Sub(int(toks[b]), i, toks[b + 1], toks[b + 2], toks[b + 3]))
    }
    subs.sort(key=s => (s.time, s.idx))

    let teamProbs: {str: [str]} = {}
    let teamList: [str] = []
    let probSeen: {str} = set()
    let probList: [str] = []
    let cnt: {str: int} = {}
    let solT: {str: int} = {}
    let att: {str} = set()
    let tried: {str: int} = {}
    let solvers: {str: int} = {}
    let firstTeam: {str: str} = {}

    for s in subs {
        if s.prob not in probSeen {
            probSeen.add(s.prob)
            probList.append(s.prob)
        }
        if s.team not in teamProbs {
            teamProbs[s.team] = []
            teamList.append(s.team)
        }
        if s.verdict == "CE" { continue }
        let key = s.team + " " + s.prob
        if key in solT { continue }
        if key not in att {
            att.add(key)
            teamProbs[s.team].append(s.prob)
            tried[s.prob] = tried.get(s.prob, 0) + 1
            cnt[key] = 0
        }
        if s.verdict == "WA" {
            cnt[key] += 1
        } else if s.verdict == "OK" {
            solT[key] = s.time
            solvers[s.prob] = solvers.get(s.prob, 0) + 1
            if s.prob not in firstTeam {
                firstTeam[s.prob] = s.team
            }
        }
    }

    let teams: [Team] = []
    for name in teamList {
        let probs = teamProbs[name]
        probs.sort()
        let solved = 0
        let pen = 0
        let last = 0
        let parts: [str] = []
        for p in probs {
            let key = name + " " + p
            if key in solT {
                solved += 1
                pen += solT[key] + 20 * cnt[key]
                if solT[key] > last { last = solT[key] }
                if cnt[key] > 0 {
                    parts.append(p + ":+" + str(cnt[key]))
                } else {
                    parts.append(p + ":+")
                }
            } else {
                parts.append(p + ":-" + str(cnt[key]))
            }
        }
        let details = ",".join(parts) if len(parts) > 0 else "-"
        teams.append(Team(name, solved, pen, last, details))
    }

    teams.sort(key=t => (-t.solved, t.pen, t.last, t.name))

    let rank = 1
    for i, t in enumerate(teams) {
        if i > 0 {
            let pv = teams[i - 1]
            if pv.solved != t.solved or pv.pen != t.pen or pv.last != t.last {
                rank = i + 1
            }
        }
        print(f"{rank} {t.name} {t.solved} {t.pen} {t.details}")
    }

    print("==")
    probList.sort()
    for p in probList {
        let sv = solvers.get(p, 0)
        let tr = tried.get(p, 0)
        let first = firstTeam.get(p, "-")
        print(f"{p} {sv} {tr} {first}")
    }
}
```