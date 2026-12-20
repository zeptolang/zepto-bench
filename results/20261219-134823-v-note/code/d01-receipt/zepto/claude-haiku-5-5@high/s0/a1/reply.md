```zepto
# Receipt printer: fixed-width item lines, subtotal, percentage discount and adjustment.

fn money(c: int) -> str {
    let neg = c < 0
    let a = abs(c)
    let units = a // 100
    let cents = a % 100
    let digits = str(units)
    let chars: [str] = []
    let cnt = 0
    let i = len(digits) - 1
    while i >= 0 {
        if cnt > 0 and cnt % 3 == 0 {
            chars.append(",")
        }
        chars.append(digits[i])
        cnt += 1
        i -= 1
    }
    chars.reverse()
    let frac = f"{cents:02d}"
    let s = "".join(chars) + "." + frac
    if neg {
        return "-" + s
    }
    return s
}

fn pad_line(label: str, amt: str) -> str {
    let pad = 50 - len(label) - len(amt)
    return label + " " * pad + amt
}

fn main() {
    let lines = read_lines()
    let n = int(lines[0].strip())
    let subtotal = 0
    for i in range(n) {
        let line = lines[i + 1].rstrip()
        let p1 = line.find(" ")
        let qty = int(line[:p1])
        let rest = line[p1 + 1:]
        let p2 = rest.find(" ")
        let price = int(rest[:p2])
        let name = rest[p2 + 1:]
        if len(name) > 18 {
            name = name[:17] + "~"
        }
        let total = qty * price
        subtotal += total
        let pm = money(price)
        let tm = money(total)
        print(f"{name:<18}{qty:>5}{pm:>11}{tm:>16}")
    }
    print("-" * 50)
    let last = lines[n + 1].split()
    let d = int(last[0])
    let a = int(last[1])
    let num = subtotal * d
    let disc = (num + 50) // 100
    if num < 0 {
        disc = -((-num + 50) // 100)
    }
    print(pad_line("Subtotal", money(subtotal)))
    if d != 0 {
        let label = f"Discount {d}%"
        print(pad_line(label, money(-disc)))
    }
    let adj = money(a)
    if a >= 0 {
        adj = "+" + adj
    }
    print(pad_line("Adjustment", adj))
    let total = subtotal - disc + a
    print(pad_line("TOTAL", money(total)))
}
```