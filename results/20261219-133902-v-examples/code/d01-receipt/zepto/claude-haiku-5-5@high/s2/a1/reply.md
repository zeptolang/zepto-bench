```zepto
# Receipt printer: aligned item lines, a dashed rule, then discount, adjustment and total.

# Insert thousands separators into a non-negative integer.
fn group(n: int) -> str {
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

# Money format: units with two decimals, grouped, with a leading "-" if negative.
fn money(c: int) -> str {
    let a = c if c >= 0 else -c
    let units = a // 100
    let cents = a % 100
    let s = group(units)
    if c < 0 {
        s = "-" + s
    }
    let frac = f"{cents:02d}"
    return s + "." + frac
}

# A summary line: label at the left edge, amount at the right edge (width 50).
fn summary(label: str, amt: str) -> str {
    let pad = 50 - len(label) - len(amt)
    return label + " " * pad + amt
}

fn main() {
    let lines = read_lines()
    let n = int(lines[0].strip())
    let out: [str] = []
    let sub = 0
    for i in range(n) {
        let line = lines[i + 1].strip()
        let parts = line.split(" ")
        let qty = int(parts[0])
        let price = int(parts[1])
        let name = " ".join(parts[2:])
        let total = qty * price
        sub += total
        if len(name) > 18 {
            name = name[0:17] + "~"
        }
        let price_s = money(price)
        let total_s = money(total)
        out.append(f"{name:<18}{qty:>5}{price_s:>11}{total_s:>16}")
    }
    let last = lines[n + 1].split()
    let D = int(last[0])
    let A = int(last[1])

    for line in out {
        print(line)
    }
    print("-" * 50)

    # Discount: D percent of the subtotal, rounded half away from zero.
    let num = sub * D
    let a = num if num >= 0 else -num
    let q = (a + 50) // 100
    let d = q if num >= 0 else -q

    print(summary("Subtotal", money(sub)))
    if D != 0 {
        let dlabel = "Discount " + str(D) + "%"
        print(summary(dlabel, money(-d)))
    }
    let sign = "+" if A >= 0 else "-"
    let adj_amt = money(A if A >= 0 else -A)
    print(summary("Adjustment", sign + adj_amt))
    let total = sub - d + A
    print(summary("TOTAL", money(total)))
}
```