```zepto
struct St {
    g: [[str]]
    clip: [[str]]
}

fn rotate90(g: [[str]]) -> [[str]] {
    let hh = len(g)
    let ww = len(g[0])
    let res: [[str]] = []
    for r in range(ww) {
        let row: [str] = []
        for c in range(hh) {
            row.append(g[hh - 1 - c][r])
        }
        res.append(row)
    }
    return res
}

fn rotate270(g: [[str]]) -> [[str]] {
    let hh = len(g)
    let ww = len(g[0])
    let res: [[str]] = []
    for r in range(ww) {
        let row: [str] = []
        for c in range(hh) {
            row.append(g[c][ww - 1 - r])
        }
        res.append(row)
    }
    return res
}

fn rotate180(g: [[str]]) -> [[str]] {
    let res: [[str]] = []
    for r in g[::-1] {
        res.append(r[::-1])
    }
    return res
}

fn row_all(r: [str], c: str) -> bool {
    for x in r {
        if x != c {
            return false
        }
    }
    return true
}

fn col_all(g: [[str]], j: int, c: str) -> bool {
    for r in g {
        if r[j] != c {
            return false
        }
    }
    return true
}

fn apply(st: St, cmd: str) -> bool {
    let t = cmd.split()
    let op = t[0]
    let w = len(st.g[0])
    let hh = len(st.g)

    if op == "rotate" {
        let d = int(t[1])
        if d == 90 {
            st.g = rotate90(st.g)
        } elif d == 180 {
            st.g = rotate180(st.g)
        } else {
            st.g = rotate270(st.g)
        }
        return false
    }

    if op == "flip" {
        if t[1] == "h" {
            st.g = [r[::-1] for r in st.g]
        } else {
            st.g = st.g[::-1]
        }
        return false
    }

    if op == "crop" {
        let x = int(t[1])
        let y = int(t[2])
        let cw = int(t[3])
        let ch = int(t[4])
        if cw == 0 or ch == 0 or x + cw > w or y + ch > hh {
            return true
        }
        let ng: [[str]] = []
        for yy in range(y, y + ch) {
            ng.append(st.g[yy][x:x + cw])
        }
        st.g = ng
        return false
    }

    if op == "scale" {
        let k = int(t[1])
        if k == 0 or w * k > 500 or hh * k > 500 {
            return true
        }
        let ng: [[str]] = []
        for r in st.g {
            let row: [str] = []
            for c in r {
                for _ in range(k) {
                    row.append(c)
                }
            }
            for _ in range(k) {
                ng.append(row.copy())
            }
        }
        st.g = ng
        return false
    }

    if op == "fill" {
        let x = int(t[1])
        let y = int(t[2])
        let nc = t[3]
        if x >= w or y >= hh {
            return true
        }
        let c = st.g[y][x]
        if c != nc {
            st.g[y][x] = nc
            let stack: [(int, int)] = [(x, y)]
            let dxs = [1, -1, 0, 0]
            let dys = [0, 0, 1, -1]
            while len(stack) > 0 {
                let cx, cy = stack.pop()
                for i in range(4) {
                    let nx = cx + dxs[i]
                    let ny = cy + dys[i]
                    if nx >= 0 and nx < w and ny >= 0 and ny < hh and st.g[ny][nx] == c {
                        st.g[ny][nx] = nc
                        stack.append((nx, ny))
                    }
                }
            }
        }
        return false
    }

    if op == "trim" {
        let c = st.g[0][0]
        let g = st.g
        while len(g) > 1 and row_all(g[0], c) {
            g = g[1:]
        }
        while len(g) > 1 and row_all(g[len(g) - 1], c) {
            g = g[:len(g) - 1]
        }
        while len(g[0]) > 1 and col_all(g, 0, c) {
            g = [r[1:] for r in g]
        }
        while len(g[0]) > 1 and col_all(g, len(g[0]) - 1, c) {
            g = [r[:len(r) - 1] for r in g]
        }
        st.g = g
        return false
    }

    if op == "stamp" {
        let x = int(t[1])
        let y = int(t[2])
        if len(st.clip) == 0 {
            return true
        }
        for r in range(len(st.clip)) {
            for c in range(len(st.clip[0])) {
                let ch = st.clip[r][c]
                if ch != "." {
                    let tx = x + c
                    let ty = y + r
                    if tx < w and ty < hh {
                        st.g[ty][tx] = ch
                    }
                }
            }
        }
        return false
    }

    if op == "copy" {
        st.clip = [r.copy() for r in st.g]
        return false
    }

    if op == "count" {
        let target = t[1]
        let n = 0
        for r in st.g {
            for c in r {
                if c == target {
                    n += 1
                }
            }
        }
        print(n)
        return false
    }

    if op == "print" {
        print(f"{w} {hh}")
        for r in st.g {
            print("".join(r))
        }
        return false
    }

    return false
}

fn main() {
    let lines = read_lines()
    let first = lines[0].split()
    let hh = int(first[1])
    let g: [[str]] = []
    for i in range(1, hh + 1) {
        let row: [str] = []
        for ch in lines[i].strip() {
            row.append(ch)
        }
        g.append(row)
    }
    let st = St(g, [])
    let n = 0
    for i in range(hh + 1, len(lines)) {
        let cmd = lines[i].strip()
        if cmd == "" {
            continue
        }
        n += 1
        if apply(st, cmd) {
            print(f"error {n}")
        }
    }
}
```