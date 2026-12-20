```zepto
# Receipt printer: aligned item lines, a dash rule, and summary lines
# in a 50-character layout.

# Groups the digits of a non-negative integer with commas.
fn group(n: int) -> str {
    let s = str(n)
    let out = ""
    let cnt = 0
    let i = len(s) - 1
    while i >= 0 {
        out = s[i] + out
        cnt += 1
        if cnt % 3 == 0 and i > 0 {
            out = "," + out
        }
        i -= 1
    }
    return out
}

# Formats an amount in cents as units with two decimals.
fn money(c: int) -> str {
    let a = c
    if c < 0 {
        a = -c
    }
    let ip = group(a // 100)
    let fp = a % 100
    let s = f"{ip}.{fp:02d}"
    if c < 0 {
        return "-" + s
    }
    return s
}

# Label on the left, amount on the right, 50 columns wide.
fn summary(label: str, amt: str) -> str {
    let pad = 50 - len(label) - len(amt)
    return label + " " * pad + amt
}

fn main() {
    let lines = read_lines()
    let n = int(lines[0].strip())
    let subtotal = 0
    for i in range(1, n + 1) {
        let line = lines[i].strip()
        let parts = line.split(" ")
        let qty = int(parts[0])
        let price = int(parts[1])
        let name = " ".join(parts[2:])
        if len(name) > 18 {
            name = name[0:17] + "~"
        }
        let total = qty * price
        subtotal += total
        let price_s = money(price)
        let total_s = money(total)
        print(f"{name:<18}{qty:>5}{price_s:>11}{total_s:>16}")
    }
    print("-" * 50)

    let dparts = lines[n + 1].split()
    let d = int(dparts[0])
    let adj = int(dparts[1])

    let disc = 0
    if d != 0 {
        let x = subtotal
        let neg = x < 0
        if neg {
            x = -x
        }
        let r = (x * d + 50) // 100
        disc = r
        if neg {
            disc = -r
        }
    }

    print(summary("Subtotal", money(subtotal)))
    if d != 0 {
        let label = f"Discount {d}%"
        print(summary(label, money(-disc)))
    }
    let adj_s = money(adj)
    if adj >= 0 {
        adj_s = "+" + adj_s
    }
    print(summary("Adjustment", adj_s))
    let total = subtotal - disc + adj
    print(summary("TOTAL", money(total)))
}
```