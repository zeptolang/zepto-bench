```zepto
# Receipt printer: aligned item rows, a dashed rule, and summary lines.

fn group(n: int) -> str {
    # Insert a comma between every group of three digits (n >= 0).
    let s = str(n)
    let out = ""
    let count = 0
    let i = len(s) - 1
    while i >= 0 {
        out = s[i] + out
        count += 1
        if count % 3 == 0 and i > 0 {
            out = "," + out
        }
        i -= 1
    }
    return out
}

fn money(c: int) -> str {
    # Money format: units with two decimals, grouped, leading '-' if negative.
    let a = abs(c)
    let body = group(a // 100) + "." + str(a % 100).zfill(2)
    if c < 0 {
        return "-" + body
    }
    return body
}

fn summary(label: str, amt: str) -> str {
    return label.ljust(50 - len(amt)) + amt
}

fn main() {
    let lines = read_lines()
    let n = int(lines[0].strip())
    let sub = 0
    for i in range(n) {
        let line = lines[1 + i].strip()
        let qend = line.find(" ")
        let qty = int(line[0:qend])
        let rest = line[qend + 1:]
        let pend = rest.find(" ")
        let price = int(rest[0:pend])
        let name = rest[pend + 1:]

        let shown = name
        if len(name) > 18 {
            shown = name[0:17] + "~"
        }
        let total = qty * price
        sub += total
        let row = shown.ljust(18) + str(qty).rjust(5) + money(price).rjust(11) + money(total).rjust(16)
        print(row)
    }

    print("-" * 50)

    # Discount: D percent of subtotal, rounded half away from zero.
    let parts = lines[n + 1].strip().split()
    let d = int(parts[0])
    let adj = int(parts[1])

    let q = abs(sub * d)
    let r = q // 100
    if q % 100 >= 50 {
        r += 1
    }
    let disc = r
    if sub < 0 {
        disc = -r
    }

    print(summary("Subtotal", money(sub)))
    if d != 0 {
        print(summary("Discount " + str(d) + "%", money(-disc)))
    }
    let adj_str = "+" + money(adj)
    if adj < 0 {
        adj_str = money(adj)
    }
    print(summary("Adjustment", adj_str))

    let total = sub - disc + adj
    print(summary("TOTAL", money(total)))
}
```