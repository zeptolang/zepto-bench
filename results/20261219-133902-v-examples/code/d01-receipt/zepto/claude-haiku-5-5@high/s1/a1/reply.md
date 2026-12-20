```zepto
# Receipt printer: aligned item lines, money formatting, discount and adjustment summary.

fn fmt(c: int) -> str {
    let neg = c < 0
    let a = c
    if neg { a = -c }
    let ip = str(a // 100)
    let frac = a % 100
    let out = ""
    let L = len(ip)
    for i in range(L) {
        if i > 0 and (L - i) % 3 == 0 { out += "," }
        out += ip[i]
    }
    let sign = ""
    if neg { sign = "-" }
    return sign + out + "." + f"{frac:02d}"
}

fn line2(label: str, amt: str) -> str {
    let pad = 50 - len(label) - len(amt)
    return label + " " * pad + amt
}

fn main() {
    let lines = read_lines()
    let n = int(lines[0].strip())
    let subtotal = 0
    for i in range(n) {
        let parts = lines[i + 1].split(" ")
        let qty = int(parts[0])
        let price = int(parts[1])
        let name = " ".join(parts[2:])
        let total = qty * price
        subtotal += total
        let shown = name
        if len(name) > 18 { shown = name[0:17] + "~" }
        let pf = fmt(price)
        let tf = fmt(total)
        print(f"{shown:<18}{qty:>5}{pf:>11}{tf:>16}")
    }
    print("-" * 50)

    let rest = lines[n + 1].split()
    let D = int(rest[0])
    let A = int(rest[1])

    let num = subtotal * D
    let a = num
    if a < 0 { a = -a }
    let q = a // 100
    if a % 100 >= 50 { q += 1 }
    let d = q
    if num < 0 { d = -q }

    print(line2("Subtotal", fmt(subtotal)))
    if D != 0 {
        print(line2(f"Discount {D}%", fmt(-d)))
    }
    let asign = "+"
    let aa = A
    if A < 0 {
        asign = "-"
        aa = -A
    }
    print(line2("Adjustment", asign + fmt(aa)))
    let total = subtotal - d + A
    print(line2("TOTAL", fmt(total)))
}
```