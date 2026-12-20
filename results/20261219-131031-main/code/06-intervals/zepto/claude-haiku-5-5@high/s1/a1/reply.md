This reads all tokens at once, sorts the intervals by `(l, r)`, and merges any interval whose `l` is at or before the current block's `r`. Sums fit in `int`, since the union lies within a range of 2·10^18.

```zepto
fn main() {
    let tokens = read_all().split()
    let n = 0
    if len(tokens) > 0 {
        n = int(tokens[0])
    }
    let iv: [(int, int)] = []
    for i in range(n) {
        iv.append((int(tokens[1 + 2 * i]), int(tokens[2 + 2 * i])))
    }
    iv.sort()

    let ls: [int] = []
    let rs: [int] = []
    for p in iv {
        let l, r = p
        let k = len(ls)
        if k > 0 and l <= rs[k - 1] {
            if r > rs[k - 1] {
                rs[k - 1] = r
            }
        } else {
            ls.append(l)
            rs.append(r)
        }
    }

    let m = len(ls)
    let total = 0
    for i in range(m) {
        total += rs[i] - ls[i]
    }

    print(m)
    for i in range(m) {
        print(f"{ls[i]} {rs[i]}")
    }
    print(total)
}
```