This reads all tokens at once, builds cumulative path lengths, and answers each query with a binary search over times or distances. `near` scans every segment, which is fast enough for 50 queries. I haven't compiled it, so it is untested.

```zepto
fn fmt(x: float) -> str {
    let s = f"{x:.3f}"
    if s == "-0.000" { return "0.000" }
    return s
}

# largest i with ts[i] <= t, assuming ts[0] <= t <= ts[n-1]; result in [0, n-2]
fn seg_at(ts: [int], t: int) -> int {
    let lo = 0
    let hi = len(ts) - 1
    while hi - lo > 1 {
        let mid = (lo + hi) // 2
        if ts[mid] <= t { lo = mid } else { hi = mid }
    }
    return lo
}

fn cumlen(ts: [int], cum: [float], t: int) -> float {
    let n = len(ts)
    if t <= ts[0] { return 0.0 }
    if t >= ts[n - 1] { return cum[n - 1] }
    let i = seg_at(ts, t)
    let f = float(t - ts[i]) / float(ts[i + 1] - ts[i])
    return cum[i] + (cum[i + 1] - cum[i]) * f
}

fn main() {
    let toks = read_all().split()
    let n = int(toks[0])
    let ts: [int] = []
    let xs: [float] = []
    let ys: [float] = []
    let p = 1
    for i in range(n) {
        ts.append(int(toks[p]))
        xs.append(parse_float(toks[p + 1])!)
        ys.append(parse_float(toks[p + 2])!)
        p += 3
    }
    let cum: [float] = [0.0]
    for i in range(n - 1) {
        let dx = xs[i + 1] - xs[i]
        let dy = ys[i + 1] - ys[i]
        cum.append(cum[i] + sqrt(dx * dx + dy * dy))
    }
    let total = cum[n - 1]

    let q = int(toks[p])
    p += 1
    for qi in range(q) {
        let cmd = toks[p]
        p += 1
        if cmd == "at" {
            let t = int(toks[p])
            p += 1
            if t < ts[0] or t > ts[n - 1] {
                print("outside")
            } else {
                let i = seg_at(ts, t)
                let f = float(t - ts[i]) / float(ts[i + 1] - ts[i])
                let x = xs[i] + (xs[i + 1] - xs[i]) * f
                let y = ys[i] + (ys[i + 1] - ys[i]) * f
                print(fmt(x) + " " + fmt(y))
            }
        } elif cmd == "travel" {
            let t1 = int(toks[p])
            let t2 = int(toks[p + 1])
            p += 2
            let d = cumlen(ts, cum, t2) - cumlen(ts, cum, t1)
            print(fmt(d))
        } elif cmd == "after" {
            let d = parse_float(toks[p])!
            p += 1
            if total < d {
                print("never")
            } else {
                # smallest j with cum[j] >= d
                let lo = 0
                let hi = n - 1
                while lo < hi {
                    let mid = (lo + hi) // 2
                    if cum[mid] >= d { hi = mid } else { lo = mid + 1 }
                }
                let j = lo
                if j == 0 {
                    print(fmt(float(ts[0])))
                } else {
                    let i = j - 1
                    let f = (d - cum[i]) / (cum[j] - cum[i])
                    let tm = float(ts[i]) + f * float(ts[j] - ts[i])
                    print(fmt(tm))
                }
            }
        } elif cmd == "near" {
            let px = parse_float(toks[p])!
            let py = parse_float(toks[p + 1])!
            p += 2
            let best = inf
            for i in range(n - 1) {
                let ax = xs[i]
                let ay = ys[i]
                let dx = xs[i + 1] - ax
                let dy = ys[i + 1] - ay
                let l2 = dx * dx + dy * dy
                let cx = ax
                let cy = ay
                if l2 > 0.0 {
                    let tt = ((px - ax) * dx + (py - ay) * dy) / l2
                    if tt < 0.0 { tt = 0.0 }
                    if tt > 1.0 { tt = 1.0 }
                    cx = ax + tt * dx
                    cy = ay + tt * dy
                }
                let ex = px - cx
                let ey = py - cy
                let d = sqrt(ex * ex + ey * ey)
                if d < best { best = d }
            }
            print(fmt(best))
        } elif cmd == "speed" {
            let v = total / float(ts[n - 1] - ts[0])
            print(fmt(v))
        }
    }
}
```