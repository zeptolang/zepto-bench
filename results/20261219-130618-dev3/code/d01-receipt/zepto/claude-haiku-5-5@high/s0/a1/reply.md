```zepto
fn group(n: int) -> str {
    let digits = str(n)
    let res = ""
    let k = 0
    let i = len(digits) - 1
    while i >= 0 {
        res = digits[i] + res
        k += 1
        if k % 3 == 0 and i > 0 {
            res = "," + res
        }
        i -= 1
    }
    return res
}

fn money(c: int) -> str {
    let a = abs(c)
    let units = a // 100
    let cents = a % 100
    let sign = ""
    if c < 0 {
        sign = "-"
    }
    return sign + group(units) + "." + str(cents).zfill(2)
}

fn pad(label: str, amt: str) -> str {
    return label.ljust(50 - len(amt)) + amt
}

fn main() {
    let lines = read_lines()
    let n = int(lines[0].strip())
    let out: [str] = []
    let subtotal = 0
    for i in range(1, n + 1) {
        let item = lines[i]
        let p1 = item.find(" ")
        let qty = int(item[0:p1])
        let rest = item[p1 + 1:]
        let p2 = rest.find(" ")
        let price = int(rest[0:p2])
        let name = rest[p2 + 1:]
        let total = qty * price
        subtotal += total
        let shown = name
        if len(name) > 18 {
            shown = name[0:17] + "~"
        }
        out.append(shown.ljust(18) + str(qty).rjust(5) + money(price).rjust(11) + money(total).rjust(16))
    }
    out.append("-" * 50)
    let tail = lines[n + 1].split()
    let d = int(tail[0])
    let a = int(tail[1])
    out.append(pad("Subtotal", money(subtotal)))
    let disc = 0
    if d != 0 {
        let num = subtotal * d
        let r = (abs(num) + 50) // 100
        if subtotal < 0 {
            disc = -r
        } else {
            disc = r
        }
        out.append(pad("Discount " + str(d) + "%", money(-disc)))
    }
    let adjs = ""
    if a >= 0 {
        adjs = "+" + money(a)
    } else {
        adjs = "-" + money(-a)
    }
    out.append(pad("Adjustment", adjs))
    let grand = subtotal - disc + a
    out.append(pad("TOTAL", money(grand)))
    for l in out {
        print(l)
    }
}
```