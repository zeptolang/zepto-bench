```zepto
# Receipt printer: aligned item lines, a separator, and summary lines.

fn money(c: int) -> str {
    let a = abs(c)
    let units = a // 100
    let cents = a % 100
    let s = f"{units:,}.{cents:02d}"
    if c < 0 {
        return "-" + s
    }
    return s
}

fn pad_line(label: str, amt: str) -> str {
    return label + " " * (50 - len(label) - len(amt)) + amt
}

fn main() {
    let lines = read_lines()
    let n = int(lines[0].strip())
    let out: [str] = []
    let sub = 0

    for i in range(n) {
        let parts = lines[1 + i].strip().split(" ", 2)
        let qty = int(parts[0])
        let price = int(parts[1])
        let name = parts[2]
        let total = qty * price
        sub += total

        let shown = name
        if len(name) > 18 {
            shown = name[0:17] + "~"
        }
        let qty_s = f"{qty:>5}"
        let price_s = money(price)
        let total_s = money(total)
        out.append(shown.ljust(18) + qty_s + f"{price_s:>11}" + f"{total_s:>16}")
    }

    let da = lines[n + 1].strip().split()
    let pct = int(da[0])
    let adj = int(da[1])

    // Discount: pct% of subtotal, rounded half away from zero.
    let mag = abs(sub) * pct
    let disc = (mag + 50) // 100
    if sub < 0 {
        disc = -disc
    }

    let total = sub - disc + adj

    out.append("-" * 50)
    out.append(pad_line("Subtotal", money(sub)))
    if pct != 0 {
        out.append(pad_line(f"Discount {pct}%", money(-disc)))
    }
    let sign = "+"
    if adj < 0 {
        sign = "-"
    }
    out.append(pad_line("Adjustment", sign + money(abs(adj))))
    out.append(pad_line("TOTAL", money(total)))

    for l in out {
        print(l)
    }
}
```