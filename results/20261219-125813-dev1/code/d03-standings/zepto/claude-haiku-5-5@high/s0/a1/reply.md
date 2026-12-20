```zepto
struct Cell { wa: int = 0, solved: bool = false, stime: int = 0 }

fn main() {
    let lines = read_lines()
    let n = int(lines[0].strip())
    let subs: [(int, str, str, str)] = []
    for i in range(n) {
        let p = lines[i + 1].split()
        subs.append((int(p[0]), p[1], p[2], p[3]))
    }

    let teams: {str} = set()
    let probs: {str} = set()
    let cells: {(str, str): Cell} = {}
    let first: {str: str} = {}

    for sub in sorted(subs, key=x => x.0) {
        let team = sub.1
        let prob = sub.2
        let verdict = sub.3
        teams.add(team)
        probs.add(prob)
        let key = (team, prob)
        if key not in cells {
            cells[key] = Cell()
        }
        let c = cells[key]
        if verdict == "CE" {
            continue
        }
        if c.solved {
            continue
        }
        if verdict == "WA" {
            c.wa += 1
        } else {
            c.solved = true
            c.stime = sub.0
            if prob not in first {
                first[prob] = team
            }
        }
    }

    let keys = sorted(cells.keys())
    let solved: {str: int} = {}
    let pen: {str: int} = {}
    let last: {str: int} = {}
    let parts: {str: [str]} = {}
    let solvers: {str: int} = {}
    let tried: {str: int} = {}

    for t in teams {
        parts[t] = []
        solved[t] = 0
        pen[t] = 0
        last[t] = 0
    }

    for k in keys {
        let team = k.0
        let prob = k.1
        let c = cells[k]
        if c.wa > 0 or c.solved {
            tried[prob] = tried.get(prob, 0) + 1
            let d = ""
            if c.solved {
                if c.wa == 0 {
                    d = prob + ":+"
                } else {
                    d = f"{prob}:+{c.wa}"
                }
            } else {
                d = f"{prob}:-{c.wa}"
            }
            parts[team].append(d)
        }
        if c.solved {
            solved[team] += 1
            pen[team] += c.stime + 20 * c.wa
            last[team] = max(last[team], c.stime)
            solvers[prob] = solvers.get(prob, 0) + 1
        }
    }

    let rows: [(int, int, int, str)] = []
    for t in teams {
        rows.append((-solved[t], pen[t], last[t], t))
    }
    rows = sorted(rows)

    let rank = 0
    for i in range(len(rows)) {
        let r = rows[i]
        if i == 0 or rows[i - 1].0 != r.0 or rows[i - 1].1 != r.1 or rows[i - 1].2 != r.2 {
            rank = i + 1
        }
        let d = parts[r.3]
        let det = if len(d) > 0 { ",".join(d) } else { "-" }
        let cnt = -r.0
        print(f"{rank} {r.3} {cnt} {r.1} {det}")
    }

    print("==")

    for p in sorted(probs) {
        let sc = solvers.get(p, 0)
        let tc = tried.get(p, 0)
        let fs = first.get(p, "-")
        print(f"{p} {sc} {tc} {fs}")
    }
}
```