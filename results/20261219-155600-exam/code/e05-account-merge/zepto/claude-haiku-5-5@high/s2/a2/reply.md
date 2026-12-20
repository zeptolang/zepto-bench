The record numbers were off by one: I stored record indices from 0, but the output must number records from 1. The fix is to add 1 when printing them in `ranges`. The grouping and ordering were already correct.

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

fn union(parent: [int], a: int, b: int) {
    let ra = find(parent, a)
    let rb = find(parent, b)
    if ra < rb {
        parent[rb] = ra
    } elif rb < ra {
        parent[ra] = rb
    }
}

fn ranges(recs: [int]) -> str {
    let parts: [str] = []
    let i = 0
    while i < len(recs) {
        let j = i
        while j + 1 < len(recs) and recs[j + 1] == recs[j] + 1 {
            j += 1
        }
        if j - i >= 2 {
            parts.append(f"{recs[i] + 1}-{recs[j] + 1}")
        } else {
            for k in range(i, j + 1) {
                parts.append(str(recs[k] + 1))
            }
        }
        i = j + 1
    }
    return ",".join(parts)
}

fn main() {
    let lines = read_lines()
    let n = int(lines[0].strip())
    let names: [str] = []
    let recAddrs: [[(str, str)]] = []
    let parent: [int] = []
    let owner: {str: int} = {}
    for i in range(n) {
        let line = lines[i + 1]
        let idx = line.find(":")
        let name = line[:idx].strip()
        names.append(name)
        parent.append(i)
        let mine: [(str, str)] = []
        let rest = line[idx + 1:].strip()
        if rest != "" {
            for p in rest.split(",") {
                let e = p.strip()
                if e == "" {
                    continue
                }
                let pr = e.lower().split("@")
                let local = pr[0]
                let domain = pr[1]
                let plus = local.find("+")
                if plus >= 0 {
                    local = local[:plus]
                }
                if domain == "mail.example" {
                    local = local.replace(".", "")
                }
                mine.append((domain, local))
                let key = local + "@" + domain
                if key in owner {
                    union(parent, i, owner[key])
                } else {
                    owner[key] = i
                }
            }
        }
        recAddrs.append(mine)
    }

    let gidx: {int: int} = {}
    let gl: [[int]] = []
    for i in range(n) {
        let r = find(parent, i)
        if r in gidx {
            gl[gidx[r]].append(i)
        } else {
            gidx[r] = len(gl)
            gl.append([i])
        }
    }
    gl.sort(key=g => -len(g))

    let out: [str] = []
    for g in gl {
        let cnt: {str: int} = {}
        let addrset: {(str, str)} = set()
        for i in g {
            let nm = names[i]
            cnt[nm] = cnt.get(nm, 0) + 1
            for a in recAddrs[i] {
                addrset.add(a)
            }
        }
        let best = ""
        let bc = 0
        for nm, c in cnt.items() {
            if c > bc or (c == bc and (len(nm) > len(best) or (len(nm) == len(best) and nm < best))) {
                best = nm
                bc = c
            }
        }
        let al = list(addrset)
        al.sort()
        let alist: [str] = []
        for dom, loc in al {
            alist.append(f"{loc}@{dom}")
        }
        let addrline = "  -"
        if len(alist) > 0 {
            addrline = "  " + " ".join(alist)
        }
        out.append(f"{best} [{ranges(g)}]")
        out.append(addrline)
    }
    for line in out {
        print(line)
    }
    print(f"{len(gl)} persons")
}
```