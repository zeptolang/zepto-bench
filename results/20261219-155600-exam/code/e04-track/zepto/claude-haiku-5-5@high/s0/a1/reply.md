```zepto
# Track log: answers questions about a vehicle's recorded track.

struct Track { ts: [int], xs: [float], ys: [float], cum: [float] }

fn f3(x: float) -> str {
    let s = f"{x:.3f}"
    if s == "-0.000" { return "0.000" }
    return s
}

# Largest index i (at most n-2) with ts[i] <= tm; assumes ts[0] <= tm <= ts[n-1].
fn find_seg(tr: Track, tm: int) -> int {
    let lo = 0
    let hi = len(tr.ts) - 1
    while hi - lo > 1 {
        let mid = (lo + hi) // 2
        if tr.ts[mid] <= tm {
            lo = mid
        } else {
            hi = mid
        }
    }
    return lo
}

# Position at time tm, which must lie within the recorded interval.
fn pos_at(tr: Track, tm: int) -> (float, float) {
    let i = find_seg(tr, tm)
    let dt = tr.ts[i + 1] - tr.ts[i]
    let f = (tm - tr.ts[i]) / dt
    let x = tr.xs[i] + f * (tr.xs[i + 1] - tr.xs[i])
    let y = tr.ys[i] + f * (tr.ys[i + 1] - tr.ys[i])
    return (x, y)
}

# Path length travelled from the first point up to time tm (clamped).
fn dist_upto(tr: Track, tm: int) -> float {
    let n = len(tr.ts)
    if tm <= tr.ts[0] {
        return 0.0
    }
    if tm >= tr.ts[n - 1] {
        return tr.cum[n - 1]
    }
    let i = find_seg(tr, tm)
    let dt = tr.ts[i + 1] - tr.ts[i]
    let f = (tm - tr.ts[i]) / dt
    let seg = tr.cum[i + 1] - tr.cum[i]
    return tr.cum[i] + f * seg
}

# Earliest time at which the travelled distance equals d.
fn time_after(tr: Track, d: float) -> str {
    let n = len(tr.ts)
    if d <= 0.0 {
        return f3(float(tr.ts[0]))
    }
    if d > tr.cum[n - 1] {
        return "never"
    }
    let lo = 0
    let hi = n - 1
    while lo < hi {
        let mid = (lo + hi) // 2
        if tr.cum[mid] >= d {
            hi = mid
        } else {
            lo = mid + 1
        }
    }
    let i = lo
    let seg = tr.cum[i] - tr.cum[i - 1]
    let t = float(tr.ts[i - 1]) + (d - tr.cum[i - 1]) / seg * float(tr.ts[i] - tr.ts[i - 1])
    return f3(t)
}

# Smallest distance from (px, py) to the polyline.
fn nearest(tr: Track, px: float, py: float) -> float {
    let n = len(tr.ts)
    let best = inf
    for i in range(n - 1) {
        let ax = tr.xs[i]
        let ay = tr.ys[i]
        let vx = tr.xs[i + 1] - ax
        let vy = tr.ys[i + 1] - ay
        let wx = px - ax
        let wy = py - ay
        let vv = vx * vx + vy * vy
        let t = 0.0
        if vv > 0.0 {
            t = (wx * vx + wy * vy) / vv
        }
        if t < 0.0 {
            t = 0.0
        }
        if t > 1.0 {
            t = 1.0
        }
        let dx = ax + t * vx - px
        let dy = ay + t * vy - py
        let d = sqrt(dx * dx + dy * dy)
        if d < best {
            best = d
        }
    }
    return best
}

fn main() {
    let tok = read_all().split()
    let p = 0
    let n = int(tok[p])
    p += 1
    let ts: [int] = []
    let xs: [float] = []
    let ys: [float] = []
    let cum: [float] = []
    for i in range(n) {
        ts.append(int(tok[p]))
        xs.append(parse_float(tok[p + 1])!)
        ys.append(parse_float(tok[p + 2])!)
        p += 3
    }
    cum.append(0.0)
    for i in range(1, n) {
        let dx = xs[i] - xs[i - 1]
        let dy = ys[i] - ys[i - 1]
        cum.append(cum[i - 1] + sqrt(dx * dx + dy * dy))
    }
    let tr = Track(ts, xs, ys, cum)

    let q = int(tok[p])
    p += 1
    for _ in range(q) {
        let cmd = tok[p]
        p += 1
        if cmd == "at" {
            let tm = int(tok[p])
            p += 1
            if tm < ts[0] or tm > ts[n - 1] {
                print("outside")
            } else {
                let x, y = pos_at(tr, tm)
                print(f"{f3(x)} {f3(y)}")
            }
        } elif cmd == "travel" {
            let t1 = int(tok[p])
            let t2 = int(tok[p + 1])
            p += 2
            print(f3(dist_upto(tr, t2) - dist_upto(tr, t1)))
        } elif cmd == "after" {
            let d = parse_float(tok[p])!
            p += 1
            print(time_after(tr, d))
        } elif cmd == "near" {
            let px = parse_float(tok[p])!
            let py = parse_float(tok[p + 1])!
            p += 2
            print(f3(nearest(tr, px, py)))
        } else {
            print(f3(cum[n - 1] / float(ts[n - 1] - ts[0])))
        }
    }
}
```