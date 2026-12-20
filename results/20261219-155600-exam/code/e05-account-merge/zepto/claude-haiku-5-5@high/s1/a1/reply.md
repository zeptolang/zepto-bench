```zepto
fn find(p: [int], x: int) -> int {
    let y = x
    while p[y] != y {
        p[y] = p[p[y]]
        y = p[y]
    }
    return y
}

fn fmt_recs(rs: [int]) -> str {
    let parts: [str] = []
    let i = 0
    while i < len(rs) {
        let j = i
        while j + 1 < len(rs) and rs[j + 1] == rs[j] + 1 {
            j += 1
        }
        if j - i >= 2 {
            parts.append(str(rs[i] + 1) + "-" + str(rs[j] + 1))
        } else {
            for k in range(i, j + 1) {
                parts.append(str(rs[k] + 1))
            }
        }
        i = j + 1
    }
    return ",".join(parts)
}

fn main() {
    let lines = read_lines()
    let n = int(lines[0].strip())
    let parent: [int] = []
    let names: [str] = []
    let addrs: [[(str, str)]] = []
    for i in range(n) {
        let line = lines[i + 1].strip()
        let c = line.find(":")
        names.append(line[0:c].strip())
        let rest = line[c + 1:].strip()
        let lst: [(str, str)] = []
        if rest != "" {
            for part in rest.split(",") {
                let e = part.strip()
                if e == "" {
                    continue
                }
                let at = e.find("@")
                let loc = e[0:at].lower()
                let domain = e[at + 1:].lower()
                let p = loc.find("+")
                if p >= 0 {
                    loc = loc[0:p]
                }
                if domain == "mail.example" {
                    loc = loc.replace(".", "")
                }
                lst.append((domain, loc))
            }
        }
        addrs.append(lst)
        parent.append(i)
    }

    let seen: {(str, str): int} = {}
    for i in range(n) {
        for a in addrs[i] {
            if a in seen {
                let ra = find(parent, i)
                let rb = find(parent, seen[a])
                if ra != rb {
                    parent[ra] = rb
                }
            } else {
                seen[a] = i
            }
        }
    }

    let gid: {int: int} = {}
    let grecs: [[int]] = []
    for i in range(n) {
        let r = find(parent, i)
        if r not in gid {
            gid[r] = len(grecs)
            grecs.append([])
        }
        grecs[gid[r]].append(i)
    }

    let order: [(int, int, int)] = []
    for g in range(len(grecs)) {
        order.append((-len(grecs[g]), grecs[g][0], g))
    }
    order.sort()

    let out: [str] = []
    for t in order {
        let g = t[2]
        let recs = grecs[g]
        let counts: {str: int} = {}
        let aset: {(str, str)} = set()
        for i in recs {
            counts[names[i]] = counts.get(names[i], 0) + 1
            for a in addrs[i] {
                aset.add(a)
            }
        }
        let bestName = ""
        let bestC = -1
        for nm, c in counts.items() {
            let better = c > bestC
            if c == bestC {
                if len(nm) > len(bestName) {
                    better = true
                } else if len(nm) == len(bestName) and nm < bestName {
                    better = true
                }
            }
            if better {
                bestName = nm
                bestC = c
            }
        }
        let alist: [(str, str)] = []
        for a in aset {
            alist.append(a)
        }
        alist.sort()
        let parts: [str] = []
        for a in alist {
            parts.append(a[1] + "@" + a[0])
        }
        let rs = fmt_recs(recs)
        out.append(f"{bestName} [{rs}]")
        if len(parts) == 0 {
            out.append("  -")
        } else {
            out.append("  " + " ".join(parts))
        }
    }
    for line in out {
        print(line)
    }
    let cnt = len(order)
    print(f"{cnt} persons")
}
```