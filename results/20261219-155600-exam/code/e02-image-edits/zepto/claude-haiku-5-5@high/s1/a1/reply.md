```zepto
fn rot_cw(g: [[str]]) -> [[str]] {
    let h = len(g)
    let w = len(g[0])
    let res: [[str]] = []
    for y in range(w) {
        let row: [str] = []
        for x in range(h) {
            row.append(g[h - 1 - x][y])
        }
        res.append(row)
    }
    return res
}

fn op_crop(g: [[str]], x0: int, y0: int, cw: int, ch: int) -> [[str]] {
    let res: [[str]] = []
    for y in range(y0, y0 + ch) {
        res.append(g[y][x0:x0 + cw])
    }
    return res
}

fn op_scale(g: [[str]], k: int) -> [[str]] {
    let res: [[str]] = []
    for row in g {
        let nr: [str] = []
        for c in row {
            for _ in range(k) {
                nr.append(c)
            }
        }
        for _ in range(k) {
            res.append(nr.copy())
        }
    }
    return res
}

fn op_fill(g: [[str]], sx: int, sy: int, nc: str) {
    let old = g[sy][sx]
    if old == nc {
        return
    }
    let h = len(g)
    let w = len(g[0])
    let stack: [(int, int)] = [(sx, sy)]
    g[sy][sx] = nc
    while len(stack) > 0 {
        let x, y = stack.pop()
        for q in [(x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)] {
            let nx, ny = q
            if nx >= 0 and ny >= 0 and nx < w and ny < h {
                if g[ny][nx] == old {
                    g[ny][nx] = nc
                    stack.append((nx, ny))
                }
            }
        }
    }
}

fn op_trim(g: [[str]]) {
    let c = g[0][0]
    while len(g) > 1 and all([v == c for v in g[0]]) {
        g.pop(0)
    }
    while len(g) > 1 and all([v == c for v in g[len(g) - 1]]) {
        g.pop()
    }
    while len(g[0]) > 1 and all([row[0] == c for row in g]) {
        for row in g {
            row.pop(0)
        }
    }
    while len(g[0]) > 1 and all([row[len(row) - 1] == c for row in g]) {
        for row in g {
            row.pop()
        }
    }
}

fn op_stamp(g: [[str]], clip: [[str]], x0: int, y0: int) {
    let cw = len(clip[0])
    let ch = len(clip)
    let gw = len(g[0])
    let gh = len(g)
    for cy in range(ch) {
        for cx in range(cw) {
            let c = clip[cy][cx]
            let px = x0 + cx
            let py = y0 + cy
            if c != "." and px < gw and py < gh {
                g[py][px] = c
            }
        }
    }
}

fn main() {
    let lines = read_lines()
    let dims = lines[0].strip().split(" ")
    let h = int(dims[1])
    let grid: [[str]] = []
    for i in range(h) {
        grid.append(list(lines[i + 1].strip()))
    }
    let clip: [[str]] = []
    let n = 0
    for i in range(h + 1, len(lines)) {
        let line = lines[i].strip()
        if line == "" {
            continue
        }
        n += 1
        let p = line.split(" ")
        try {
            if p[0] == "rotate" {
                let times = int(p[1]) // 90
                for _ in range(times) {
                    grid = rot_cw(grid)
                }
            } elif p[0] == "flip" {
                if p[1] == "h" {
                    for row in grid {
                        row.reverse()
                    }
                } else {
                    grid.reverse()
                }
            } elif p[0] == "crop" {
                let x0 = int(p[1])
                let y0 = int(p[2])
                let cw = int(p[3])
                let ch = int(p[4])
                if cw == 0 or ch == 0 {
                    fail("empty rectangle")
                }
                if x0 + cw > len(grid[0]) or y0 + ch > len(grid) {
                    fail("outside")
                }
                grid = op_crop(grid, x0, y0, cw, ch)
            } elif p[0] == "scale" {
                let k = int(p[1])
                if k == 0 or len(grid[0]) * k > 500 or len(grid) * k > 500 {
                    fail("bad scale")
                }
                grid = op_scale(grid, k)
            } elif p[0] == "fill" {
                let x = int(p[1])
                let y = int(p[2])
                if x >= len(grid[0]) or y >= len(grid) {
                    fail("outside")
                }
                op_fill(grid, x, y, p[3])
            } elif p[0] == "trim" {
                op_trim(grid)
            } elif p[0] == "stamp" {
                if len(clip) == 0 {
                    fail("empty clipboard")
                }
                op_stamp(grid, clip, int(p[1]), int(p[2]))
            } elif p[0] == "copy" {
                clip = [r.copy() for r in grid]
            } elif p[0] == "count" {
                let total = 0
                for row in grid {
                    total += row.count(p[1])
                }
                print(total)
            } elif p[0] == "print" {
                print(f"{len(grid[0])} {len(grid)}")
                for row in grid {
                    print("".join(row))
                }
            }
        } catch e {
            print(f"error {n}")
        }
    }
}
```