```zepto
struct Sub { t: int, team: str, prob: str, verdict: str }

struct Team { name: str, solved: int = 0, penalty: int = 0, last: int = 0 }

struct Prob { solvers: int = 0, tried: int = 0, first_team: str = "-" }

struct Cell { wa: int = 0, attempted: bool = false, solved: bool = false }

fn same_standing(a: Team, b: Team) -> bool {
    return a.solved == b.solved and a.penalty == b.penalty and a.last == b.last
}

fn main() {
    let lines = read_lines()
    let n = int(lines[0].strip())
    let subs: [Sub] = []
    for i in range(1, n + 1) {
        let parts = lines[i].split()
        subs.append(Sub(int(parts[0]), parts[1], parts[2], parts[3]))
    }
    subs.sort(key=s => s.t)

    let teams: {str: Team} = {}
    let team_list: [Team] = []
    let probs: {str: Prob} = {}
    let cells: {(str, str): Cell} = {}

    for s in subs {
        if s.team not in teams {
            let nt = Team(s.team)
            teams[s.team] = nt
            team_list.append(nt)
        }
        if s.prob not in probs {
            probs[s.prob] = Prob()
        }
        if s.verdict == "CE" {
            continue
        }
        let team = teams[s.team]
        let pr = probs[s.prob]
        let ck = (s.team, s.prob)
        if ck not in cells {
            cells[ck] = Cell()
        }
        let c = cells[ck]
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
            team.solved += 1
            team.penalty += s.t + 20 * c.wa
            team.last = s.t
            if pr.solvers == 0 {
                pr.first_team = s.team
            }
            pr.solvers += 1
        }
    }

    let order = sorted(team_list, key=t => (-t.solved, t.penalty, t.last, t.name))
    let pnames = sorted(probs.keys())
    let out: [str] = []
    let rank = 0
    for i in range(len(order)) {
        let t = order[i]
        if i == 0 or not same_standing(order[i - 1], t) {
            rank = i + 1
        }
        let parts: [str] = []
        for p in pnames {
            let ck = (t.name, p)
            if ck in cells {
                let c = cells[ck]
                if c.attempted {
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
            }
        }
        let details = if len(parts) == 0 { "-" } else { ",".join(parts) }
        out.append(f"{rank} {t.name} {t.solved} {t.penalty} {details}")
    }
    out.append("==")
    for p in pnames {
        let pr = probs[p]
        out.append(f"{p} {pr.solvers} {pr.tried} {pr.first_team}")
    }
    print("\n".join(out))
}
```