This is a BFS from `S` that tracks distances and path counts together. Each cell's count is the sum of the counts of its predecessors one step closer to `S`, taken modulo 1 000 000 007. The grid is flattened to a single index `r*W + c`, and the queue is a list read through a head pointer. The whole grid is processed in O(H·W) time.

```zepto
fn main() {
    let lines = read_lines()
    let hw = lines[0].split()
    let h = int(hw[0])
    let w = int(hw[1])
    let n = h * w
    let MOD = 1000000007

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
    dist[s] = 0
    cnt[s] = 1
    let q: [int] = [s]
    let dr = [-1, 1, 0, 0]
    let dc = [0, 0, -1, 1]

    let head = 0
    while head < len(q) {
        let u = q[head]
        head += 1
        let r = u // w
        let c = u % w
        for k in range(4) {
            let nr = r + dr[k]
            let nc = c + dc[k]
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
                q.append(v)
            } elif dist[v] == dist[u] + 1 {
                cnt[v] = (cnt[v] + cnt[u]) % MOD
            }
        }
    }

    if dist[e] == -1 {
        print("-1 0")
    } else {
        print(dist[e], cnt[e])
    }
}
```