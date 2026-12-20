```zepto
struct PInfo { solvers: int = 0, tried: int = 0, first: str = "-" }
struct Att { wa: int = 0, solved: bool = false, pen: int = 0 }
struct TR { name: str, solved: int, pen: int, last: int, det: str }

fn main() {
    let lines = read_lines()
    if len(lines) == 0 {
        return
    }
    let n = int(lines[0].strip())
    let subs: [(int, str, str, str)] = []
    for i in range(n) {
        let parts = lines[i + 1].split()
        subs.append((int(parts[0]), parts[1], parts[2], parts[3]))
    }
    # stable sort by time keeps input order for equal times
    subs.sort(key=s => s[0])

    let probs: {str: PInfo} = {}
    let prob_order: [str] = []
    let tsolved: {str: int} = {}
    let tpen: {str: int} = {}
    let tlast: {str: int} = {}
    let team_order: [str] = []
    let att: {(str, str): Att} = {}

    for s in subs {
        let tm, t, p, v = s
        if t not in tlast {
            tlast[t] = 0
            tsolved[t] = 0
            tpen[t] = 0
            team_order.append(t)
        }
        if p not in probs {
            probs[p] = PInfo(0, 0, "-")
            prob_order.append(p)
        }
        if v == "CE" {
            continue
        }
        let pi = probs[p]
        let key = (t, p)
        if key not in att {
            att[key] = Att(0, false, 0)
            pi.tried += 1
        }
        let a = att[key]
        if a.solved {
            continue
        }
        if v == "WA" {
            a.wa += 1
            continue
        }
        a.solved = true
        a.pen = tm + 20 * a.wa
        tsolved[t] = tsolved[t] + 1
        tpen[t] = tpen[t] + a.pen
        tlast[t] = tm
        pi.solvers += 1
        if pi.solvers == 1 {
            pi.first = t
        }
    }

    let ps = sorted(prob_order)
    let recs: [TR] = []
    for t in team_order {
        let parts: [str] = []
        for p in ps {
            let key = (t, p)
            if key in att {
                let a = att[key]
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
        }
        let det = "-"
        if len(parts) > 0 {
            det = ",".join(parts)
        }
        recs.append(TR(t, tsolved[t], tpen[t], tlast[t], det))
    }

    recs.sort(key=r => (-r.solved, r.pen, r.last, r.name))
    let rank = 0
    for i in range(len(recs)) {
        let r = recs[i]
        if i == 0 or recs[i - 1].solved != r.solved or recs[i - 1].pen != r.pen or recs[i - 1].last != r.last {
            rank = i + 1
        }
        print(f"{rank} {r.name} {r.solved} {r.pen} {r.det}")
    }

    print("==")
    for p in ps {
        let pi = probs[p]
        print(f"{p} {pi.solvers} {pi.tried} {pi.first}")
    }
}
```