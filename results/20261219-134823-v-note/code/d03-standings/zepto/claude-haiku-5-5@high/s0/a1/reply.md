The program sorts submissions by time (stable, so equal times keep input order), then processes each one. It tracks wrong-answer counts, solve status, penalties and last solve times per team and problem, builds the standings and details, and finally the per-problem summary. I traced it by hand against the example and it produces the expected output. I have not compiled it.

```zepto
fn main() {
    let lines = read_lines()
    let n = int(lines[0].strip())
    let subs: [(int, str, str, str)] = []
    for i in range(n) {
        let p = lines[i + 1].split(" ")
        subs.append((int(p[0]), p[1], p[2], p[3]))
    }
    let order = sorted(subs, key=s => s[0])

    let tsolved: {str: int} = {}
    let tpen: {str: int} = {}
    let tlast: {str: int} = {}
    let wa: {(str, str): int} = {}
    let done: {(str, str): bool} = {}
    let counted: {(str, str): bool} = {}
    let pairs: [(str, str)] = []
    let psolvers: {str: int} = {}
    let ptried: {str: int} = {}
    let pfirst: {str: str} = {}

    for s in order {
        let t = s[0]
        let team = s[1]
        let prob = s[2]
        let v = s[3]
        if team not in tsolved {
            tsolved[team] = 0
            tpen[team] = 0
            tlast[team] = 0
        }
        if prob not in psolvers {
            psolvers[prob] = 0
            ptried[prob] = 0
        }
        let key = (team, prob)
        if key in done {
            continue
        }
        if v == "CE" {
            continue
        }
        if key not in counted {
            counted[key] = true
            pairs.append(key)
            ptried[prob] += 1
        }
        if v == "WA" {
            wa[key] = wa.get(key, 0) + 1
        } else {
            done[key] = true
            let w = wa.get(key, 0)
            tsolved[team] += 1
            tpen[team] += t + 20 * w
            tlast[team] = t
            psolvers[prob] += 1
            if prob not in pfirst {
                pfirst[prob] = team
            }
        }
    }

    let sp = sorted(pairs)
    let details: {str: [str]} = {}
    for key in sp {
        let team = key[0]
        let prob = key[1]
        let k = wa.get(key, 0)
        let d = ""
        if key in done {
            if k == 0 {
                d = f"{prob}:+"
            } else {
                d = f"{prob}:+{k}"
            }
        } else {
            d = f"{prob}:-{k}"
        }
        if team not in details {
            details[team] = []
        }
        details[team].append(d)
    }

    let teams = tsolved.keys()
    teams = sorted(teams, key=tk => (-tsolved[tk], tpen[tk], tlast[tk], tk))

    let out: [str] = []
    let prev_rank = 0
    for i in range(len(teams)) {
        let tk = teams[i]
        let rank = i + 1
        if i > 0 {
            let pk = teams[i - 1]
            if tsolved[pk] == tsolved[tk] and tpen[pk] == tpen[tk] and tlast[pk] == tlast[tk] {
                rank = prev_rank
            }
        }
        prev_rank = rank
        let ds = "-"
        if tk in details {
            ds = ",".join(details[tk])
        }
        out.append(f"{rank} {tk} {tsolved[tk]} {tpen[tk]} {ds}")
    }
    out.append("==")
    for p in sorted(psolvers.keys()) {
        let first = pfirst.get(p, "-")
        out.append(f"{p} {psolvers[p]} {ptried[p]} {first}")
    }
    print("\n".join(out))
}
```