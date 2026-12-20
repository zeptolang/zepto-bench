## Approach

This is a breadth-first search over the grid, with path counting added:

- Cells are flattened to indices `r * W + c`. A `wall` list marks blocked cells, and `dist` and `cnt` arrays start at `-1` and `0`.
- BFS processes cells in order of distance. When a neighbour is first reached, it gets distance `d+1` and inherits the current cell's path count. When a neighbour is reached again at distance `d+1`, the current cell's count is added to it, modulo 1 000 000 007.
- Every predecessor of a cell has distance one less, so all of them are popped before the cell itself. Each count is therefore final when it is used, and the full BFS gives the right answer for `E`.
- The queue is a list with `pop(0)`, which the reference describes as fast. The whole run is O(H·W), about 10⁶ cells with 4 neighbours each.

I have not compiled or run this program.

```zepto
let MOD = 1000000007

fn main() {
    let lines = read_lines()
    let hw = lines[0].split()
    let h = int(hw[0])
    let w = int(hw[1])
    let n = h * w

    let wall: [bool] = []
    let s = 0
    let e = 0
    for r in range(h) {
        let row = lines[r + 1].strip()
        for c in range(w) {
            let ch = row[c]
            wall.append(ch == "#")
            if ch == "S" {
                s = r * w + c
            }
            if ch == "E" {
                e = r * w + c
            }
        }
    }

    let dist = [-1] * n
    let cnt = [0] * n
    dist[s] = 0
    cnt[s] = 1

    let q: [int] = [s]
    let dr = [-1, 1, 0, 0]
    let dc = [0, 0, -1, 1]

    while len(q) > 0 {
        let u = q.pop(0)
        let r = u // w
        let c = u % w
        let du = dist[u]
        let cu = cnt[u]
        for k in range(4) {
            let nr = r + dr[k]
            let nc = c + dc[k]
            if nr >= 0 and nr < h and nc >= 0 and nc < w {
                let v = nr * w + nc
                if not wall[v] {
                    if dist[v] == -1 {
                        dist[v] = du + 1
                        cnt[v] = cu
                        q.append(v)
                    } elif dist[v] == du + 1 {
                        cnt[v] = (cnt[v] + cu) % MOD
                    }
                }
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