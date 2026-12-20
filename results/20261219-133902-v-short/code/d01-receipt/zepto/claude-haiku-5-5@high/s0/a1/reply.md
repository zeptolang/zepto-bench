```zepto
# Receipt printer: fixed-width columns, money formatting with comma groups,
# and summary lines (subtotal, discount, adjustment, total).

fn group(n: int) -> str {
    # n is non-negative; insert commas between groups of three digits
    let s = str(n)
    let out = ""
    let count = 0
    let i = len(s) - 1
    while i >= 0 {
        out = s[i:i + 1] + out
        count += 1
        if count % 3 == 0 and i > 0 {
            out = "," + out
        }
        i -= 1
    }
    return out
}

fn money(n: int) -> str {
    # amount in cents -> units with two decimals, commas, leading "-" if negative
    let a = n
    if n < 0 {
        a = -n
    }
    let units = a // 100
    let c = a % 100
    let body = group(units) + "." + f"{c:02d}"
    if n < 0 {
        return "-" + body
    }
    return body
}

fn round_div100(num: int) -> int {
    # divide by 100, rounding half away from zero
    if num >= 0 {
        return (num + 50) // 100
    }
    return -((-num + 50) // 100)
}

fn summary(label: str, amt: str) -> str {
    let pad = 50 - len(label) - len(amt)
    return label + (" " * pad) + amt
}

fn main() {
    let lines = read_lines()
    let n = int(lines[0].strip())
    let out: [str] = []
    let subtotal = 0

    for i in range(n) {
        let parts = lines[i + 1].strip().split(" ")
        let qty = int(parts[0])
        let price = int(parts[1])
        let name = " ".join(parts[2:])
        let total = qty * price
        subtotal += total

        if len(name) > 18 {
            name = name[0:17] + "~"
        }
        let price_s = money(price)
        let total_s = money(total)
        let row = f"{name:<18}{qty:>5}{price_s:>11}{total_s:>16}"
        out.append(row)
    }

    out.append("-" * 50)

    let last = lines[n + 1].strip().split(" ")
    let disc_pct = int(last[0])
    let adj = int(last[1])

    let disc = round_div100(subtotal * disc_pct)
    let total_amt = subtotal - disc + adj

    out.append(summary("Subtotal", money(subtotal)))
    if disc_pct != 0 {
        out.append(summary("Discount " + str(disc_pct) + "%", money(-disc)))
    }
    let adj_s = ""
    if adj >= 0 {
        adj_s = "+" + money(adj)
    } else {
        adj_s = money(adj)
    }
    out.append(summary("Adjustment", adj_s))
    out.append(summary("TOTAL", money(total_amt)))

    for line in out {
        print(line)
    }
}
```