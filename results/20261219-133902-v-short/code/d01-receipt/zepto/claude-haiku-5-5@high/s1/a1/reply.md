```zepto
# Receipt printer: reads items and a discount/adjustment line, prints an aligned receipt.

fn find_space(s: str, start: int) -> int {
    let k = start
    while k < len(s) {
        if s[k] == " " {
            return k
        }
        k += 1
    }
    return -1
}

# Inserts a comma between every group of three digits of a non-negative integer.
fn group(n: int) -> str {
    let d = str(n)
    let out = ""
    let L = len(d)
    for i in range(L) {
        if i > 0 and (L - i) % 3 == 0 {
            out += ","
        }
        out += d[i]
    }
    return out
}

# Money format for an amount in cents.
fn money(c: int) -> str {
    let a = c
    if c < 0 {
        a = -c
    }
    let units = a // 100
    let cents = a % 100
    let body = f"{group(units)}.{cents:02d}"
    if c < 0 {
        return "-" + body
    }
    return body
}

# A summary row: label at the left edge, amount at the right edge, 50 wide.
fn row(label: str, amt: str) -> str {
    let spaces = 50 - len(label) - len(amt)
    return label + " " * spaces + amt
}

fn main() {
    let lines = read_lines()
    let n = int(lines[0])
    let subtotal = 0
    for idx in range(n) {
        let line = lines[idx + 1]
        let i = find_space(line, 0)
        let qty = int(line[0:i])
        let j = find_space(line, i + 1)
        let price = int(line[i + 1:j])
        let name = line[j + 1:]
        let total = qty * price
        subtotal += total
        let shown = name
        if len(name) > 18 {
            shown = name[0:17] + "~"
        }
        let c1 = f"{shown:<18}"
        let c2 = f"{qty:>5}"
        let c3 = f"{money(price):>11}"
        let c4 = f"{money(total):>16}"
        print(c1 + c2 + c3 + c4)
    }
    print("-" * 50)

    let tail = lines[n + 1].strip()
    let k = find_space(tail, 0)
    let D = int(tail[0:k])
    let A = int(tail[k + 1:])

    # Discount: D percent of subtotal, rounded half away from zero.
    let num = D * subtotal
    let disc = 0
    if num >= 0 {
        disc = (num + 50) // 100
    } else {
        disc = -((-num + 50) // 100)
    }

    print(row("Subtotal", money(subtotal)))
    if D != 0 {
        print(row(f"Discount {D}%", money(-disc)))
    }
    let sign = "+"
    let av = A
    if A < 0 {
        sign = "-"
        av = -A
    }
    print(row("Adjustment", sign + money(av)))
    let tot = subtotal - disc + A
    print(row("TOTAL", money(tot)))
}
```