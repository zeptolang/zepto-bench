```zepto
# Contest standings: process submissions in judging order, then print
# the team standings and the per-problem summary.

struct Sub { time: int, idx: int, team: str, prob: str, verdict: str }

fn main() {
    let lines = read_lines()
    let n = int(lines[0].strip())
    let subs: [Sub] = []
    for i in range(n) {
        let parts = lines[i + 1].strip().split(" ")
        subs.append(Sub(int(parts[0]), i, parts[1], parts[2], parts[3]))
    }
    subs.sort(key=s => (s.time, s.idx))

    let teams: [str] = []
    let tsolved: {str: int} = {}
    let tpen: {str: int} = {}
    let tlast: {str: int} = {}
    let teamProbs: {str: [str]} = {}
    let probs: [str] = []
    let pSolvers: {str: int} = {}
    let pTried: {str: int} = {}
    let pFirst: {str: str} = {}
    let wa: {str: int} = {}
    let tried: {str} = set()
    let solved: {str} = set()

    for s in subs {
        let t = s.team
        let p = s.prob
        let key = t + " " + p
        if t not in tsolved {
            teams.append(t)
            tsolved[t] = 0
            tpen[t] = 0
            tlast[t] = 0
            teamProbs[t] = []
        }
        if p not in pSolvers {
            probs.append(p)
            pSolvers[p] = 0
            pTried[p] = 0
            pFirst[p] = "-"
        }
        if key in solved { continue }
        if s.verdict == "CE" { continue }
        if key not in tried {
            tried.add(key)
            teamProbs[t].append(p)
            pTried[p] = pTried[p] + 1
        }
        if s.verdict == "WA" {
            wa[key] = wa.get(key, 0) + 1
        } else {
            solved.add(key)
            let w = wa.get(key, 0)
            tpen[t] = tpen[t] + s.time + 20 * w
            tsolved[t] = tsolved[t] + 1
            tlast[t] = s.time
            pSolvers[p] = pSolvers[p] + 1
            if pFirst[p] == "-" { pFirst[p] = t }
        }
    }

    teams.sort(key=t => (-tsolved[t], tpen[t], tlast[t], t))

    let prevS = -1
    let prevP = -1
    let prevL = -1
    let prevRank = 0
    for i, t in enumerate(teams) {
        let rank = i + 1
        if i > 0 and tsolved[t] == prevS and tpen[t] == prevP and tlast[t] == prevL {
            rank = prevRank
        }
        prevS = tsolved[t]
        prevP = tpen[t]
        prevL = tlast[t]
        prevRank = rank

        let ps = sorted(teamProbs[t])
        let parts: [str] = []
        for p in ps {
            let key = t + " " + p
            if key in solved {
                let w = wa.get(key, 0)
                if w == 0 {
                    parts.append(p + ":+")
                } else {
                    parts.append(f"{p}:+{w}")
                }
            } else {
                let w = wa.get(key, 0)
                parts.append(f"{p}:-{w}")
            }
        }
        let details = "-"
        if len(parts) > 0 {
            details = ",".join(parts)
        }
        print(f"{rank} {t} {tsolved[t]} {tpen[t]} {details}")
    }
    print("==")
    for p in sorted(probs) {
        print(f"{p} {pSolvers[p]} {pTried[p]} {pFirst[p]}")
    }
}
```