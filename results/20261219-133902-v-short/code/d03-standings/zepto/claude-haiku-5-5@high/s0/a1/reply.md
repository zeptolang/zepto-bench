```zepto
# Contest standings: replay submissions in judging order and print the standings.

struct Sub { t: int, idx: int, team: str, prob: str, verdict: str }

struct PS {
    team: str
    prob: str
    att: int = 0
    wa: int = 0
    solved: bool = false
    pen: int = 0
    solvetime: int = 0
}

struct Row { name: str, solved: int, pen: int, last: int, det: str }

fn main() {
    let lines = read_lines()
    let n = int(lines[0].strip())
    let subs: [Sub] = []
    for i in range(n) {
        let parts = lines[i + 1].strip().split(" ")
        subs.append(Sub(int(parts[0]), i, parts[1], parts[2], parts[3]))
    }
    subs.sort(key=s => (s.t, s.idx))

    let ps: {str: PS} = {}
    let teamps: {str: [PS]} = {}
    let teamnames: [str] = []
    let probsolved: {str: int} = {}
    let probtried: {str: int} = {}
    let probfirst: {str: str} = {}
    let probnames: [str] = []

    for s in subs {
        if not (s.team in teamps) {
            teamps[s.team] = []
            teamnames.append(s.team)
        }
        if not (s.prob in probsolved) {
            probsolved[s.prob] = 0
            probtried[s.prob] = 0
            probfirst[s.prob] = "-"
            probnames.append(s.prob)
        }
        let key = s.team + " " + s.prob
        if not (key in ps) {
            ps[key] = PS(s.team, s.prob)
            teamps[s.team].append(ps[key])
        }
        let p = ps[key]
        if s.verdict != "CE" and not p.solved {
            if p.att == 0 {
                probtried[s.prob] += 1
            }
            p.att += 1
            if s.verdict == "WA" {
                p.wa += 1
            } else {
                p.solved = true
                p.pen = s.t + 20 * p.wa
                p.solvetime = s.t
                if probsolved[s.prob] == 0 {
                    probfirst[s.prob] = s.team
                }
                probsolved[s.prob] += 1
            }
        }
    }

    let rows: [Row] = []
    for name in teamnames {
        let solved = 0
        let pen = 0
        let last = 0
        let plist = teamps[name]
        for p in plist {
            if p.solved {
                solved += 1
                pen += p.pen
                if p.solvetime > last {
                    last = p.solvetime
                }
            }
        }
        plist.sort(key=p => p.prob)
        let parts: [str] = []
        for p in plist {
            if p.att > 0 {
                if p.solved {
                    if p.wa == 0 {
                        parts.append(p.prob + ":+")
                    } else {
                        parts.append(f"{p.prob}:+{p.wa}")
                    }
                } else {
                    parts.append(f"{p.prob}:-{p.wa}")
                }
            }
        }
        let det = "-" if len(parts) == 0 else ",".join(parts)
        rows.append(Row(name, solved, pen, last, det))
    }

    rows.sort(key=r => (-r.solved, r.pen, r.last, r.name))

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
        print(f"{rank} {r.name} {r.solved} {r.pen} {r.det}")
    }

    print("==")
    probnames.sort(key=p => p)
    for p in probnames {
        print(f"{p} {probsolved[p]} {probtried[p]} {probfirst[p]}")
    }
}
```