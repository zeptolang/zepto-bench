```zepto
# Receipt printer: aligned item lines, a dashed rule, and summary lines.

fn group(n: int) -> str {
    let parts: [str] = []
    let x = n
    while x >= 1000 {
        let r = x % 1000
        parts.append(f"{r:03d}")
        x = x // 1000
    }
    parts.append(str(x))
    parts.reverse()
    return ",".join(parts)
}

fn money(c: int) -> str {
    let a = abs(c)
    let u = a // 100
    let f = a % 100
    let s = group(u) + "." + f"{f:02d}"
    if c < 0 {
        return "-" + s
    }
    return s
}

fn summary(label: str, amt: str) -> str {
    let pad = 50 - len(label) - len(amt)
    if pad < 1 {
        return label + " " + amt
    }
    return label + " " * pad + amt
}

fn main() {
    let lines = read_lines()
    let n = int(lines[0].strip())
    let out: [str] = []
    let subtotal = 0
    for i in range(n) {
        let line = lines[i + 1]
        let sp1 = line.find(" ")
        let qty = int(line[:sp1])
        let rest = line[sp1 + 1:]
        let sp2 = rest.find(" ")
        let price = int(rest[:sp2])
        let name = rest[sp2 + 1:]
        let total = qty * price
        subtotal += total
        let shown = name
        if len(name) > 18 {
            shown = name[:17] + "~"
        }
        let row = shown.ljust(18) + str(qty).rjust(5) + money(price).rjust(11) + money(total).rjust(16)
        out.append(row)
    }
    out.append("-" * 50)

    let dl = lines[n + 1].split()
    let d = int(dl[0])
    let adj = int(dl[1])

    out.append(summary("Subtotal", money(subtotal)))

    let a = abs(subtotal) * d
    let q = a // 100
    if a % 100 >= 50 {
        q += 1
    }
    let disc = q
    if subtotal < 0 {
        disc = -q
    }
    if d != 0 {
        out.append(summary(f"Discount {d}%", money(-disc)))
    }

    let adj_s = money(adj)
    if adj >= 0 {
        adj_s = "+" + money(adj)
    }
    out.append(summary("Adjustment", adj_s))

    let total_amt = subtotal - disc + adj
    out.append(summary("TOTAL", money(total_amt)))

    for row in out {
        print(row)
    }
}
```