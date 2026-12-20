```zepto
fn main() {
    let lines = read_lines()
    let n = int(lines[0].strip())
    let subs: [(int, str, str, str)] = []
    for i in range(n) {
        let parts = lines[i + 1].split()
        subs.append((int(parts[0]), parts[1], parts[2], parts[3]))
    }
    # stable sort by judged time
    let ordered = sorted(subs, key=s => s.0)

    let teams: {str: bool} = {}
    let problems: {str: bool} = {}
    let tsolved: {str: int} = {}
    let tpen: {str: int} = {}
    let tlast: {str: int} = {}
    let wa: {str: int} = {}
    let attempted: {str: bool} = {}
    let solvedkeys: {str: bool} = {}
    let tprobs: {str: [str]} = {}
    let psolvers: {str: int} = {}
    let ptried: {str: int} = {}
    let pfirst: {str: str} = {}

    for sub in ordered {
        let t = sub.0
        let team = sub.1
        let prob = sub.2
        let verdict = sub.3
        teams[team] = true
        problems[prob] = true
        if verdict == "CE" {
            continue
        }
        let key = team + " " + prob
        if key in solvedkeys {
            continue
        }
        if key not in attempted {
            attempted[key] = true
            if team not in tprobs {
                tprobs[team] = []
            }
            let pl = tprobs[team]
            pl.append(prob)
            ptried[prob] = ptried.get(prob, 0) + 1
        }
        if verdict == "WA" {
            wa[key] = wa.get(key, 0) + 1
        } else {
            solvedkeys[key] = true
            let w = wa.get(key, 0)
            tsolved[team] = tsolved.get(team, 0) + 1
            tpen[team] = tpen.get(team, 0) + t + 20 * w
            tlast[team] = t
            psolvers[prob] = psolvers.get(prob, 0) + 1
            if prob not in pfirst {
                pfirst[prob] = team
            }
        }
    }

    let names = sorted(teams.keys(), key=nm => (-tsolved.get(nm, 0), tpen.get(nm, 0), tlast.get(nm, 0), nm))

    let rank = 0
    let prev = (-1, -1, -1)
    for i in range(len(names)) {
        let nm = names[i]
        let s = tsolved.get(nm, 0)
        let p = tpen.get(nm, 0)
        let l = tlast.get(nm, 0)
        let cur = (s, p, l)
        if cur != prev {
            rank = i + 1
            prev = cur
        }
        let parts: [str] = []
        let pl = sorted(tprobs.get(nm, []))
        for pr in pl {
            let key = nm + " " + pr
            let w = wa.get(key, 0)
            if key in solvedkeys {
                if w == 0 {
                    parts.append(pr + ":+")
                } else {
                    parts.append(pr + ":+" + str(w))
                }
            } else {
                parts.append(pr + ":-" + str(w))
            }
        }
        let det = "-"
        if len(parts) > 0 {
            det = ",".join(parts)
        }
        print(f"{rank} {nm} {s} {p} {det}")
    }
    print("==")
    for pr in sorted(problems.keys()) {
        let sv = psolvers.get(pr, 0)
        let tr = ptried.get(pr, 0)
        let fst = pfirst.get(pr, "-")
        print(f"{pr} {sv} {tr} {fst}")
    }
}
```