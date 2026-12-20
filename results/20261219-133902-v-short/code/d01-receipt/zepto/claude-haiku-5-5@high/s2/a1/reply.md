```zepto
# Receipt printer: fixed-width item lines, money formatting, and summary.

fn pad_left(s: str, w: int) -> str {
    let r = s
    while len(r) < w {
        r = " " + r
    }
    return r
}

fn pad_right(s: str, w: int) -> str {
    let r = s
    while len(r) < w {
        r = r + " "
    }
    return r
}

# Format an amount in cents as units with two decimals and comma grouping.
fn fmt(c: int) -> str {
    let neg = c < 0
    let a = c
    if neg {
        a = -c
    }
    let units = a // 100
    let cents = a % 100
    let s = str(units)
    let g = ""
    let cnt = 0
    let i = len(s) - 1
    while i >= 0 {
        if cnt > 0 {
            if cnt % 3 == 0 {
                g = "," + g
            }
        }
        g = s[i:i + 1] + g
        cnt += 1
        i -= 1
    }
    let cs = str(cents)
    if cents < 10 {
        cs = "0" + cs
    }
    let out = g + "." + cs
    if neg {
        out = "-" + out
    }
    return out
}

fn main() {
    let lines = read_lines()
    let n = int(lines[0].strip())

    let names: [str] = []
    let qtys: [int] = []
    let prices: [int] = []
    let totals: [int] = []
    let subtotal = 0

    for i in range(n) {
        let line = lines[i + 1].strip()
        let parts = line.split(" ")
        let qty = int(parts[0])
        let price = int(parts[1])
        let name = parts[2]
        for j in range(3, len(parts)) {
            name = name + " " + parts[j]
        }
        let total = qty * price
        subtotal += total
        names.append(name)
        qtys.append(qty)
        prices.append(price)
        totals.append(total)
    }

    let last = lines[n + 1].strip().split(" ")
    let D = int(last[0])
    let A = int(last[1])

    # Discount: D percent of subtotal, rounded half away from zero.
    let disc = 0
    if subtotal >= 0 {
        disc = (subtotal * D + 50) // 100
    } else {
        disc = -((-subtotal * D + 50) // 100)
    }

    let total = subtotal - disc + A

    for k in range(n) {
        let nm = names[k]
        if len(nm) > 18 {
            nm = nm[0:17] + "~"
        }
        print(pad_right(nm, 18) + pad_left(str(qtys[k]), 5) + pad_left(fmt(prices[k]), 11) + pad_left(fmt(totals[k]), 16))
    }

    print("-" * 50)

    print("Subtotal" + pad_left(fmt(subtotal), 42))

    if D != 0 {
        let lab = "Discount " + str(D) + "%"
        print(lab + pad_left(fmt(-disc), 50 - len(lab)))
    }

    let adj = fmt(A)
    if A >= 0 {
        adj = "+" + adj
    }
    print("Adjustment" + pad_left(adj, 40))

    print("TOTAL" + pad_left(fmt(total), 45))
}
```