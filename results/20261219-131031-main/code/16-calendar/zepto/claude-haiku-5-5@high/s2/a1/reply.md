```zepto
# Calendar calculator: Gregorian dates 0001-01-01 .. 9999-12-31.
# Dates are converted to ordinals: 0 = 0001-01-01 (a Monday), and ordinal % 7 gives 0 = Monday.

fn is_leap(y: int) -> bool {
    return (y % 4 == 0 and y % 100 != 0) or y % 400 == 0
}

fn dim(y: int, m: int) -> int {
    if m == 2 {
        if is_leap(y) { return 29 }
        return 28
    }
    if m == 4 or m == 6 or m == 9 or m == 11 { return 30 }
    return 31
}

fn days_before_year(y: int) -> int {
    let p = y - 1
    return p * 365 + p // 4 - p // 100 + p // 400
}

fn maxord() -> int {
    return days_before_year(10000) - 1
}

fn ord_of(y: int, m: int, d: int) -> int {
    let n = days_before_year(y)
    let mm = 1
    while mm < m {
        n += dim(y, mm)
        mm += 1
    }
    return n + d - 1
}

fn year_of(n: int) -> int {
    let y = n * 400 // 146097 + 1
    while y > 1 and days_before_year(y) > n {
        y -= 1
    }
    while days_before_year(y + 1) <= n {
        y += 1
    }
    return y
}

fn from_ord(n: int) -> [int] {
    let y = year_of(n)
    let rem = n - days_before_year(y)
    let m = 1
    while rem >= dim(y, m) {
        rem -= dim(y, m)
        m += 1
    }
    return [y, m, rem + 1]
}

fn fmt_date(y: int, m: int, d: int) -> str {
    return f"{y:04d}-{m:02d}-{d:02d}"
}

fn dstr(n: int) -> str {
    let r = from_ord(n)
    return fmt_date(r[0], r[1], r[2])
}

fn weeks_in(y: int) -> int {
    let jan1 = days_before_year(y) % 7
    if jan1 == 3 { return 53 }
    if jan1 == 2 and is_leap(y) { return 53 }
    return 52
}

# returns [iso_year, iso_week, iso_weekday]
fn iso_of(n: int) -> [int] {
    let wd = n % 7
    let t = n - wd + 3
    let ty = year_of(t)
    let w = 1 + (t - days_before_year(ty)) // 7
    return [ty, w, wd + 1]
}

fn iso_to_ord(y: int, w: int, d: int) -> int {
    let jan4 = days_before_year(y) + 3
    let mon1 = jan4 - jan4 % 7
    return mon1 + 7 * (w - 1) + (d - 1)
}

# k > 0: k-th weekday w in month; k < 0: |k|-th from the end. Returns -1 if none.
fn nth_day(k: int, w: int, y: int, m: int) -> int {
    let f = ord_of(y, m, 1)
    let ml = dim(y, m)
    if k > 0 {
        let off = (w - f % 7 + 7) % 7
        let day = off + 7 * (k - 1)
        if day >= ml { return -1 }
        return f + day
    }
    let last = f + ml - 1
    let back = (last % 7 - w + 7) % 7
    let j = -k
    let res = last - back - 7 * (j - 1)
    if res < f { return -1 }
    return res
}

# number of weekdays (Mon..Fri) among ordinals 0..x
fn wcount(x: int) -> int {
    let q = (x + 1) // 7
    let r = (x + 1) % 7
    if r > 5 { r = 5 }
    return q * 5 + r
}

fn all_digits(s: str) -> bool {
    for c in s {
        if c < "0" or c > "9" { return false }
    }
    return true
}

fn digits_value(s: str) -> int {
    let v = 0
    for c in s {
        v = v * 10 + ord(c) - 48
    }
    return v
}

fn parse_date(s: str) -> [int] {
    if len(s) != 10 { return [] }
    if s[4] != "-" or s[7] != "-" { return [] }
    let ys = s[0:4]
    let ms = s[5:7]
    let ds = s[8:10]
    if not (all_digits(ys) and all_digits(ms) and all_digits(ds)) { return [] }
    let y = digits_value(ys)
    let m = digits_value(ms)
    let d = digits_value(ds)
    if y < 1 or m < 1 or m > 12 { return [] }
    if d < 1 or d > dim(y, m) { return [] }
    return [y, m, d]
}

fn parse_month(s: str) -> [int] {
    if len(s) != 7 { return [] }
    if s[4] != "-" { return [] }
    let ys = s[0:4]
    let ms = s[5:7]
    if not (all_digits(ys) and all_digits(ms)) { return [] }
    let y = digits_value(ys)
    let m = digits_value(ms)
    if y < 1 or m < 1 or m > 12 { return [] }
    return [y, m]
}

fn parse_week(s: str) -> [int] {
    if len(s) != 10 { return [] }
    if s[4] != "-" or s[5] != "W" or s[8] != "-" { return [] }
    let ys = s[0:4]
    let ws = s[6:8]
    let ds = s[9:10]
    if not (all_digits(ys) and all_digits(ws) and all_digits(ds)) { return [] }
    let y = digits_value(ys)
    let w = digits_value(ws)
    let d = digits_value(ds)
    if y < 1 { return [] }
    if w < 1 or w > weeks_in(y) { return [] }
    if d < 1 or d > 7 { return [] }
    return [y, w, d]
}

fn parse_num(s: str) -> [int] {
    let body = s
    let neg = false
    if s.startswith("-") {
        neg = true
        body = s[1:]
    }
    if len(body) < 1 or len(body) > 7 { return [] }
    if not all_digits(body) { return [] }
    let v = digits_value(body)
    if neg { v = -v }
    return [v]
}

fn wd_index(s: str) -> int {
    let names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    let i = 0
    while i < 7 {
        if names[i] == s { return i }
        i += 1
    }
    return -1
}

fn handle(toks: [str], hols: {int}) -> str {
    let cmd = toks[0]
    let n = len(toks) - 1

    if cmd == "valid" {
        if n != 1 { return "ERROR bad query" }
        if len(parse_date(toks[1])) == 0 { return "NO" }
        return "YES"
    }

    if cmd == "weekday" {
        if n != 1 { return "ERROR bad query" }
        let a = parse_date(toks[1])
        if len(a) == 0 { return "ERROR invalid date" }
        let names = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
        return names[ord_of(a[0], a[1], a[2]) % 7]
    }

    if cmd == "add" {
        if n != 2 { return "ERROR bad query" }
        let a = parse_date(toks[1])
        if len(a) == 0 { return "ERROR invalid date" }
        let k = parse_num(toks[2])
        if len(k) == 0 { return "ERROR bad number" }
        let r = ord_of(a[0], a[1], a[2]) + k[0]
        if r < 0 or r > maxord() { return "ERROR out of range" }
        return dstr(r)
    }

    if cmd == "diff" {
        if n != 2 { return "ERROR bad query" }
        let a = parse_date(toks[1])
        if len(a) == 0 { return "ERROR invalid date" }
        let b = parse_date(toks[2])
        if len(b) == 0 { return "ERROR invalid date" }
        return str(ord_of(b[0], b[1], b[2]) - ord_of(a[0], a[1], a[2]))
    }

    if cmd == "addmonths" {
        if n != 2 { return "ERROR bad query" }
        let a = parse_date(toks[1])
        if len(a) == 0 { return "ERROR invalid date" }
        let k = parse_num(toks[2])
        if len(k) == 0 { return "ERROR bad number" }
        let total = a[0] * 12 + (a[1] - 1) + k[0]
        let ny = total // 12
        let nm = total % 12 + 1
        if ny < 1 or ny > 9999 { return "ERROR out of range" }
        let nd = a[2]
        if nd > dim(ny, nm) { nd = dim(ny, nm) }
        return fmt_date(ny, nm, nd)
    }

    if cmd == "isoweek" {
        if n != 1 { return "ERROR bad query" }
        let a = parse_date(toks[1])
        if len(a) == 0 { return "ERROR invalid date" }
        let r = iso_of(ord_of(a[0], a[1], a[2]))
        let iy = r[0]
        let iw = r[1]
        let idd = r[2]
        return f"{iy:04d}-W{iw:02d}-{idd}"
    }

    if cmd == "fromiso" {
        if n != 1 { return "ERROR bad query" }
        let w = parse_week(toks[1])
        if len(w) == 0 { return "ERROR invalid date" }
        let o = iso_to_ord(w[0], w[1], w[2])
        if o < 0 or o > maxord() { return "ERROR out of range" }
        return dstr(o)
    }

    if cmd == "nth" {
        if n != 3 { return "ERROR bad query" }
        let kstrs = ["1", "2", "3", "4", "5", "-1", "-2", "-3", "-4", "-5"]
        if toks[1] not in kstrs { return "ERROR bad number" }
        let k = parse_num(toks[1])[0]
        let w = wd_index(toks[2])
        if w < 0 { return "ERROR bad weekday" }
        let m = parse_month(toks[3])
        if len(m) == 0 { return "ERROR invalid date" }
        let r = nth_day(k, w, m[0], m[1])
        if r < 0 { return "NONE" }
        return dstr(r)
    }

    if cmd == "workdays" {
        if n != 2 { return "ERROR bad query" }
        let a = parse_date(toks[1])
        if len(a) == 0 { return "ERROR invalid date" }
        let b = parse_date(toks[2])
        if len(b) == 0 { return "ERROR invalid date" }
        let x = ord_of(a[0], a[1], a[2])
        let y = ord_of(b[0], b[1], b[2])
        let lo = x
        let hi = y
        if y < x {
            lo = y
            hi = x
        }
        let cnt = wcount(hi) - wcount(lo - 1)
        for h in hols {
            if h >= lo and h <= hi and h % 7 < 5 {
                cnt -= 1
            }
        }
        return str(cnt)
    }

    if cmd == "holiday" {
        if n != 1 { return "ERROR bad query" }
        let a = parse_date(toks[1])
        if len(a) == 0 { return "ERROR invalid date" }
        hols.add(ord_of(a[0], a[1], a[2]))
        return "OK"
    }

    return "ERROR bad query"
}

fn main() {
    let hols: {int} = set()
    for line in read_lines() {
        let toks = line.split()
        if len(toks) == 0 { continue }
        print(handle(toks, hols))
    }
}
```