```zepto
# Bank ledger: exact decimal money kept as integer cents.

# Parse an amount into cents. Returns none if it is invalid or not greater than zero.
fn parse_amount(s: str) -> int? {
    let parts = s.split(".")
    if len(parts) > 2 { return none }
    let ip = parts[0]
    if len(ip) < 1 or len(ip) > 15 { return none }
    if not ip.isdigit() { return none }
    let cents = int(ip) * 100
    if len(parts) == 2 {
        let fp = parts[1]
        if len(fp) < 1 or len(fp) > 2 { return none }
        if not fp.isdigit() { return none }
        let f = int(fp)
        if len(fp) == 1 { f = f * 10 }
        cents = cents + f
    }
    if cents <= 0 { return none }
    return cents
}

# Format cents as "whole.frac" with exactly two decimals.
fn fmt(c: int) -> str {
    let whole = c // 100
    let frac = c % 100
    return f"{whole}.{frac:02d}"
}

# Apply one command given its tokens; returns the result line.
fn process(t: [str], acc: {str: int}) -> str {
    let cmd = t[0]
    if cmd == "OPEN" {
        if len(t) != 2 { return "ERR bad command" }
        if t[1] in acc { return "ERR account exists" }
        acc[t[1]] = 0
        return "OK"
    }
    if cmd == "DEPOSIT" {
        if len(t) != 3 { return "ERR bad command" }
        let amt = parse_amount(t[2])
        if amt == none { return "ERR invalid amount" }
        if t[1] not in acc { return "ERR no such account" }
        acc[t[1]] = acc[t[1]] + amt
        return "OK"
    }
    if cmd == "WITHDRAW" {
        if len(t) != 3 { return "ERR bad command" }
        let amt = parse_amount(t[2])
        if amt == none { return "ERR invalid amount" }
        if t[1] not in acc { return "ERR no such account" }
        if acc[t[1]] < amt { return "ERR insufficient funds" }
        acc[t[1]] = acc[t[1]] - amt
        return "OK"
    }
    if cmd == "TRANSFER" {
        if len(t) != 4 { return "ERR bad command" }
        let amt = parse_amount(t[3])
        if amt == none { return "ERR invalid amount" }
        if t[1] not in acc { return "ERR no such account" }
        if t[2] not in acc { return "ERR no such account" }
        if t[1] == t[2] { return "ERR same account" }
        if acc[t[1]] < amt { return "ERR insufficient funds" }
        acc[t[1]] = acc[t[1]] - amt
        acc[t[2]] = acc[t[2]] + amt
        return "OK"
    }
    return "ERR bad command"
}

fn main() {
    let acc: {str: int} = {}
    for line in read_lines() {
        let t = line.split()
        if len(t) > 0 {
            print(process(t, acc))
        }
    }
    print("BALANCES")
    let names = sorted(acc.keys())
    for n in names {
        print(f"{n} {fmt(acc[n])}")
    }
}
```