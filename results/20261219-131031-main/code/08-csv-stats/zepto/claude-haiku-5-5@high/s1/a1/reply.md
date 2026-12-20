This is a single-pass CSV parser that handles quoted fields, `""` escapes, and newlines inside quotes. It then computes the per-column statistics. I haven't compiled it, so it's untested against the Zepto toolchain.

```zepto
# Check whether a value matches ^-?[0-9]+$
fn is_int(v: str) -> bool {
    let n = len(v)
    if n == 0 { return false }
    let start = 0
    if v[0] == "-" { start = 1 }
    if start >= n { return false }
    for k in range(start, n) {
        let c = v[k]
        if c < "0" or c > "9" { return false }
    }
    return true
}

# Parse the whole CSV text into records (lists of unquoted fields).
fn parse_csv(s: str) -> [[str]] {
    let records: [[str]] = []
    let row: [str] = []
    let buf: [str] = []
    let inq = false
    let n = len(s)
    let i = 0
    while i < n {
        let c = s[i]
        if inq {
            if c == "\"" {
                if i + 1 < n and s[i + 1] == "\"" {
                    buf.append("\"")
                    i += 2
                } else {
                    inq = false
                    i += 1
                }
            } else {
                buf.append(c)
                i += 1
            }
        } else {
            if c == "\"" {
                inq = true
                i += 1
            } elif c == "," {
                row.append("".join(buf))
                buf.clear()
                i += 1
            } elif c == "\n" {
                row.append("".join(buf))
                buf.clear()
                records.append(row)
                row = []
                i += 1
            } else {
                buf.append(c)
                i += 1
            }
        }
    }
    if n > 0 and s[n - 1] != "\n" {
        row.append("".join(buf))
        buf.clear()
        records.append(row)
    }
    return records
}

fn main() {
    let records = parse_csv(read_all())
    if len(records) == 0 { return }
    let header = records[0]
    let k = len(header)

    let cnt: [int] = []
    let allint: [bool] = []
    let mn: [int] = []
    let mx: [int] = []
    let sm: [int] = []
    let maxl: [int] = []
    for j in range(k) {
        cnt.append(0)
        allint.append(true)
        mn.append(9223372036854775807)
        mx.append(-9223372036854775807)
        sm.append(0)
        maxl.append(0)
    }

    for r in range(1, len(records)) {
        let row = records[r]
        for j in range(k) {
            let v = row[j]
            let ln = len(v)
            if ln > maxl[j] { maxl[j] = ln }
            if ln > 0 {
                cnt[j] = cnt[j] + 1
                if allint[j] {
                    if is_int(v) {
                        let x = int(v)
                        if x < mn[j] { mn[j] = x }
                        if x > mx[j] { mx[j] = x }
                        sm[j] = sm[j] + x
                    } else {
                        allint[j] = false
                    }
                }
            }
        }
    }

    for j in range(k) {
        let h = header[j]
        if cnt[j] == 0 {
            print(f"{h}: empty")
        } elif allint[j] {
            print(f"{h}: int count={cnt[j]} min={mn[j]} max={mx[j]} sum={sm[j]}")
        } else {
            print(f"{h}: text count={cnt[j]} maxlen={maxl[j]}")
        }
    }
}
```