```zepto
fn leap(y: int) -> bool {
    return (y % 4 == 0 and y % 100 != 0) or y % 400 == 0
}

fn ylen(y: int) -> int {
    if leap(y) { return 366 }
    return 365
}

fn mlen(y: int, m: int) -> int {
    if m == 2 {
        if leap(y) { return 29 }
        return 28
    }
    if m == 4 or m == 6 or m == 9 or m == 11 { return 30 }
    return 31
}

fn days_before_year(y: int) -> int {
    let p = y - 1
    return p * 365 + p // 4 - p // 100 + p // 400
}

# Day number: 0 = 0001-01-01, which is a Monday (index 0 = Monday).
fn to_ord(y: int, m: int, d: int) -> int {
    let days = days_before_year(y)
    for i in range(1, m) {
        days += mlen(y, i)
    }
    return days + d - 1
}

fn from_ord(n: int) -> (int, int, int) {
    let c = n // 146097
    let r = n % 146097
    let y = 1 + c * 400
    while r >= ylen(y) {
        r -= ylen(y)
        y += 1
    }
    let m = 1
    while r >= mlen(y, m) {
        r -= mlen(y, m)
        m += 1
    }
    return (y, m, r + 1)
}

fn maxd() -> int {
    return to_ord(9999, 12, 31)
}

fn all_digits(s: str) -> bool {
    if len(s) == 0 { return false }
    for c in s {
        if ord(c) < 48 or ord(c) > 57 { return false }
    }
    return true
}

fn num(s: str) -> int {
    let v = 0
    for c in s {
        v = v * 10 + ord(c) - 48
    }
    return v
}

fn fmt_date(n: int) -> str {
    let y, m, d = from_ord(n)
    return f"{y:04d}-{m:02d}-{d:02d}"
}

fn iso_weeks(y: int) -> int {
    let j = to_ord(y, 1, 1) % 7
    if j == 3 { return 53 }
    if leap(y) and j == 2 { return 53 }
    return 52
}

fn parse_date(s: str) -> int? {
    if len(s) != 10 { return none }
    if s[4] != "-" or s[7] != "-" { return none }
    let ys = s[0:4]
    let ms = s[5:7]
    let ds = s[8:10]
    if not all_digits(ys) or not all_digits(ms) or not all_digits(ds) { return none }
    let y = num(ys)
    let m = num(ms)
    let d = num(ds)
    if y < 1 or y > 9999 { return none }
    if m < 1 or m > 12 { return none }
    if d < 1 or d > mlen(y, m) { return none }
    return to_ord(y, m, d)
}

fn parse_ym(s: str) -> int? {
    if len(s) != 7 { return none }
    if s[4] != "-" { return none }
    let ys = s[0:4]
    let ms = s[5:7]
    if not all_digits(ys) or not all_digits(ms) { return none }
    let y = num(ys)
    let m = num(ms)
    if y < 1 or y > 9999 { return none }
    if m < 1 or m > 12 { return none }
    return y * 100 + m
}

fn parse_iso(s: str) -> int? {
    if len(s) != 10 { return none }
    if s[4] != "-" or s[5] != "W" or s[8] != "-" { return none }
    let ys = s[0:4]
    let ws = s[6:8]
    let ds = s[9:10]
    if not all_digits(ys) or not all_digits(ws) or not all_digits(ds) { return none }
    let y = num(ys)
    let w = num(ws)
    let d = num(ds)
    if y < 1 or y > 9999 { return none }
    if d < 1 or d > 7 { return none }
    if w < 1 or w > iso_weeks(y) { return none }
    let jan4 = to_ord(y, 1, 4)
    let mon1 = jan4 - jan4 % 7
    return mon1 + (w - 1) * 7 + (d - 1)
}

fn fmt_iso(o: int) -> str {
    let wd = o % 7
    let th = o - wd + 3
    let ty, tm, td = from_ord(th)
    let doy = th - to_ord(ty, 1, 1) + 1
    let w = 1 + (doy - 1) // 7
    return f"{ty:04d}-W{w:02d}-{wd + 1}"
}

fn parse_number(s: str) -> int? {
    let body = s
    let neg = false
    if len(s) > 0 and s[0] == "-" {
        neg = true
        body = s[1:]
    }
    if len(body) < 1 or len(body) > 7 { return none }
    if not all_digits(body) { return none }
    let v = num(body)
    if neg { return -v }
    return v
}

# Number of weekdays (Mon-Fri) among day numbers in [0, n).
fn wb(n: int) -> int {
    return (n // 7) * 5 + min(n % 7, 5)
}

fn handle(t: [str], hols: {int}) -> str {
    let names = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    let wds = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    let ks = ["1", "2", "3", "4", "5", "-1", "-2", "-3", "-4", "-5"]
    let cmd = t[0]
    let n = len(t) - 1

    if cmd == "valid" {
        if n != 1 { return "ERROR bad query" }
        if parse_date(t[1]) == none { return "NO" }
        return "YES"
    }

    if cmd == "weekday" {
        if n != 1 { return "ERROR bad query" }
        let o = parse_date(t[1])
        if o == none { return "ERROR invalid date" }
        let v = o!
        return names[v % 7]
    }

    if cmd == "add" {
        if n != 2 { return "ERROR bad query" }
        let o = parse_date(t[1])
        if o == none { return "ERROR invalid date" }
        let k = parse_number(t[2])
        if k == none { return "ERROR bad number" }
        let base = o!
        let r = base + k!
        if r < 0 or r > maxd() { return "ERROR out of range" }
        return fmt_date(r)
    }

    if cmd == "diff" {
        if n != 2 { return "ERROR bad query" }
        let a = parse_date(t[1])
        let b = parse_date(t[2])
        if a == none or b == none { return "ERROR invalid date" }
        let x = a!
        let y = b!
        return str(y - x)
    }

    if cmd == "addmonths" {
        if n != 2 { return "ERROR bad query" }
        let o = parse_date(t[1])
        if o == none { return "ERROR invalid date" }
        let k = parse_number(t[2])
        if k == none { return "ERROR bad number" }
        let y, m, d = from_ord(o!)
        let total = y * 12 + (m - 1) + k!
        let ty = total // 12
        let tm = total % 12 + 1
        if ty < 1 or ty > 9999 { return "ERROR out of range" }
        let td = min(d, mlen(ty, tm))
        return fmt_date(to_ord(ty, tm, td))
    }

    if cmd == "isoweek" {
        if n != 1 { return "ERROR bad query" }
        let o = parse_date(t[1])
        if o == none { return "ERROR invalid date" }
        return fmt_iso(o!)
    }

    if cmd == "fromiso" {
        if n != 1 { return "ERROR bad query" }
        let r = parse_iso(t[1])
        if r == none { return "ERROR invalid date" }
        let v = r!
        if v > maxd() { return "ERROR out of range" }
        return fmt_date(v)
    }

    if cmd == "nth" {
        if n != 3 { return "ERROR bad query" }
        if not (t[1] in ks) { return "ERROR bad number" }
        if not (t[2] in wds) { return "ERROR bad weekday" }
        let ym = parse_ym(t[3])
        if ym == none { return "ERROR invalid date" }
        let k = parse_number(t[1])
        let kv = k!
        let w = wds.index(t[2])
        let yv = ym! // 100
        let mv = ym! % 100
        let f = to_ord(yv, mv, 1)
        let ln = mlen(yv, mv)
        if kv > 0 {
            let first = f + (w - f % 7 + 7) % 7
            let cand1 = first + 7 * (kv - 1)
            if cand1 >= f + ln { return "NONE" }
            return fmt_date(cand1)
        }
        let last = f + ln - 1
        let back = (last % 7 - w + 7) % 7
        let cand2 = last - back + 7 * (kv + 1)
        if cand2 < f { return "NONE" }
        return fmt_date(cand2)
    }

    if cmd == "workdays" {
        if n != 2 { return "ERROR bad query" }
        let a = parse_date(t[1])
        let b = parse_date(t[2])
        if a == none or b == none { return "ERROR invalid date" }
        let lo = min(a!, b!)
        let hi = max(a!, b!)
        let cnt = wb(hi + 1) - wb(lo)
        for h in hols {
            if h >= lo and h <= hi and h % 7 < 5 {
                cnt -= 1
            }
        }
        return str(cnt)
    }

    if cmd == "holiday" {
        if n != 1 { return "ERROR bad query" }
        let o = parse_date(t[1])
        if o == none { return "ERROR invalid date" }
        hols.add(o!)
        return "OK"
    }

    return "ERROR bad query"
}

fn main() {
    let hols: {int} = set()
    for line in read_lines() {
        let t = line.split()
        if len(t) == 0 { continue }
        print(handle(t, hols))
    }
}
```