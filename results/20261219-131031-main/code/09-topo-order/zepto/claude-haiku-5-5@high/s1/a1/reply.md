This is Kahn's algorithm with a min-heap. Each task whose in-degree drops to zero goes into the heap, and the smallest available task is always taken next, which gives the lexicographically smallest order. If fewer than `n` tasks get output, a cycle exists (including self-loops, which never reach in-degree zero). I haven't compiled or run this.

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
    for i in range(1, n + 1) {
        if indeg[i] == 0 {
            heappush(h, i)
        }
    }
    let order: [int] = []
    while len(h) > 0 {
        let u = heappop(h)
        order.append(u)
        for v in adj[u] {
            indeg[v] -= 1
            if indeg[v] == 0 {
                heappush(h, v)
            }
        }
    }
    if len(order) < n {
        print("CYCLE")
    } else {
        print(" ".join([str(x) for x in order]))
    }
}
```