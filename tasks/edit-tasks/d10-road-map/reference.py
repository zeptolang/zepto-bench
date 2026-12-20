import heapq
import sys


class Map:
    def __init__(self):
        self.adj = {}  # town -> {neighbour: [length, toll, open, limit or None]} (the list is shared by both directions)
        self.load = 0  # of the current question

    def edges(self, u):
        return [(v, e[0], e[1]) for v, e in self.adj[u].items() if e[2] and (e[3] is None or e[3] >= self.load)]

    def distances(self, src, limit=None):
        dist = {}
        heap = [(0, src)]
        while heap:
            d, u = heapq.heappop(heap)
            if u in dist or (limit is not None and d > limit):
                continue
            dist[u] = d
            for v, w, _ in self.edges(u):
                if v not in dist:
                    heapq.heappush(heap, (d + w, v))
        return dist

    def route(self, a, b, k):
        """Distances to b for states (town, toll roads still allowed); then walk greedily from a."""
        if k is None:
            best = {(u, 0): d for u, d in self.distances(b).items()}
            k = 0
            cost = 0
        else:
            cost = 1
            # state (u, j): shortest way from u to b with exactly j toll roads, then minimum over <= j
            best = {}
            heap = [(0, b, 0)]
            while heap:
                d, u, j = heapq.heappop(heap)
                if any((u, i) in best for i in range(j + 1)):
                    continue
                best[u, j] = d
                for v, w, toll in self.edges(u):
                    if j + toll <= k:
                        heapq.heappush(heap, (d + w, v, j + toll))

        def dist(u, j):
            return min((best[u, i] for i in range(j + 1) if (u, i) in best), default=None)

        total = dist(a, k)
        if total is None:
            return "no route"
        path = [a]
        u, left = a, total
        while u != b:
            for v, w, toll in sorted(self.edges(u)):
                nk = k - toll * cost
                if nk >= 0 and dist(v, nk) == left - w:
                    u, k, left = v, nk, left - w
                    path.append(v)
                    break
        return f"{total}: {' > '.join(path)}"

    def regions(self):
        seen = set()
        res = []
        for s in self.adj:
            if s in seen:
                continue
            seen.add(s)
            comp = [s]
            for u in comp:
                for v, _, _ in self.edges(u):
                    if v not in seen:
                        seen.add(v)
                        comp.append(v)
            res.append((-len(comp), min(comp)))
        return sorted(res)

    def critical(self):
        order = {}
        low = {}
        found = []
        for s in self.adj:
            if s in order:
                continue
            order[s] = low[s] = len(order)
            stack = [(s, None, iter(self.edges(s)))]
            while stack:
                u, parent, it = stack[-1]
                for v, _, _ in it:
                    if v == parent:
                        continue
                    if v in order:
                        low[u] = min(low[u], order[v])
                    else:
                        order[v] = low[v] = len(order)
                        stack.append((v, u, iter(self.edges(v))))
                        break
                else:
                    stack.pop()
                    if parent is not None:
                        low[parent] = min(low[parent], low[u])
                        if low[u] > order[parent]:
                            found.append((min(u, parent), max(u, parent)))
        return sorted(found)

    def network(self):
        done = set()
        n = total = 0
        for s in self.adj:
            if s in done:
                continue
            heap = [(0, s)]
            n -= 1
            while heap:
                w, u = heapq.heappop(heap)
                if u in done:
                    continue
                done.add(u)
                n += 1
                total += w
                for v, w2, _ in self.edges(u):
                    if v not in done:
                        heapq.heappush(heap, (w2, v))
        return n, total

    def command(self, t):
        op = t[0]
        adj = self.adj
        extra = None
        if "=" in t[-1]:
            extra = int(t.pop().partition("=")[2])
        self.load = extra or 0
        if op == "town":
            if t[1] in adj:
                return f"error: town {t[1]} exists"
            adj[t[1]] = {}
        elif op == "road":
            a, b = t[1], t[2]
            if a == b:
                return "error: same town"
            if b in adj.get(a, {}):
                return f"error: road {a} {b} exists"
            e = [int(t[3]), int(len(t) > 4), True, extra]
            adj.setdefault(a, {})[b] = e
            adj.setdefault(b, {})[a] = e
        elif op in ("remove", "close", "open", "limit"):
            a, b = t[1], t[2]
            e = adj.get(a, {}).get(b)
            if e is None:
                return f"error: no road {a} {b}"
            if op == "remove":
                del adj[a][b], adj[b][a]
            elif op == "limit":
                e[3] = None if t[3] == "none" else int(t[3])
            elif e[2] == (op == "open"):
                return f"error: road {a} {b} is {'open' if e[2] else 'closed'}"
            else:
                e[2] = op == "open"
        elif op in ("route", "near"):
            for x in t[1:3] if op == "route" else t[1:2]:
                if x not in adj:
                    return f"error: unknown town {x}"
            if op == "route":
                return self.route(t[1], t[2], int(t[3]) if len(t) > 3 else None)
            ds = sorted((d, v) for v, d in self.distances(t[1], int(t[2])).items() if v != t[1])
            return " ".join(f"{v}={d}" for d, v in ds) or "none"
        elif op == "regions":
            rs = self.regions()
            return f"regions {len(rs)}:" + "".join(f" {-n}/{name}" for n, name in rs)
        elif op == "critical":
            return " ".join(f"{a}-{b}" for a, b in self.critical()) or "none"
        elif op == "network":
            return "network {} {}".format(*self.network())
        return None


def solve(data: str) -> str:
    m = Map()
    out = []
    for line in data.split("\n"):
        t = line.split()
        if t:
            res = m.command(t)
            if res is not None:
                out.append(res)
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    sys.stdout.write(solve(sys.stdin.read()))
