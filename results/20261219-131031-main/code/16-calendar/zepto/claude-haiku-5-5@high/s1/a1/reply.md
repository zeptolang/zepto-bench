```zepto
fn isdig(c: str) -> bool {
    return c >= "0" and c <= "9"
}

fn all_digits(s: str, a: int, b: int) -> bool {
    for i in range(a, b) {
        if not isdig(s[i]) { return false }
    }
    return true
}

fn dval(s: str, a: int, b: int) -> int {
    let v = 0
    for i in range(a, b) {
        v = v * 10 + ord(s[i]) - 48
    }
    return v
}

fn maxd() -> int {
    return 3652059
}

fn is_leap(y: int) -> bool {
    return y % 4 == 0 and (y % 100 != 0 or y % 400 == 0)
}

fn mlen(y: int, m: int) -> int {
    if m == 2 {
        if is_leap(y) { return 29 }
        return 28
    }
    if m == 4 or m == 6 or m == 9 or m == 11 { return 30 }
    return 31
}

fn days_before(y: int) -> int {
    let p = y - 1
    return p * 365 + p // 4 - p // 100 + p // 400
}

fn ord_of(y: int, m: int, d: int) -> int {
    let cum = 0
    for i in range(1, m) {
        cum += mlen(y, i)
    }
    return days_before(y) + cum + d
}

fn to_ymd(n: int) -> (int, int, int) {
    let y = (n - 1) * 400 // 146097 + 1
    while days_before(y + 1) < n {
        y += 1
    }
    while days_before(y) >= n {
        y -= 1
    }
    let doy = n - days_before(y)
    let m = 1
    while doy > mlen(y, m) {
        doy -= mlen(y, m)
        m += 1
    }
    return (y, m, doy)
}

fn fmt(n: int) -> str {
    let y, m, d = to_ymd(n)
    return f"{y:04d}-{m:02d}-{d:02d}"
}

fn mon1(y: int) -> int {
    let j4 = ord_of(y, 1, 4)
    return j4 - (j4 - 1) % 7
}

fn weeks_in(y: int) -> int {
    let wd = (ord_of(y, 1, 1) - 1) % 7
    if wd == 3 or (wd == 2 and is_leap(y)) { return 53 }
    return 52
}

fn isoweek(n: int) -> str {
    let w = (n - 1) % 7
    let t = n - w + 3
    let ty, tm, td = to_ymd(t)
    let doy = t - days_before(ty)
    let wk = 1 + (doy - 1) // 7
    let iwd = w + 1
    return f"{ty:04d}-W{wk:02d}-{iwd}"
}

fn valid_ymd(y: int, m: int, d: int) -> int {
    if y < 1 or y > 9999 { return 0 }
    if m < 1 or m > 12 { return 0 }
    if d < 1 or d > mlen(y, m) { return 0 }
    return ord_of(y, m, d)
}

fn parse_ymd(s: str) -> int {
    if len(s) != 10 { return 0 }
    if s[4] != "-" or s[7] != "-" { return 0 }
    if not all_digits(s, 0, 4) or not all_digits(s, 5, 7) or not all_digits(s, 8, 10) { return 0 }
    return valid_ymd(dval(s, 0, 4), dval(s, 5, 7), dval(s, 8, 10))
}

fn parse_month(s: str) -> int {
    if len(s) != 7 { return 0 }
    if s[4] != "-" { return 0 }
    if not all_digits(s, 0, 4) or not all_digits(s, 5, 7) { return 0 }
    let y = dval(s, 0, 4)
    let m = dval(s, 5, 7)
    if y < 1 or y > 9999 { return 0 }
    if m < 1 or m > 12 { return 0 }
    return ord_of(y, m, 1)
}

fn parse_iso(s: str) -> int {
    if len(s) != 10 { return 0 }
    if s[4] != "-" or s[5] != "W" or s[8] != "-" { return 0 }
    if not all_digits(s, 0, 4) or not all_digits(s, 6, 8) or not all_digits(s, 9, 10) { return 0 }
    let y = dval(s, 0, 4)
    let w = dval(s, 6, 8)
    let d = dval(s, 9, 10)
    if y < 1 or y > 9999 { return 0 }
    if d < 1 or d > 7 { return 0 }
    if w < 1 or w > weeks_in(y) { return 0 }
    return mon1(y) + 7 * (w - 1) + (d - 1)
}

fn num_start(s: str) -> int {
    if len(s) > 0 and s[0] == "-" { return 1 }
    return 0
}

fn num_ok(s: str) -> bool {
    let st = num_start(s)
    let nd = len(s) - st
    if nd < 1 or nd > 7 { return false }
    return all_digits(s, st, len(s))
}

fn num_val(s: str) -> int {
    let st = num_start(s)
    let v = dval(s, st, len(s))
    if st == 1 { return -v }
    return v
}

fn count_ok(s: str) -> bool {
    return s in ["1", "2", "3", "4", "5", "-1", "-2", "-3", "-4", "-5"]
}

fn wd_index(s: str) -> int {
    let names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    for i, nm in enumerate(names) {
        if nm == s { return i }
    }
    return -1
}

fn wk_upto(n: int) -> int {
    return 5 * (n // 7) + min(n % 7, 5)
}

fn tokenize(line: str) -> [str] {
    let toks: [str] = []
    let cur = ""
    for c in line {
        if c == " " or c == "\t" {
            if cur != "" {
                toks.append(cur)
                cur = ""
            }
        } else {
            cur += c
        }
    }
    if cur != "" { toks.append(cur) }
    return toks
}

fn process(t: [str], hols: {int}) -> str {
    let cmd = t[0]
    let na = len(t) - 1

    if cmd == "valid" {
        if na != 1 { return "ERROR bad query" }
        if parse_ymd(t[1]) == 0 { return "NO" }
        return "YES"
    }

    if cmd == "weekday" {
        if na != 1 { return "ERROR bad query" }
        let n = parse_ymd(t[1])
        if n == 0 { return "ERROR invalid date" }
        let names = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
        return names[(n - 1) % 7]
    }

    if cmd == "add" {
        if na != 2 { return "ERROR bad query" }
        let n = parse_ymd(t[1])
        if n == 0 { return "ERROR invalid date" }
        if not num_ok(t[2]) { return "ERROR bad number" }
        let r = n + num_val(t[2])
        if r < 1 or r > maxd() { return "ERROR out of range" }
        return fmt(r)
    }

    if cmd == "diff" {
        if na != 2 { return "ERROR bad query" }
        let a = parse_ymd(t[1])
        if a == 0 { return "ERROR invalid date" }
        let b = parse_ymd(t[2])
        if b == 0 { return "ERROR invalid date" }
        return str(b - a)
    }

    if cmd == "addmonths" {
        if na != 2 { return "ERROR bad query" }
        let n = parse_ymd(t[1])
        if n == 0 { return "ERROR invalid date" }
        if not num_ok(t[2]) { return "ERROR bad number" }
        let y, m, d = to_ymd(n)
        let total = y * 12 + (m - 1) + num_val(t[2])
        let ny = total // 12
        let nm = total % 12 + 1
        if ny < 1 or ny > 9999 { return "ERROR out of range" }
        let nd = min(d, mlen(ny, nm))
        return fmt(ord_of(ny, nm, nd))
    }

    if cmd == "isoweek" {
        if na != 1 { return "ERROR bad query" }
        let n = parse_ymd(t[1])
        if n == 0 { return "ERROR invalid date" }
        return isoweek(n)
    }

    if cmd == "fromiso" {
        if na != 1 { return "ERROR bad query" }
        let n = parse_iso(t[1])
        if n == 0 { return "ERROR invalid date" }
        if n > maxd() { return "ERROR out of range" }
        return fmt(n)
    }

    if cmd == "nth" {
        if na != 3 { return "ERROR bad query" }
        if not count_ok(t[1]) { return "ERROR bad number" }
        let wd = wd_index(t[2])
        if wd < 0 { return "ERROR bad weekday" }
        let f = parse_month(t[3])
        if f == 0 { return "ERROR invalid date" }
        let k = num_val(t[1])
        let y, m, d = to_ymd(f)
        let w0 = (f - 1) % 7
        let fo = 1 + (wd - w0) % 7
        let cnt = (mlen(y, m) - fo) // 7 + 1
        if k > 0 {
            if k > cnt { return "NONE" }
            return fmt(f + fo - 1 + 7 * (k - 1))
        }
        let kk = -k
        if kk > cnt { return "NONE" }
        return fmt(f + fo - 1 + 7 * (cnt - kk))
    }

    if cmd == "workdays" {
        if na != 2 { return "ERROR bad query" }
        let a = parse_ymd(t[1])
        if a == 0 { return "ERROR invalid date" }
        let b = parse_ymd(t[2])
        if b == 0 { return "ERROR invalid date" }
        let lo = min(a, b)
        let hi = max(a, b)
        let cnt = wk_upto(hi) - wk_upto(lo - 1)
        for h in hols {
            if h >= lo and h <= hi and (h - 1) % 7 < 5 {
                cnt -= 1
            }
        }
        return str(cnt)
    }

    if cmd == "holiday" {
        if na != 1 { return "ERROR bad query" }
        let n = parse_ymd(t[1])
        if n == 0 { return "ERROR invalid date" }
        hols.add(n)
        return "OK"
    }

    return "ERROR bad query"
}

fn main() {
    let hols: {int} = set()
    for line in read_lines() {
        let toks = tokenize(line)
        if len(toks) == 0 { continue }
        print(process(toks, hols))
    }
}
```