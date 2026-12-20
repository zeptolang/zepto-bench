# Second solution, written from the statement only. Routes: search from A over (length, list of towns).
import heapq
import sys

towns = {}  # name -> {neighbour: True}
roads = {}  # (smaller, larger) -> [length, toll, open]
limits = {}  # (smaller, larger) -> limit, only if there is one


def key(a, b):
    return (a, b) if a < b else (b, a)


def carries(k, load):
    return roads[k][2] and (k not in limits or load <= limits[k])


def usable(u, load):
    for v in towns[u]:
        if carries(key(u, v), load):
            yield v, *roads[key(u, v)][:2]


def route(load, a, b, k):
    # among equally long ways to one town none is a prefix of another, so the smallest list stays smallest
    heap = [(0, (a,), 0)]
    done = set()
    while heap:
        d, path, used = heapq.heappop(heap)
        u = path[-1]
        if u == b:
            return f"{d}: " + " > ".join(path)
        if (u, used) in done:
            continue
        done.add((u, used))
        for v, ln, toll in usable(u, load):
            now = used + (1 if toll and k is not None else 0)
            if (k is None or now <= k) and (v, now) not in done:
                heapq.heappush(heap, (d + ln, path + (v,), now))
    return "no route"


def near(load, a, limit):
    dist = {a: 0}
    heap = [(0, a)]
    while heap:
        d, u = heapq.heappop(heap)
        if d > dist[u]:
            continue
        for v, ln, _ in usable(u, load):
            if d + ln <= limit and d + ln < dist.get(v, limit + 1):
                dist[v] = d + ln
                heapq.heappush(heap, (d + ln, v))
    del dist[a]
    return " ".join(f"{n}={dist[n]}" for n in sorted(dist, key=lambda n: (dist[n], n))) or "none"


class Sets:
    def __init__(self):
        self.p = {t: t for t in towns}

    def find(self, x):
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def join(self, a, b):
        a, b = self.find(a), self.find(b)
        self.p[a] = b
        return a != b


def open_roads(load):
    return [(r[0], *k) for k, r in roads.items() if carries(k, load)]


def regions(load):
    s = Sets()
    for _, a, b in open_roads(load):
        s.join(a, b)
    groups = {}
    for t in towns:
        groups.setdefault(s.find(t), []).append(t)
    items = sorted(groups.values(), key=lambda g: (-len(g), min(g)))
    return " ".join([f"regions {len(items)}:"] + [f"{len(g)}/{min(g)}" for g in items])


def critical(load):
    # breadth-first forest; every other road covers the tree roads between its ends
    up, depth = {}, {}
    for t in towns:
        if t in depth:
            continue
        depth[t] = 0
        queue = [t]
        for u in queue:
            for v, _, _ in usable(u, load):
                if v not in depth:
                    depth[v] = depth[u] + 1
                    up[v] = u
                    queue.append(v)
    covered = set()
    for _, a, b in open_roads(load):
        if up.get(a) == b or up.get(b) == a:
            continue
        while a != b:
            if depth[a] < depth[b]:
                a, b = b, a
            covered.add(a)
            a = up[a]
    res = sorted(key(v, up[v]) for v in up if v not in covered)
    return " ".join("-".join(x) for x in res) or "none"


def network(load):
    s = Sets()
    chosen = [ln for ln, a, b in sorted(open_roads(load)) if s.join(a, b)]
    return f"network {len(chosen)} {sum(chosen)}"


def run(t):
    c = t[0]
    load = 0
    if t[-1].startswith("load="):
        load = int(t[-1][5:])
        t = t[:-1]
    if c == "town":
        if t[1] in towns:
            return f"error: town {t[1]} exists"
        towns[t[1]] = {}
    elif c == "road":
        if t[1] == t[2]:
            return "error: same town"
        if key(t[1], t[2]) in roads:
            return f"error: road {t[1]} {t[2]} exists"
        roads[key(t[1], t[2])] = [int(t[3]), "toll" in t[4:], True]
        if t[-1].startswith("limit="):
            limits[key(t[1], t[2])] = int(t[-1][6:])
        towns.setdefault(t[1], {})[t[2]] = True
        towns.setdefault(t[2], {})[t[1]] = True
    elif c in ("remove", "close", "open", "limit"):
        r = roads.get(key(t[1], t[2]))
        if not r:
            return f"error: no road {t[1]} {t[2]}"
        if c in ("remove", "limit"):
            limits.pop(key(t[1], t[2]), None)
        if c == "limit":
            if t[3] != "none":
                limits[key(t[1], t[2])] = int(t[3])
        elif c == "remove":
            del roads[key(t[1], t[2])]
            del towns[t[1]][t[2]]
            del towns[t[2]][t[1]]
        elif c == "close":
            if not r[2]:
                return f"error: road {t[1]} {t[2]} is closed"
            r[2] = False
        else:
            if r[2]:
                return f"error: road {t[1]} {t[2]} is open"
            r[2] = True
    elif c == "route":
        for x in t[1:3]:
            if x not in towns:
                return f"error: unknown town {x}"
        return route(load, t[1], t[2], int(t[3]) if len(t) == 4 else None)
    elif c == "near":
        if t[1] not in towns:
            return f"error: unknown town {t[1]}"
        return near(load, t[1], int(t[2]))
    else:
        return {"regions": regions, "critical": critical, "network": network}[c](load)


for line in sys.stdin:
    if line.strip():
        answer = run(line.split())
        if answer is not None:
            print(answer)
