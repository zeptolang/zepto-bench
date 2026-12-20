```zepto
# Interval merge: sort by left endpoint, then sweep and extend the current merged interval
# whenever the next interval overlaps or touches it.

fn main() {
    let data = read_all().split()
    if len(data) == 0 {
        print(0)
        print(0)
        return
    }
    let n = int(data[0])
    let ivs: [(int, int)] = []
    for i in range(n) {
        let l = int(data[1 + 2 * i])
        let r = int(data[2 + 2 * i])
        ivs.append((l, r))
    }
    ivs.sort(key=p => p[0])

    let ls: [int] = []
    let rs: [int] = []
    for p in ivs {
        let l = p[0]
        let r = p[1]
        if len(ls) > 0 and l <= rs[len(rs) - 1] {
            if r > rs[len(rs) - 1] {
                rs[len(rs) - 1] = r
            }
        } else {
            ls.append(l)
            rs.append(r)
        }
    }

    print(len(ls))
    let total = 0
    for i in range(len(ls)) {
        print(ls[i], rs[i])
        total += rs[i] - ls[i]
    }
    print(total)
}
```