```zepto
struct Team {
    name: str
    solved: int = 0
    pen: int = 0
    last: int = 0
    probs: [str] = []
}

struct Prob {
    name: str
    solvers: int = 0
    tried: int = 0
    first: str = ""
}

struct Att {
    wa: int = 0
    solved: bool = false
}

fn main() {
    let lines = read_lines()
    let n = int(lines[0].strip())
    let tm: [int] = []
    let tn: [str] = []
    let pr: [str] = []
    let vd: [str] = []
    for i in range(n) {
        let f = lines[i + 1].strip().split(" ")
        tm.append(int(f[0]))
        tn.append(f[1])
        pr.append(f[2])
        vd.append(f[3])
    }
    # stable judging order: by time, then input position
    let order: [int] = []
    for i in range(n) {
        order.append(tm[i] * 40000 + i)
    }
    order.sort(key=k => k)

    let teams: {str: Team} = {}
    let ts: [Team] = []
    let probs: {str: Prob} = {}
    let pl: [Prob] = []
    let atts: {str: Att} = {}

    for k in order {
        let i = k % 40000
        let t = tm[i]
        let who = tn[i]
        let p = pr[i]
        let v = vd[i]
        if who not in teams {
            let nt = Team(who)
            teams[who] = nt
            ts.append(nt)
        }
        if p not in probs {
            let np = Prob(p)
            probs[p] = np
            pl.append(np)
        }
        if v != "CE" {
            let team = teams[who]
            let pb = probs[p]
            let key = who + " " + p
            if key not in atts {
                atts[key] = Att()
                pb.tried += 1
                team.probs.append(p)
            }
            let a = atts[key]
            if a.solved == false {
                if v == "WA" {
                    a.wa += 1
                } else {
                    a.solved = true
                    let pen = t + 20 * a.wa
                    team.solved += 1
                    team.pen += pen
                    team.last = t
                    pb.solvers += 1
                    if pb.first == "" {
                        pb.first = who
                    }
                }
            }
        }
    }

    ts.sort(key=x => (-x.solved, x.pen, x.last, x.name))

    let rank = 0
    for j in range(len(ts)) {
        let x = ts[j]
        let same = false
        if j > 0 {
            let y = ts[j - 1]
            if y.solved == x.solved and y.pen == x.pen and y.last == x.last {
                same = true
            }
        }
        if same == false {
            rank = j + 1
        }
        let ps = x.probs
        ps.sort(key=q => q)
        let parts: [str] = []
        for p in ps {
            let a = atts[x.name + " " + p]
            if a.solved {
                if a.wa == 0 {
                    parts.append(p + ":+")
                } else {
                    parts.append(f"{p}:+{a.wa}")
                }
            } else {
                parts.append(f"{p}:-{a.wa}")
            }
        }
        let details = "-"
        if len(parts) > 0 {
            details = ",".join(parts)
        }
        print(f"{rank} {x.name} {x.solved} {x.pen} {details}")
    }

    print("==")
    pl.sort(key=x => x.name)
    for pb in pl {
        let fst = "-"
        if pb.first != "" {
            fst = pb.first
        }
        print(f"{pb.name} {pb.solvers} {pb.tried} {fst}")
    }
}
```