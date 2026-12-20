```zepto
# Receipt printer: reads items and prints an aligned receipt.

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

fn money(c: int) -> str {
    let neg = c < 0
    let a = abs(c)
    let u = a // 100
    let f = a % 100
    let fs = str(f)
    if f < 10 {
        fs = "0" + fs
    }
    let s = group(u) + "." + fs
    if neg {
        return "-" + s
    }
    return s
}

fn summary(label: str, amt: str) -> str {
    let gap = 50 - len(label) - len(amt)
    if gap < 1 {
        gap = 1
    }
    return label + " " * gap + amt
}

fn main() {
    let lines = read_lines()
    let n = int(lines[0].strip())
    let subtotal = 0
    for i in range(n) {
        let parts = lines[i + 1].split(" ")
        let qty = int(parts[0])
        let price = int(parts[1])
        let name = " ".join(parts[2:]).strip()
        let total = qty * price
        subtotal += total
        let nm = name
        if len(name) > 18 {
            nm = name[0:17] + "~"
        }
        let line = nm.ljust(18) + str(qty).rjust(5) + money(price).rjust(11) + money(total).rjust(16)
        print(line)
    }
    print("-" * 50)

    let header = lines[n + 1].strip().split()
    let d = int(header[0])
    let adj = int(header[1])

    print(summary("Subtotal", money(subtotal)))

    let a = abs(subtotal) * d
    let r = (a + 50) // 100
    if subtotal < 0 {
        r = -r
    }
    let discount = r
    if d != 0 {
        print(summary("Discount " + str(d) + "%", money(-discount)))
    }

    let sign = "+"
    if adj < 0 {
        sign = "-"
    }
    print(summary("Adjustment", sign + money(abs(adj))))

    let total = subtotal - discount + adj
    print(summary("TOTAL", money(total)))
}
```