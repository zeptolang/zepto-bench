This reads the item lines with `read_lines()`, splits each on its first two spaces, and computes the totals in integer cents. The discount rounds half away from zero using integer arithmetic. I checked the arithmetic by hand against the example output but have not compiled or run the program.

```zepto
fn fmt(c: int) -> str {
    let neg = c < 0
    let a = abs(c)
    let units = a // 100
    let frac = a % 100
    let s = str(units)
    let n = len(s)
    let grouped = ""
    for i in range(n) {
        if i > 0 and (n - i) % 3 == 0 {
            grouped += ","
        }
        grouped += s[i]
    }
    let body = f"{grouped}.{frac:02d}"
    if neg {
        return "-" + body
    }
    return body
}

fn main() {
    let lines = read_lines()
    let n = int(lines[0].strip())
    let out: [str] = []
    let subtotal = 0
    for i in range(1, n + 1) {
        let s = lines[i]
        let sp1 = s.find(" ")
        let qty = int(s[0:sp1])
        let rest = s[sp1 + 1:]
        let sp2 = rest.find(" ")
        let price = int(rest[0:sp2])
        let name = rest[sp2 + 1:]
        let line_total = qty * price
        subtotal += line_total
        let nm = name
        if len(nm) > 18 {
            nm = nm[0:17] + "~"
        }
        out.append(nm.ljust(18) + str(qty).rjust(5) + fmt(price).rjust(11) + fmt(line_total).rjust(16))
    }
    let last = lines[n + 1].split()
    let d_pct = int(last[0])
    let adj = int(last[1])

    out.append("-" * 50)

    let num = subtotal * d_pct
    let disc = 0
    if num >= 0 {
        disc = (num + 50) // 100
    } else {
        disc = -((-num + 50) // 100)
    }

    let label = "Subtotal"
    out.append(label + fmt(subtotal).rjust(50 - len(label)))

    if d_pct != 0 {
        label = f"Discount {d_pct}%"
        out.append(label + fmt(-disc).rjust(50 - len(label)))
    }

    label = "Adjustment"
    let adj_str = ""
    if adj >= 0 {
        adj_str = "+" + fmt(adj)
    } else {
        adj_str = fmt(adj)
    }
    out.append(label + adj_str.rjust(50 - len(label)))

    let total = subtotal - disc + adj
    label = "TOTAL"
    out.append(label + fmt(total).rjust(50 - len(label)))

    for line in out {
        print(line)
    }
}
```