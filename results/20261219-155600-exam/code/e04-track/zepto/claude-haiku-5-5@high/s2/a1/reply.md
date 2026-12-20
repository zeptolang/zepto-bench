```zepto
struct Track {
    ts: [int]
    xs: [float]
    ys: [float]
    cum: [float]
}

fn show(x: float) -> str {
    let s = f"{x:.3f}"
    if s == "-0.000" { return "0.000" }
    return s
}

# Index i with ts[i] <= t, for t in [ts[0], ts[n-1]].
fn seg_index(tr: Track, t: int) -> int {
    let lo = 0
    let hi = len(tr.ts) - 1
    while hi - lo > 1 {
        let mid = (lo + hi) // 2
        if tr.ts[mid] <= t {
            lo = mid
        } else {
            hi = mid
        }
    }
    return lo
}

# Position at time t, assuming ts[0] <= t <= ts[n-1].
fn position(tr: Track, t: int) -> (float, float) {
    let i = seg_index(tr, t)
    let f = float(t - tr.ts[i]) / float(tr.ts[i + 1] - tr.ts[i])
    let x = tr.xs[i] + (tr.xs[i + 1] - tr.xs[i]) * f
    let y = tr.ys[i] + (tr.ys[i + 1] - tr.ys[i]) * f
    return (x, y)
}

# Distance travelled from the first point up to time t.
fn travelled(tr: Track, t: int) -> float {
    let n = len(tr.ts)
    if t <= tr.ts[0] { return 0.0 }
    if t >= tr.ts[n - 1] { return tr.cum[n - 1] }
    let i = seg_index(tr, t)
    let f = float(t - tr.ts[i]) / float(tr.ts[i + 1] - tr.ts[i])
    return tr.cum[i] + (tr.cum[i + 1] - tr.cum[i]) * f
}

fn after(tr: Track, d: float) -> str {
    let n = len(tr.cum)
    if d <= 0.0 { return show(float(tr.ts[0])) }
    if d > tr.cum[n - 1] { return "never" }
    # smallest j with cum[j] >= d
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
    let j = lo
    let seg = tr.cum[j] - tr.cum[j - 1]
    let t = float(tr.ts[j - 1]) + float(tr.ts[j] - tr.ts[j - 1]) * (d - tr.cum[j - 1]) / seg
    return show(t)
}

fn near(tr: Track, px: float, py: float) -> float {
    let n = len(tr.ts)
    let best = inf
    for i in range(n - 1) {
        let ax = tr.xs[i]
        let ay = tr.ys[i]
        let dx = tr.xs[i + 1] - ax
        let dy = tr.ys[i + 1] - ay
        let l2 = dx * dx + dy * dy
        let s = 0.0
        if l2 > 0.0 {
            s = ((px - ax) * dx + (py - ay) * dy) / l2
            if s < 0.0 { s = 0.0 }
            if s > 1.0 { s = 1.0 }
        }
        let cx = ax + dx * s - px
        let cy = ay + dy * s - py
        let d = sqrt(cx * cx + cy * cy)
        if d < best { best = d }
    }
    return best
}

fn main() {
    let tokens = read_all().split()
    let n = int(tokens[0])
    let ts: [int] = []
    let xs: [float] = []
    let ys: [float] = []
    let cum: [float] = []
    let p = 1
    for _ in range(n) {
        ts.append(int(tokens[p]))
        xs.append(parse_float(tokens[p + 1])!)
        ys.append(parse_float(tokens[p + 2])!)
        p += 3
    }
    cum.append(0.0)
    for i in range(n - 1) {
        let dx = xs[i + 1] - xs[i]
        let dy = ys[i + 1] - ys[i]
        cum.append(cum[i] + sqrt(dx * dx + dy * dy))
    }
    let tr = Track(ts, xs, ys, cum)

    let q = int(tokens[p])
    p += 1
    for _ in range(q) {
        let kind = tokens[p]
        if kind == "at" {
            let t = int(tokens[p + 1])
            p += 2
            if t < ts[0] or t > ts[n - 1] {
                print("outside")
            } else {
                let x, y = position(tr, t)
                print(show(x) + " " + show(y))
            }
        } elif kind == "travel" {
            let t1 = int(tokens[p + 1])
            let t2 = int(tokens[p + 2])
            p += 3
            print(show(travelled(tr, t2) - travelled(tr, t1)))
        } elif kind == "after" {
            let d = parse_float(tokens[p + 1])!
            p += 2
            print(after(tr, d))
        } elif kind == "near" {
            let x = parse_float(tokens[p + 1])!
            let y = parse_float(tokens[p + 2])!
            p += 3
            print(show(near(tr, x, y)))
        } else {
            # speed
            p += 1
            let total = cum[n - 1]
            let dur = float(ts[n - 1] - ts[0])
            print(show(total / dur))
        }
    }
}
```