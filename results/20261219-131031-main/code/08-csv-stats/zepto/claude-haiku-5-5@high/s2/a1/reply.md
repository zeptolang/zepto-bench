The program reads the whole input, appends a final newline if it is missing, and parses it byte by byte. Quoted fields handle `""` and embedded commas and newlines. Each column is then classified as empty, int, or text. I haven't compiled it, so the code relies on the Zepto reference sheet's behaviour for `range` with two arguments, `join`, and `break` inside nested loops.

```zepto
# CSV column stats

fn is_int(v: str) -> bool {
    let bs = v.bytes()
    let n = len(bs)
    if n == 0 { return false }
    let i = 0
    if bs[0] == 45 { i = 1 }
    if i >= n { return false }
    while i < n {
        if bs[i] < 48 or bs[i] > 57 { return false }
        i += 1
    }
    return true
}

fn to_num(v: str) -> int {
    let bs = v.bytes()
    let neg = false
    let i = 0
    let x = 0
    if bs[0] == 45 {
        neg = true
        i = 1
    }
    while i < len(bs) {
        x = x * 10 + (bs[i] - 48)
        i += 1
    }
    if neg { return -x }
    return x
}

fn main() {
    let s = read_all()
    if not s.endswith("\n") {
        s = s + "\n"
    }
    let bs = s.bytes()
    let n = len(bs)
    let records: [[str]] = []
    let row: [str] = []
    let buf: [str] = []
    let i = 0
    while i < n {
        if bs[i] == 34 {
            i += 1
            while i < n {
                if bs[i] == 34 {
                    if i + 1 < n and bs[i + 1] == 34 {
                        buf.append("\"")
                        i += 2
                    } else {
                        i += 1
                        break
                    }
                } else {
                    buf.append(chr(bs[i]))
                    i += 1
                }
            }
        } else {
            while i < n and bs[i] != 44 and bs[i] != 10 {
                buf.append(chr(bs[i]))
                i += 1
            }
        }
        row.append("".join(buf))
        buf.clear()
        if i >= n {
            records.append(row)
            break
        }
        if bs[i] == 44 {
            i += 1
        } else {
            records.append(row)
            row = []
            i += 1
        }
    }

    let header = records[0]
    let ncols = len(header)
    let nrec = len(records)
    for c in range(ncols) {
        let cnt = 0
        let all_int = true
        let mn = 0
        let mx = 0
        let sm = 0
        let maxlen = 0
        for r in range(1, nrec) {
            let v = records[r][c]
            let l = len(v)
            if l > maxlen { maxlen = l }
            if l > 0 {
                cnt += 1
                if is_int(v) {
                    let x = to_num(v)
                    if cnt == 1 or x < mn { mn = x }
                    if cnt == 1 or x > mx { mx = x }
                    sm += x
                } else {
                    all_int = false
                }
            }
        }
        let h = header[c]
        if cnt == 0 {
            print(f"{h}: empty")
        } elif all_int {
            print(f"{h}: int count={cnt} min={mn} max={mx} sum={sm}")
        } else {
            print(f"{h}: text count={cnt} maxlen={maxlen}")
        }
    }
}
```