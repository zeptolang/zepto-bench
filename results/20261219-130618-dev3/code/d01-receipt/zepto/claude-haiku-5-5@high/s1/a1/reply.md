```zepto
fn money(c: int) -> str {
    let neg = c < 0
    let a = abs(c)
    let units = a // 100
    let cents = a % 100
    let t = str(units)
    let parts: [str] = []
    while len(t) > 3 {
        parts.append(t[len(t) - 3:])
        t = t[0:len(t) - 3]
    }
    parts.append(t)
    parts.reverse()
    let cs = str(cents)
    if cents < 10 {
        cs = "0" + cs
    }
    let r = ",".join(parts) + "." + cs
    if neg {
        r = "-" + r
    }
    return r
}

fn padr(s: str, w: int) -> str {
    let k = w - len(s)
    if k <= 0 {
        return s
    }
    return s + " " * k
}

fn padl(s: str, w: int) -> str {
    let k = w - len(s)
    if k <= 0 {
        return s
    }
    return " " * k + s
}

fn sumline(label: str, amt: str) -> str {
    let k = 50 - len(label) - len(amt)
    if k < 1 {
        return label + " " + amt
    }
    return label + " " * k + amt
}

fn main() {
    let lines = read_lines()
    let n = int(lines[0].strip())
    let subtotal = 0
    let out: [str] = []
    for i in range(n) {
        let line = lines[i + 1].strip()
        let p = line.find(" ")
        let qty = int(line[0:p])
        let rest = line[p + 1:]
        let q = rest.find(" ")
        let price = int(rest[0:q])
        let name = rest[q + 1:]
        let total = qty * price
        subtotal += total
        let nm = name
        if len(name) > 18 {
            nm = name[0:17] + "~"
        }
        out.append(padr(nm, 18) + padl(str(qty), 5) + padl(money(price), 11) + padl(money(total), 16))
    }
    out.append("-" * 50)
    out.append(sumline("Subtotal", money(subtotal)))

    let parts = lines[n + 1].split()
    let D = int(parts[0])
    let A = int(parts[1])

    let d = 0
    if D != 0 {
        let a = abs(subtotal) * D
        d = (a + 50) // 100
        if subtotal < 0 {
            d = -d
        }
        out.append(sumline("Discount " + str(D) + "%", money(-d)))
    }

    let asign = "+"
    if A < 0 {
        asign = "-"
    }
    out.append(sumline("Adjustment", asign + money(abs(A))))

    let total_amt = subtotal - d + A
    out.append(sumline("TOTAL", money(total_amt)))

    for l in out {
        print(l)
    }
}
```