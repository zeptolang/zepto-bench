## Approach

Each client keeps a queue of its accepted requests (times and costs, in order) and the sum of costs currently in its window.

- **Expiry:** Times never decrease, so before handling a request at time `t`, I drop accepted entries with `s ≤ t - WINDOW` from the front. Expired entries never come back.
- **Ban check:** If `t < banned_until`, print `banned B`.
- **Accept:** If `used + COST ≤ LIMIT`, record the request and print `ok R`.
- **Too big:** If `COST > LIMIT`, print `too big` without banning.
- **Refuse with ban:** Otherwise, walk the window from the oldest entry. Removing entry `j` (time `s_j`) frees its cost, and the entry expires at `s_j + WINDOW`. The first `j` where the remaining sum plus `COST` fits gives `e = s_j + WINDOW`. This always exists because `COST ≤ LIMIT`. Then `B = max(t + PENALTY, e)`.

Finally, clients are printed in byte order of their names with their accepted count, total count, and accepted cost.

I traced the sample by hand: the request at time 5 bans until 10, and the request at time 11 bans until 20, matching the expected output. Each refused request scans at most about 1000 window entries, since the window holds at most `LIMIT` cost worth of requests.

```zepto
struct Client {
    name: str
    times: [int] = []
    costs: [int] = []
    used: int = 0
    banned: int = 0
    accepted: int = 0
    total: int = 0
    acc_cost: int = 0
}

fn main() {
    let lines = read_lines()
    if len(lines) == 0 {
        return
    }
    let head = lines[0].split()
    let limit = int(head[0])
    let w = int(head[1])
    let penalty = int(head[2])

    let clients: {str: Client} = {}
    let out: [str] = []

    for line in lines[1:] {
        let parts = line.split()
        if len(parts) < 3 {
            continue
        }
        let t = int(parts[0])
        let name = parts[1]
        let cost = int(parts[2])
        if name not in clients {
            clients[name] = Client(name)
        }
        let c = clients[name]
        c.total += 1

        # drop accepted requests that left the window
        while len(c.times) > 0 and c.times[0] <= t - w {
            c.used -= c.costs[0]
            c.times.pop(0)
            c.costs.pop(0)
        }

        if t < c.banned {
            out.append(f"banned {c.banned}")
        } elif c.used + cost <= limit {
            c.times.append(t)
            c.costs.append(cost)
            c.used += cost
            c.accepted += 1
            c.acc_cost += cost
            out.append(f"ok {limit - c.used}")
        } elif cost > limit {
            out.append("too big")
        } else {
            let rem = c.used
            let e = 0
            let j = 0
            let found = false
            while not found and j < len(c.times) {
                rem -= c.costs[j]
                if rem + cost <= limit {
                    e = c.times[j] + w
                    found = true
                }
                j += 1
            }
            let b = max(t + penalty, e)
            c.banned = b
            out.append(f"limit {b}")
        }
    }

    for name in sorted(clients.keys()) {
        let c = clients[name]
        out.append(f"{name} {c.accepted}/{c.total} {c.acc_cost}")
    }

    for s in out {
        print(s)
    }
}
```