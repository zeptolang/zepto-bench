This is a breadth-first search from `S` over the flat grid. When a neighbour is first reached, it gets the current distance plus one and inherits the path count. If it is reached again at the same distance, the count is added. Cells are processed in BFS order, so each count is final before it is expanded. I haven't compiled or run it.

```zepto
let MOD = 1000000007

fn main() {
    let lines = read_lines()
    let first = lines[0].split()
    let h = int(first[0])
    let w = int(first[1])
    let n = h * w

    let wall: [bool] = []
    let s = 0
    let e = 0
    for r in range(h) {
        let row = lines[1 + r].strip()
        for c in range(w) {
            let ch = row[c]
            if ch == "#" {
                wall.append(true)
            } else {
                wall.append(false)
                if ch == "S" {
                    s = r * w + c
                } elif ch == "E" {
                    e = r * w + c
                }
            }
        }
    }

    let dist: [int] = [-1] * n
    let cnt: [int] = [0] * n
    let queue: [int] = [s]
    dist[s] = 0
    cnt[s] = 1
    let head = 0
    let dr = [-1, 1, 0, 0]
    let dc = [0, 0, -1, 1]

    while head < len(queue) {
        let u = queue[head]
        head += 1
        let r = u // w
        let c = u % w
        for d in range(4) {
            let nr = r + dr[d]
            let nc = c + dc[d]
            if nr < 0 or nr >= h or nc < 0 or nc >= w {
                continue
            }
            let v = nr * w + nc
            if wall[v] {
                continue
            }
            if dist[v] == -1 {
                dist[v] = dist[u] + 1
                cnt[v] = cnt[u]
                queue.append(v)
            } elif dist[v] == dist[u] + 1 {
                cnt[v] = (cnt[v] + cnt[u]) % MOD
            }
        }
    }

    if dist[e] == -1 {
        print(-1, 0)
    } else {
        print(dist[e], cnt[e])
    }
}
```