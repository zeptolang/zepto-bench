```zepto
struct Sub { t: int, team: str, prob: str, v: str }
struct Cell { wa: int = 0, solved: bool = false, att: bool = false }
struct TeamS { solved: int = 0, pen: int = 0, last: int = 0, probs: [str] = [] }
struct PStat { solvers: int = 0, tried: int = 0, first: str = "-" }

fn main() {
    let lines = read_lines()
    let n = int(lines[0].strip())
    let subs: [Sub] = []
    for i in range(1, n + 1) {
        let p = lines[i].split()
        subs.append(Sub(int(p[0]), p[1], p[2], p[3]))
    }
    subs.sort(key=s => s.t)

    let teams: {str: TeamS} = {}
    let cells: {str: Cell} = {}
    let pstats: {str: PStat} = {}

    for s in subs {
        if s.team not in teams {
            teams[s.team] = TeamS()
        }
        if s.prob not in pstats {
            pstats[s.prob] = PStat()
        }
        let key = s.team + " " + s.prob
        if key not in cells {
            cells[key] = Cell()
        }
        if s.v == "CE" {
            continue
        }
        let c = cells[key]
        if c.solved {
            continue
        }
        let tm = teams[s.team]
        let ps = pstats[s.prob]
        if not c.att {
            c.att = true
            tm.probs.append(s.prob)
            ps.tried += 1
        }
        if s.v == "WA" {
            c.wa += 1
        } else {
            c.solved = true
            tm.solved += 1
            tm.pen += s.t + 20 * c.wa
            tm.last = s.t
            ps.solvers += 1
            if ps.first == "-" {
                ps.first = s.team
            }
        }
    }

    let names = sorted(teams.keys())
    names.sort(key=nm => (-teams[nm].solved, teams[nm].pen, teams[nm].last, nm))

    let prev_s = -1
    let prev_p = -1
    let prev_l = -1
    let prev_rank = 0
    for i, nm in enumerate(names) {
        let tm = teams[nm]
        let rank = i + 1
        if tm.solved == prev_s and tm.pen == prev_p and tm.last == prev_l {
            rank = prev_rank
        }
        prev_s = tm.solved
        prev_p = tm.pen
        prev_l = tm.last
        prev_rank = rank

        let ps = sorted(tm.probs)
        let parts: [str] = []
        for p in ps {
            let c = cells[nm + " " + p]
            if c.solved {
                if c.wa == 0 {
                    parts.append(p + ":+")
                } else {
                    parts.append(f"{p}:+{c.wa}")
                }
            } else {
                parts.append(f"{p}:-{c.wa}")
            }
        }
        let det = "-"
        if len(parts) > 0 {
            det = ",".join(parts)
        }
        print(f"{rank} {nm} {tm.solved} {tm.pen} {det}")
    }

    print("==")
    for p in sorted(pstats.keys()) {
        let ps = pstats[p]
        print(f"{p} {ps.solvers} {ps.tried} {ps.first}")
    }
}
```