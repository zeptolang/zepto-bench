```zepto
# Receipt printer

fn money(c: int) -> str {
    let a = abs(c)
    let units = a // 100
    let cents = a % 100
    let s = str(units)
    let res = ""
    let k = 0
    let i = len(s) - 1
    while i >= 0 {
        if k > 0 and k % 3 == 0 {
            res = "," + res
        }
        res = s[i] + res
        k += 1
        i -= 1
    }
    let body = f"{res}.{cents:02d}"
    if c < 0 {
        return "-" + body
    }
    return body
}

fn summary(label: str, amt: str) -> str {
    return label.ljust(50 - len(amt)) + amt
}

fn main() {
    let lines = [l for l in read_lines() if l.strip() != ""]
    let n = int(lines[0].strip())
    let subtotal = 0
    for i in range(1, n + 1) {
        let parts = lines[i].split(" ", 2)
        let qty = int(parts[0])
        let price = int(parts[1])
        let name = parts[2]
        let total = qty * price
        subtotal += total
        let shown = name
        if len(name) > 18 {
            shown = name[0:17] + "~"
        }
        let pm = money(price)
        let tm = money(total)
        print(f"{shown:<18}{qty:>5}{pm:>11}{tm:>16}")
    }
    print("-" * 50)
    let last = lines[n + 1].split()
    let d = int(last[0])
    let adj = int(last[1])
    print(summary("Subtotal", money(subtotal)))
    let disc = 0
    if d != 0 {
        let num = subtotal * d
        let a = abs(num)
        let r = (a + 50) // 100
        if num < 0 {
            disc = -r
        } else {
            disc = r
        }
        let label = f"Discount {d}%"
        print(summary(label, money(-disc)))
    }
    let adjs = if adj >= 0 { "+" + money(adj) } else { money(adj) }
    print(summary("Adjustment", adjs))
    let grand = subtotal - disc + adj
    print(summary("TOTAL", money(grand)))
}
```