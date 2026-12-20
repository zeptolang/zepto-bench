This uses Kahn's algorithm with a min-heap, so the smallest available task is always taken next. If fewer than `n` tasks are output, a cycle exists (a self-loop also leaves its task with nonzero in-degree, so it is detected). Input is read in one go and output is built as a single line, so the program runs in roughly O((n + m) log n).

```zepto
fn main() {
    let data = read_all().split()
    let n = int(data[0])
    let m = int(data[1])

    let adj: [[int]] = [[] for _ in range(n + 1)]
    let indeg = [0] * (n + 1)

    let idx = 2
    for _ in range(m) {
        let a = int(data[idx])
        let b = int(data[idx + 1])
        idx += 2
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
    } else {
        print(" ".join([str(x) for x in order]))
    }
}
```