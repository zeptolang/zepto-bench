The approach: read all tokens, sort the intervals by left endpoint, then sweep once, extending the last merged interval whenever the next one starts at or before its right end. Intervals that only touch (like `[1,3)` and `[3,5)`) merge because the check is `<=`. Sums stay within `int` since the union length is at most 2·10^18.

```zepto
fn main() {
    let data = read_all().split()
    let n = int(data[0])
    let pairs: [(int, int)] = []
    for i in range(n) {
        let l = int(data[1 + 2 * i])
        let r = int(data[2 + 2 * i])
        pairs.append((l, r))
    }
    pairs.sort(key=p => p[0])
    let merged: [(int, int)] = []
    for p in pairs {
        let l = p[0]
        let r = p[1]
        let k = len(merged)
        if k > 0 and l <= merged[k - 1][1] {
            let cl = merged[k - 1][0]
            let cr = merged[k - 1][1]
            if r > cr {
                merged[k - 1] = (cl, r)
            }
        } else {
            merged.append((l, r))
        }
    }
    print(len(merged))
    let total = 0
    for m in merged {
        print(m[0], m[1])
        total += m[1] - m[0]
    }
    print(total)
}
```