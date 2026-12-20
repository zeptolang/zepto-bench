```zepto
struct Item { name: str, qty: int, price: int }

fn money(c: int) -> str {
    let neg = c < 0
    let a = abs(c)
    let s = str(a // 100)
    let cents = a % 100
    let out = ""
    let nd = len(s)
    for i in range(nd) {
        if i > 0 and (nd - i) % 3 == 0 {
            out += ","
        }
        out += s[i]
    }
    let r = out + "." + f"{cents:02d}"
    if neg {
        return "-" + r
    }
    return r
}

fn line2(label: str, amt: str) -> str {
    let pad = 50 - len(label) - len(amt)
    return label + " " * pad + amt
}

fn main() {
    let lines = read_lines()
    let n = int(lines[0].strip())
    let items: [Item] = []
    for i in range(1, n + 1) {
        let line = lines[i].strip()
        let parts = line.split(" ")
        let qty = int(parts[0])
        let price = int(parts[1])
        let name = " ".join(parts[2:])
        items.append(Item(name, qty, price))
    }
    let last = lines[n + 1].split()
    let d = int(last[0])
    let adj = int(last[1])

    let sub = 0
    for it in items {
        let total = it.qty * it.price
        sub += total
        let name = it.name
        let nm = ""
        if len(name) > 18 {
            nm = name[0:17] + "~"
        } else {
            nm = name.ljust(18)
        }
        print(nm + str(it.qty).rjust(5) + money(it.price).rjust(11) + money(total).rjust(16))
    }
    print("-" * 50)
    print(line2("Subtotal", money(sub)))

    let num = sub * d
    let an = abs(num)
    let q = an // 100
    if ((an % 100) * 2) >= 100 {
        q += 1
    }
    let disc = q
    if num < 0 {
        disc = -q
    }
    if d != 0 {
        print(line2("Discount " + str(d) + "%", money(-disc)))
    }
    let adjs = ""
    if adj >= 0 {
        adjs = "+" + money(adj)
    } else {
        adjs = money(adj)
    }
    print(line2("Adjustment", adjs))
    let tot = sub - disc + adj
    print(line2("TOTAL", money(tot)))
}
```