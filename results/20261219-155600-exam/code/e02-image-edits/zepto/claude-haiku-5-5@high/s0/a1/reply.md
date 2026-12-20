```zepto
fn main() {
    let lines = read_lines()
    let dims = lines[0].strip().split(" ")
    let h0 = int(dims[1])
    let grid: [[str]] = []
    for i in range(1, h0 + 1) {
        grid.append(list(lines[i].strip()))
    }
    let clip: [[str]] = []
    let n = 0
    for idx in range(h0 + 1, len(lines)) {
        let line = lines[idx].strip()
        if line == "" {
            continue
        }
        n += 1
        let cmd = line.split(" ")
        try {
            let h = len(grid)
            let w = len(grid[0])
            if cmd[0] == "rotate" {
                let d = int(cmd[1])
                let ng: [[str]] = []
                if d == 90 {
                    for r in range(w) {
                        let row: [str] = []
                        for c in range(h) {
                            row.append(grid[h - 1 - c][r])
                        }
                        ng.append(row)
                    }
                } elif d == 180 {
                    for k in range(h) {
                        ng.append(list(grid[h - 1 - k][::-1]))
                    }
                } elif d == 270 {
                    for r in range(w) {
                        let row: [str] = []
                        for c in range(h) {
                            row.append(grid[c][w - 1 - r])
                        }
                        ng.append(row)
                    }
                } else {
                    fail("bad rotate")
                }
                grid = ng
            } elif cmd[0] == "flip" {
                if cmd[1] == "h" {
                    grid = [list(row[::-1]) for row in grid]
                } else {
                    grid = [list(row) for row in grid[::-1]]
                }
            } elif cmd[0] == "crop" {
                let x0 = int(cmd[1])
                let y0 = int(cmd[2])
                let rw = int(cmd[3])
                let rh = int(cmd[4])
                if rw == 0 or rh == 0 or x0 + rw > w or y0 + rh > h {
                    fail("bad crop")
                }
                grid = [grid[yy][x0:x0 + rw] for yy in range(y0, y0 + rh)]
            } elif cmd[0] == "scale" {
                let k = int(cmd[1])
                if k == 0 or w * k > 500 or h * k > 500 {
                    fail("bad scale")
                }
                let ng: [[str]] = []
                for row in grid {
                    let expanded: [str] = []
                    for cell in row {
                        for _ in range(k) {
                            expanded.append(cell)
                        }
                    }
                    for _ in range(k) {
                        ng.append(list(expanded))
                    }
                }
                grid = ng
            } elif cmd[0] == "fill" {
                let fx = int(cmd[1])
                let fy = int(cmd[2])
                let newc = cmd[3]
                if fx >= w or fy >= h {
                    fail("bad fill")
                }
                let oldc = grid[fy][fx]
                if oldc != newc {
                    grid[fy][fx] = newc
                    let stack: [(int, int)] = [(fx, fy)]
                    let dxs = [1, -1, 0, 0]
                    let dys = [0, 0, 1, -1]
                    while len(stack) > 0 {
                        let p = stack.pop()
                        let px, py = p
                        for k in range(4) {
                            let nx = px + dxs[k]
                            let ny = py + dys[k]
                            if nx >= 0 and nx < w and ny >= 0 and ny < h {
                                if grid[ny][nx] == oldc {
                                    grid[ny][nx] = newc
                                    stack.append((nx, ny))
                                }
                            }
                        }
                    }
                }
            } elif cmd[0] == "trim" {
                let tc = grid[0][0]
                while len(grid) > 1 and all([x == tc for x in grid[0]]) {
                    grid.pop(0)
                }
                while len(grid) > 1 and all([x == tc for x in grid[len(grid) - 1]]) {
                    grid.pop()
                }
                while len(grid[0]) > 1 and all([row[0] == tc for row in grid]) {
                    for row in grid {
                        row.pop(0)
                    }
                }
                while len(grid[0]) > 1 and all([row[len(row) - 1] == tc for row in grid]) {
                    for row in grid {
                        row.pop()
                    }
                }
            } elif cmd[0] == "stamp" {
                let sx = int(cmd[1])
                let sy = int(cmd[2])
                if len(clip) == 0 {
                    fail("empty clipboard")
                }
                for cy in range(len(clip)) {
                    for cx in range(len(clip[0])) {
                        let pc = clip[cy][cx]
                        let ty = sy + cy
                        let tx = sx + cx
                        if pc != "." and ty < h and tx < w {
                            grid[ty][tx] = pc
                        }
                    }
                }
            } elif cmd[0] == "copy" {
                clip = [list(row) for row in grid]
            } elif cmd[0] == "count" {
                let target = cmd[1]
                let total = 0
                for row in grid {
                    total += row.count(target)
                }
                print(total)
            } elif cmd[0] == "print" {
                print(f"{len(grid[0])} {len(grid)}")
                for row in grid {
                    print("".join(row))
                }
            } else {
                fail("unknown command")
            }
        } catch e {
            print(f"error {n}")
        }
    }
}
```