This uses Kahn's algorithm with a min-heap. Every task with no unmet dependencies goes into the heap, and the smallest one is always taken next, which gives the lexicographically smallest order. If fewer than `n` tasks are output, a cycle exists (this includes self-loops `a = a`) and the program prints `CYCLE`. Runtime is O((n + m) log n).

```zepto
fn main() {
    let data = read_all().split()
    let n = int(data[0])
    let m = int(data[1])
    let adj: [[int]] = [[] for _ in range(n + 1)]
    let indeg: [int] = [0] * (n + 1)
    for i in range(m) {
        let a = int(data[2 + 2 * i])
        let b = int(data[3 + 2 * i])
        adj[a].append(b)
        indeg[b] += 1
    }
    let h: [int] = []
    for v in range(1, n + 1) {
        if indeg[v] == 0 {
            heappush(h, v)
        }
    }
    let order: [int] = []
    while len(h) > 0 {
        let v = heappop(h)
        order.append(v)
        for w in adj[v] {
            indeg[w] -= 1
            if indeg[w] == 0 {
                heappush(h, w)
            }
        }
    }
    if len(order) < n {
        print("CYCLE")
        return
    }
    let parts: [str] = []
    for x in order {
        parts.append(str(x))
    }
    print(" ".join(parts))
}
```