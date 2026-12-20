## Approach

For each client I keep a queue of accepted requests (time and cost) that could still be inside the window, plus a running sum `used` of their costs. Request times never decrease, so entries that have left the window at time `t` (those with `s ≤ t - WINDOW`) are removed from the front and never needed again.

For a request at time `t` with cost `C`:

1. If `t < banned`, print `banned B`.
2. Otherwise trim the queue and check `used + C ≤ LIMIT`. If it fits, accept it and print `ok R`.
3. Otherwise, if `C > LIMIT`, print `too big`.
4. Otherwise compute `e`. Walk the queue from the front, removing one accepted request at a time. Each removal at time `s` frees the window at `s + WINDOW`. The first point where the remaining sum plus `C` fits gives `e`. Then set `banned = max(t + PENALTY, e)` and print `limit B`.

The walk over the queue does not modify it, because a refused request leaves the accepted history unchanged. The loop always ends, since an empty queue has `0 + C ≤ LIMIT`.

Checking the example by hand: at `t=5` for `ann`, the window holds costs 2 and 2 with sum 4, so `e` is `0 + 10 = 10` and the output is `limit 10`. At `t=11`, the window holds 2 and 3, and `e` is `10 + 10 = 20`, giving `limit 20`. These match the expected output.

At the end, clients are listed in byte order of their names, with accepted count, total count and accepted cost.

```zepto
struct Client {
    ts: [int] = []
    cs: [int] = []
    head: int = 0
    used: int = 0
    banned: int = 0
    acc: int = 0
    nreq: int = 0
    total: int = 0
}

fn main() {
    let lines = read_lines()
    if len(lines) == 0 {
        return
    }
    let hdr = lines[0].split()
    let limit = int(hdr[0])
    let window = int(hdr[1])
    let penalty = int(hdr[2])
    let clients: {str: Client} = {}
    let out: [str] = []
    for i in range(1, len(lines)) {
        let line = lines[i].strip()
        if line == "" {
            continue
        }
        let p = line.split()
        let t = int(p[0])
        let name = p[1]
        let cost = int(p[2])
        if name not in clients {
            clients[name] = Client()
        }
        let c = clients[name]
        c.nreq = c.nreq + 1
        if t < c.banned {
            out.append(f"banned {c.banned}")
            continue
        }
        while c.head < len(c.ts) and c.ts[c.head] <= t - window {
            c.used = c.used - c.cs[c.head]
            c.head = c.head + 1
        }
        if c.used + cost <= limit {
            c.ts.append(t)
            c.cs.append(cost)
            c.used = c.used + cost
            c.acc = c.acc + 1
            c.total = c.total + cost
            out.append(f"ok {limit - c.used}")
            continue
        }
        if cost > limit {
            out.append("too big")
            continue
        }
        let u = c.used
        let e = t
        let j = c.head
        while u + cost > limit {
            u = u - c.cs[j]
            e = c.ts[j] + window
            j = j + 1
        }
        let b = t + penalty
        if e > b {
            b = e
        }
        c.banned = b
        out.append(f"limit {b}")
    }
    for name in sorted(clients.keys()) {
        let c = clients[name]
        out.append(f"{name} {c.acc}/{c.nreq} {c.total}")
    }
    for line in out {
        print(line)
    }
}
```