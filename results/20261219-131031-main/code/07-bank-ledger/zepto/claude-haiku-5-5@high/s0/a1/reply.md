```zepto
# Bank ledger: exact decimal money kept as integer cents.

fn parse_amt(s: str) -> int {
    # Returns the amount in cents, or -1 if the amount is invalid or not greater than zero.
    let parts = s.split(".")
    if len(parts) > 2 {
        return -1
    }
    let ip = parts[0]
    if len(ip) < 1 or len(ip) > 15 {
        return -1
    }
    for c in ip {
        if c < "0" or c > "9" {
            return -1
        }
    }
    let cents = int(ip) * 100
    if len(parts) == 2 {
        let fp = parts[1]
        if len(fp) < 1 or len(fp) > 2 {
            return -1
        }
        for c in fp {
            if c < "0" or c > "9" {
                return -1
            }
        }
        if len(fp) == 1 {
            cents += int(fp) * 10
        } else {
            cents += int(fp)
        }
    }
    if cents <= 0 {
        return -1
    }
    return cents
}

fn process(accts: {str: int}, t: [str]) -> str {
    let cmd = t[0]
    let n = len(t)
    if cmd == "OPEN" and n == 2 {
        let name = t[1]
        if name in accts {
            return "ERR account exists"
        }
        accts[name] = 0
        return "OK"
    }
    if cmd == "DEPOSIT" and n == 3 {
        let a = parse_amt(t[2])
        if a < 0 {
            return "ERR invalid amount"
        }
        let name = t[1]
        if name not in accts {
            return "ERR no such account"
        }
        accts[name] = accts[name] + a
        return "OK"
    }
    if cmd == "WITHDRAW" and n == 3 {
        let a = parse_amt(t[2])
        if a < 0 {
            return "ERR invalid amount"
        }
        let name = t[1]
        if name not in accts {
            return "ERR no such account"
        }
        let bal = accts[name]
        if a > bal {
            return "ERR insufficient funds"
        }
        accts[name] = bal - a
        return "OK"
    }
    if cmd == "TRANSFER" and n == 4 {
        let a = parse_amt(t[3])
        if a < 0 {
            return "ERR invalid amount"
        }
        let src = t[1]
        let dst = t[2]
        if src not in accts {
            return "ERR no such account"
        }
        if dst not in accts {
            return "ERR no such account"
        }
        if src == dst {
            return "ERR same account"
        }
        let bal = accts[src]
        if a > bal {
            return "ERR insufficient funds"
        }
        accts[src] = bal - a
        accts[dst] = accts[dst] + a
        return "OK"
    }
    return "ERR bad command"
}

fn main() {
    let accts: {str: int} = {}
    for line in read_lines() {
        let t = line.split()
        if len(t) == 0 {
            continue
        }
        print(process(accts, t))
    }
    print("BALANCES")
    let keys = accts.keys()
    keys.sort()
    for k in keys {
        let c = accts[k]
        print(f"{k} {c // 100}.{c % 100:02d}")
    }
}
```