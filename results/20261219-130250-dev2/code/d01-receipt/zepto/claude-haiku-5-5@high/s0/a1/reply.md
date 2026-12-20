```zepto
# Receipt printer

fn group(n: int) -> str {
    let s = str(n)
    let out = ""
    let cnt = 0
    let i = len(s) - 1
    while i >= 0 {
        if cnt > 0 and cnt % 3 == 0 {
            out = "," + out
        }
        out = s[i] + out
        cnt += 1
        i -= 1
    }
    return out
}

fn money(c: int) -> str {
    let a = abs(c)
    let units = a // 100
    let cents = a % 100
    let sign = ""
    if c < 0 {
        sign = "-"
    }
    return sign + group(units) + "." + f"{cents:02d}"
}

fn summary(label: str, amt: str) -> str {
    return label + " " * (50 - len(label) - len(amt)) + amt
}

fn main() {
    let lines: [str] = []
    for l in read_lines() {
        let t = l.strip()
        if t != "" {
            lines.append(t)
        }
    }
    let n = int(lines[0])
    let subtotal = 0
    for i in range(n) {
        let line = lines[1 + i]
        let p1 = line.find(" ")
        let qty = int(line[0:p1])
        let rest = line[p1 + 1:len(line)]
        let p2 = rest.find(" ")
        let price = int(rest[0:p2])
        let name = rest[p2 + 1:len(rest)]
        let total = qty * price
        subtotal += total
        let display = name
        if len(name) > 18 {
            display = name[0:17] + "~"
        }
        let row = display.ljust(18) + str(qty).rjust(5) + money(price).rjust(11) + money(total).rjust(16)
        print(row)
    }
    print("-" * 50)

    let last = lines[1 + n]
    let parts = last.split()
    let d = int(parts[0])
    let a = int(parts[1])

    let num = subtotal * d
    let disc = 0
    if num >= 0 {
        disc = (num + 50) // 100
    } else {
        disc = -((-num + 50) // 100)
    }
    let total_amt = subtotal - disc + a

    print(summary("Subtotal", money(subtotal)))
    if d != 0 {
        print(summary(f"Discount {d}%", money(-disc)))
    }
    let asign = ""
    if a >= 0 {
        asign = "+"
    }
    print(summary("Adjustment", asign + money(a)))
    print(summary("TOTAL", money(total_amt)))
}
```