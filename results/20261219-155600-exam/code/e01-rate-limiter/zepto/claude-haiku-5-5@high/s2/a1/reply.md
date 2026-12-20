## Approach

Each client keeps the accepted requests still inside the window, as two parallel lists (times and costs), plus a running sum `used`. Since times never decrease, entries with `s <= t - WINDOW` can be dropped from the front as each request arrives.

When a request is refused for exceeding the limit, the earliest time `e` at which a request of the same cost would fit is found from the window entries. The sum of the costs of entries after index `i` is `suf[i+1]`. The window can only shrink when an entry leaves, so the candidate times are `s_i + WINDOW` for each entry. The first `i` with `suf[i+1] <= LIMIT - COST` gives `e = s_i + WINDOW`. The last entry always satisfies this, since `suf[n] = 0`. The ban is then `B = max(t + PENALTY, e)`.

I checked this by hand against the sample: it produces the expected lines, including `limit 10`, `limit 20`, `limit 30`, and the final totals `Bob 1/3 5` and `ann 3/7 7`. I have not compiled it.

```zepto
struct Client {
    ban: int = 0
    acc: int = 0
    total: int = 0
    spent: int = 0
    ts: [int] = []
    cs: [int] = []
    used: int = 0
}

fn main() {
    let lines = read_lines()
    let limit = 0
    let window = 0
    let penalty = 0
    let header = true
    let clients: {str: Client} = {}
    let out: [str] = []

    for line in lines {
        let s = line.strip()
        if s == "" {
            continue
        }
        let p = s.split()
        if header {
            header = false
            limit = int(p[0])
            window = int(p[1])
            penalty = int(p[2])
            continue
        }
        let t = int(p[0])
        let name = p[1]
        let cost = int(p[2])
        if name not in clients {
            clients[name] = Client()
        }
        let c = clients[name]
        c.total += 1

        # drop accepted entries that have left the window (times never decrease)
        while len(c.ts) > 0 and c.ts[0] <= t - window {
            c.used -= c.cs[0]
            c.ts.pop(0)
            c.cs.pop(0)
        }

        if t < c.ban {
            out.append(f"banned {c.ban}")
        } elif c.used + cost <= limit {
            c.used += cost
            c.ts.append(t)
            c.cs.append(cost)
            c.acc += 1
            c.spent += cost
            out.append(f"ok {limit - c.used}")
        } elif cost > limit {
            out.append("too big")
        } else {
            let need = limit - cost
            let n = len(c.ts)
            let suf = [0] * (n + 1)
            for i in range(n - 1, -1, -1) {
                suf[i] = suf[i + 1] + c.cs[i]
            }
            let e = 0
            for i in range(n) {
                if suf[i + 1] <= need {
                    e = c.ts[i] + window
                    break
                }
            }
            let bt = t + penalty
            if e > bt {
                bt = e
            }
            c.ban = bt
            out.append(f"limit {bt}")
        }
    }

    for o in out {
        print(o)
    }
    for name in sorted(clients.keys()) {
        let c = clients[name]
        print(f"{name} {c.acc}/{c.total} {c.spent}")
    }
}
```