```zepto
fn find(parent: [int], x: int) -> int {
    let r = x
    while parent[r] != r {
        r = parent[r]
    }
    let c = x
    while parent[c] != r {
        let nx = parent[c]
        parent[c] = r
        c = nx
    }
    return r
}

fn main() {
    let lines = read_lines()
    let n = 0
    if len(lines) > 0 {
        n = int(lines[0].strip())
    }
    let parent: [int] = []
    let names: [str] = []
    let recaddr: [[(str, str)]] = []
    let owner: {str: int} = {}
    for i in range(n) {
        parent.append(i)
        let line = lines[i + 1].strip()
        let idx = line.find(":")
        names.append(line[:idx].strip())
        let mine: [(str, str)] = []
        for part in line[idx + 1:].split(",") {
            let a = part.strip().lower()
            if a == "" {
                continue
            }
            let at = a.find("@")
            let local = a[:at]
            let dom = a[at + 1:]
            let plus = local.find("+")
            if plus >= 0 {
                local = local[:plus]
            }
            if dom == "mail.example" {
                local = local.replace(".", "")
            }
            mine.append((dom, local))
            let key = local + "@" + dom
            if key in owner {
                let ra = find(parent, owner[key])
                let rb = find(parent, i)
                if ra != rb {
                    parent[ra] = rb
                }
            } else {
                owner[key] = i
            }
        }
        recaddr.append(mine)
    }

    let members: [[int]] = []
    for i in range(n) {
        members.append([])
    }
    for i in range(n) {
        members[find(parent, i)].append(i)
    }
    let gs: [[int]] = []
    for r in range(n) {
        if len(members[r]) > 0 {
            gs.append(members[r])
        }
    }
    gs.sort(key=g => (-len(g), g[0]))

    for g in gs {
        let counts: {str: int} = {}
        for i in g {
            let nm = names[i]
            counts[nm] = counts.get(nm, 0) + 1
        }
        let best = ""
        let bestc = 0
        for nm in counts.keys() {
            let c = counts[nm]
            if c > bestc or (c == bestc and (len(nm) > len(best) or (len(nm) == len(best) and nm < best))) {
                best = nm
                bestc = c
            }
        }

        let parts: [str] = []
        let j = 0
        while j < len(g) {
            let k = j
            while k + 1 < len(g) and g[k + 1] == g[k] + 1 {
                k += 1
            }
            if k - j + 1 >= 3 {
                parts.append(f"{g[j] + 1}-{g[k] + 1}")
            } else {
                for t in range(j, k + 1) {
                    parts.append(str(g[t] + 1))
                }
            }
            j = k + 1
        }
        let recs = ",".join(parts)

        let st: {(str, str)} = set()
        for i in g {
            for p in recaddr[i] {
                st.add(p)
            }
        }
        let addrs: [str] = []
        for dom, local in sorted(st) {
            addrs.append(local + "@" + dom)
        }

        print(f"{best} [{recs}]")
        if len(addrs) == 0 {
            print("  -")
        } else {
            print("  " + " ".join(addrs))
        }
    }
    print(f"{len(gs)} persons")
}
```