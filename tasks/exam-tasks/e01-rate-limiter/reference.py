import sys
from collections import deque


class Client:
    def __init__(self):
        self.log = deque()
        self.used = 0
        self.ban = 0
        self.accepted = 0
        self.count = 0
        self.total = 0


def solve(data: str) -> str:
    lines = data.split("\n")
    limit, window, penalty = map(int, lines[0].split())
    clients = {}
    out = []
    for line in lines[1:]:
        if not line:
            continue
        ts, name, cs = line.split()
        t, cost = int(ts), int(cs)
        c = clients.get(name)
        if c is None:
            c = clients[name] = Client()
        c.count += 1
        if t < c.ban:
            out.append(f"banned {c.ban}")
            continue
        log = c.log
        while log and log[0][0] <= t - window:
            c.used -= log.popleft()[1]
        if c.used + cost <= limit:
            log.append((t, cost))
            c.used += cost
            c.accepted += 1
            c.total += cost
            out.append(f"ok {limit - c.used}")
        elif cost > limit:
            out.append("too big")
        else:
            need = c.used + cost - limit
            for s, k in log:
                need -= k
                if need <= 0:
                    e = s + window
                    break
            c.ban = max(t + penalty, e)
            out.append(f"limit {c.ban}")
    for name in sorted(clients):
        c = clients[name]
        out.append(f"{name} {c.accepted}/{c.count} {c.total}")
    return "".join(x + "\n" for x in out)


if __name__ == "__main__":
    sys.stdout.write(solve(sys.stdin.read()))
