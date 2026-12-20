```zepto
# CSV column stats

fn is_int(v: str) -> bool {
    let n = len(v)
    if n == 0 { return false }
    let start = 0
    if v[0] == "-" { start = 1 }
    if start >= n { return false }
    for i in range(start, n) {
        let c = v[i]
        if c < "0" or c > "9" { return false }
    }
    return true
}

fn parse_csv(s: str) -> [[str]] {
    let rows: [[str]] = []
    let n = len(s)
    let i = 0
    let row: [str] = []
    while i < n {
        if s[i] == "\"" {
            let parts: [str] = []
            i += 1
            while i < n {
                let c = s[i]
                if c == "\"" {
                    if i + 1 < n and s[i + 1] == "\"" {
                        parts.append("\"")
                        i += 2
                    } else {
                        i += 1
                        break
                    }
                } else {
                    parts.append(c)
                    i += 1
                }
            }
            row.append("".join(parts))
        } else {
            let start = i
            while i < n and s[i] != "," and s[i] != "\n" {
                i += 1
            }
            row.append(s[start:i])
        }
        if i < n {
            if s[i] == "," {
                i += 1
            } else {
                i += 1
                rows.append(row)
                row = []
            }
        }
    }
    if len(row) > 0 { rows.append(row) }
    return rows
}

fn main() {
    let rows = parse_csv(read_all())
    if len(rows) == 0 { return }
    let header = rows[0]
    let k = len(header)
    let data = rows[1:]
    let cnt: [int] = []
    let allint: [bool] = []
    let mn: [int] = []
    let mx: [int] = []
    let sm: [int] = []
    let ml: [int] = []
    for j in range(k) {
        cnt.append(0)
        allint.append(true)
        mn.append(0)
        mx.append(0)
        sm.append(0)
        ml.append(0)
    }
    for row in data {
        for j in range(k) {
            let v = row[j] if j < len(row) else ""
            let l = len(v)
            if l == 0 { continue }
            cnt[j] += 1
            if l > ml[j] { ml[j] = l }
            if allint[j] {
                if is_int(v) {
                    let x = int(v)
                    if cnt[j] == 1 {
                        mn[j] = x
                        mx[j] = x
                    }
                    if x < mn[j] { mn[j] = x }
                    if x > mx[j] { mx[j] = x }
                    sm[j] += x
                } else {
                    allint[j] = false
                }
            }
        }
    }
    for j in range(k) {
        let h = header[j]
        let c = cnt[j]
        if c == 0 {
            print(f"{h}: empty")
        } elif allint[j] {
            let lo = mn[j]
            let hi = mx[j]
            let total = sm[j]
            print(f"{h}: int count={c} min={lo} max={hi} sum={total}")
        } else {
            let m = ml[j]
            print(f"{h}: text count={c} maxlen={m}")
        }
    }
}
```