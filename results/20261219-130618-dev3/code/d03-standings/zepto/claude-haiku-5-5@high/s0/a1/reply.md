```zepto
struct Sub { time: int, team: str, prob: str, verdict: str }

struct Cell { wa: int = 0, solved: bool = false, attempted: bool = false, pen: int = 0 }

struct Team {
    name: str
    solved: int = 0
    pen: int = 0
    last: int = 0
    probs: {str: Cell} = {}
}

struct Prob { name: str, solvers: int = 0, tried: int = 0, first: str = "-" }

fn main() {
    let lines = read_lines()
    let n = int(lines[0].strip())
    let subs: [Sub] = []
    for i in range(1, n + 1) {
        let p = lines[i].split()
        subs.append(Sub(int(p[0]), p[1], p[2], p[3]))
    }
    # stable sort by time keeps input order for equal times
    subs.sort(key=s => s.time)

    let teams: {str: Team} = {}
    let gprobs: {str: Prob} = {}

    for s in subs {
        if s.team not in teams {
            teams[s.team] = Team(s.team)
        }
        let t = teams[s.team]
        if s.prob not in gprobs {
            gprobs[s.prob] = Prob(s.prob)
        }
        let pr = gprobs[s.prob]
        if s.prob not in t.probs {
            t.probs[s.prob] = Cell()
        }
        let c = t.probs[s.prob]
        if s.verdict == "CE" {
            continue
        }
        if c.solved {
            continue
        }
        if not c.attempted {
            c.attempted = true
            pr.tried += 1
        }
        if s.verdict == "WA" {
            c.wa += 1
        } else {
            c.solved = true
            c.pen = s.time + 20 * c.wa
            t.solved += 1
            t.pen += c.pen
            t.last = s.time
            pr.solvers += 1
            if pr.first == "-" {
                pr.first = s.team
            }
        }
    }

    let tl: [Team] = []
    for t in teams.values() {
        tl.append(t)
    }
    tl.sort(key=t => (-t.solved, t.pen, t.last, t.name))

    let rank = 0
    for i in range(len(tl)) {
        let t = tl[i]
        if i == 0 or tl[i - 1].solved != t.solved or tl[i - 1].pen != t.pen or tl[i - 1].last != t.last {
            rank = i + 1
        }
        let names: [str] = []
        for k in t.probs.keys() {
            if t.probs[k].attempted {
                names.append(k)
            }
        }
        names.sort()
        let parts: [str] = []
        for k in names {
            let c = t.probs[k]
            if c.solved {
                if c.wa == 0 {
                    parts.append(k + ":+")
                } else {
                    parts.append(f"{k}:+{c.wa}")
                }
            } else {
                parts.append(f"{k}:-{c.wa}")
            }
        }
        let det = "-" if len(parts) == 0 else ",".join(parts)
        print(f"{rank} {t.name} {t.solved} {t.pen} {det}")
    }

    print("==")

    let pn: [str] = []
    for k in gprobs.keys() {
        pn.append(k)
    }
    pn.sort()
    for k in pn {
        let pr = gprobs[k]
        print(f"{pr.name} {pr.solvers} {pr.tried} {pr.first}")
    }
}
```