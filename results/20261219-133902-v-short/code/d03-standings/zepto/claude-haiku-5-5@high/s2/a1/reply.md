```zepto
struct Cell { wa: int = 0, done: bool = false }
struct Team { name: str, nsolved: int = 0, penalty: int = 0, lasttime: int = 0, plist: [str] = [] }
struct Prob { solvers: int = 0, tried: int = 0, firstteam: str = "" }

fn details(tm: Team, cmap: {str: Cell}) -> str {
    let ps = tm.plist
    ps.sort()
    let parts: [str] = []
    for p in ps {
        let c = cmap[tm.name + " " + p]
        if c.done {
            if c.wa == 0 {
                parts.append(p + ":+")
            } else {
                parts.append(f"{p}:+{c.wa}")
            }
        } else {
            parts.append(f"{p}:-{c.wa}")
        }
    }
    if len(parts) == 0 {
        return "-"
    }
    return ",".join(parts)
}

fn main() {
    let lines = read_lines()
    let n = int(lines[0].strip())
    let subs: [(int, str, str, str)] = []
    for i in range(n) {
        let fields = lines[i + 1].strip().split(" ")
        subs.append((int(fields[0]) * 100000 + i, fields[1], fields[2], fields[3]))
    }
    subs.sort(key=s => s[0])

    let tmap: {str: Team} = {}
    let tnames: [str] = []
    let pmap: {str: Prob} = {}
    let pnames: [str] = []
    let cmap: {str: Cell} = {}

    for s in subs {
        let t = s[1]
        let p = s[2]
        let v = s[3]
        if t not in tmap {
            tmap[t] = Team(t)
            tnames.append(t)
        }
        if p not in pmap {
            pmap[p] = Prob()
            pnames.append(p)
        }
        if v == "CE" {
            continue
        }
        let tm = tmap[t]
        let pr = pmap[p]
        let key = t + " " + p
        if key not in cmap {
            cmap[key] = Cell()
            tm.plist.append(p)
            pr.tried += 1
        }
        let c = cmap[key]
        if c.done {
            continue
        }
        if v == "WA" {
            c.wa += 1
        } else {
            let tt = s[0] // 100000
            c.done = true
            tm.nsolved += 1
            tm.penalty += tt + 20 * c.wa
            tm.lasttime = tt
            pr.solvers += 1
            if pr.solvers == 1 {
                pr.firstteam = t
            }
        }
    }

    let order = tnames
    order.sort(key=t => (-tmap[t].nsolved, tmap[t].penalty, tmap[t].lasttime, t))

    let rank = 1
    for i, t in enumerate(order) {
        let tm = tmap[t]
        if i > 0 {
            let pv = tmap[order[i - 1]]
            if pv.nsolved != tm.nsolved or pv.penalty != tm.penalty or pv.lasttime != tm.lasttime {
                rank = i + 1
            }
        }
        print(f"{rank} {t} {tm.nsolved} {tm.penalty} {details(tm, cmap)}")
    }
    print("==")
    pnames.sort()
    for p in pnames {
        let pr = pmap[p]
        let fst = "-"
        if pr.solvers > 0 {
            fst = pr.firstteam
        }
        print(f"{p} {pr.solvers} {pr.tried} {fst}")
    }
}
```