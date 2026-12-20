The program reads the items and the final `D A` line, prints each item row in fixed-width columns, then the separator and the summary lines. Money is handled in integer cents, and the discount is rounded half away from zero using integer arithmetic. I haven't compiled or run it.

```zepto
fn money(c: int) -> str {
    let neg = c < 0
    let a = abs(c)
    let units = str(a // 100)
    let frac = str(a % 100).zfill(2)
    let n = len(units)
    let g = ""
    for i in range(n) {
        if i > 0 and (n - i) % 3 == 0 {
            g += ","
        }
        g += units[i]
    }
    let sign = ""
    if neg {
        sign = "-"
    }
    return sign + g + "." + frac
}

fn summary(label: str, amt: str) -> str {
    let pad = 50 - len(label) - len(amt)
    return label + " " * pad + amt
}

fn main() {
    let lines = read_lines()
    let n = int(lines[0].strip())
    let sub = 0
    for i in range(n) {
        let line = lines[i + 1].strip()
        let p1 = line.find(" ")
        let qty = int(line[0:p1])
        let rest = line[p1 + 1:len(line)]
        let p2 = rest.find(" ")
        let price = int(rest[0:p2])
        let name = rest[p2 + 1:len(rest)]
        let lt = qty * price
        sub += lt
        let nm = name
        if len(nm) > 18 {
            nm = nm[0:17] + "~"
        }
        print(nm.ljust(18) + str(qty).rjust(5) + money(price).rjust(11) + money(lt).rjust(16))
    }
    print("-" * 50)

    let t = lines[n + 1].split()
    let d = int(t[0])
    let a = int(t[1])

    print(summary("Subtotal", money(sub)))

    let disc = 0
    if d != 0 {
        let num = sub * d
        let neg = num < 0
        let an = abs(num)
        let q = an // 100
        if (an % 100) * 2 >= 100 {
            q += 1
        }
        disc = q
        if neg {
            disc = -q
        }
        print(summary("Discount " + str(d) + "%", money(-disc)))
    }

    let adj = money(a)
    if a >= 0 {
        adj = "+" + money(a)
    }
    print(summary("Adjustment", adj))

    let total = sub - disc + a
    print(summary("TOTAL", money(total)))
}
```