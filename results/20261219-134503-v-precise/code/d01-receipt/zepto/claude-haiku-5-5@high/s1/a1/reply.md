```zepto
# Receipt printer: prints items, subtotal, discount, adjustment and total.

fn money(c: int) -> str {
    let neg = c < 0
    let a = abs(c)
    let units = a // 100
    let cents = a % 100
    let s = f"{units:,}.{cents:02d}"
    if neg {
        return "-" + s
    }
    return s
}

fn summary_line(label: str, amt: str) -> str {
    let pad = 50 - len(label) - len(amt)
    let spaces = " " * pad
    return label + spaces + amt
}

fn main() {
    let lines = read_lines()
    let n = int(lines[0].strip())
    let out: [str] = []
    let sub = 0

    for i in range(n) {
        let line = lines[i + 1].strip()
        let parts = line.split(" ", 2)
        let qty = int(parts[0])
        let price = int(parts[1])
        let name = parts[2]
        let t = qty * price
        sub += t
        let shown = name
        if len(name) > 18 {
            shown = name[0:17] + "~"
        }
        let name_col = f"{shown:<18}"
        let qty_col = f"{qty:>5}"
        let price_m = money(price)
        let price_col = f"{price_m:>11}"
        let total_m = money(t)
        let total_col = f"{total_m:>16}"
        out.append(name_col + qty_col + price_col + total_col)
    }

    let last = lines[n + 1].split()
    let disc_pct = int(last[0])
    let adj = int(last[1])

    # Discount: disc_pct percent of subtotal, rounded half away from zero.
    let a = abs(sub) * disc_pct
    let d = (a + 50) // 100
    if sub < 0 {
        d = -d
    }

    out.append("-" * 50)
    let sub_m = money(sub)
    out.append(summary_line("Subtotal", sub_m))

    if disc_pct != 0 {
        let label = f"Discount {disc_pct}%"
        let dm = money(-d)
        out.append(summary_line(label, dm))
    }

    let adj_s = money(adj)
    if adj >= 0 {
        adj_s = "+" + adj_s
    }
    out.append(summary_line("Adjustment", adj_s))

    let total = sub - d + adj
    let total_s = money(total)
    out.append(summary_line("TOTAL", total_s))

    for line in out {
        print(line)
    }
}
```