```zepto
# Bank ledger: exact decimal money kept as integer cents.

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
        if len(fp) == 1 {
            cents += int(fp) * 10
        } else {
            cents += int(fp)
        }
    }
    if cents <= 0 { return none }
    return cents
}

fn main() {
    let balances: {str: int} = {}
    for line in read_lines() {
        let t = line.split()
        if len(t) == 0 { continue }
        let cmd = t[0]
        if cmd == "OPEN" and len(t) == 2 {
            let name = t[1]
            if name in balances {
                print("ERR account exists")
            } else {
                balances[name] = 0
                print("OK")
            }
        } elif cmd == "DEPOSIT" and len(t) == 3 {
            let amt = parse_amount(t[2]) ?? 0
            if amt == 0 {
                print("ERR invalid amount")
            } elif not (t[1] in balances) {
                print("ERR no such account")
            } else {
                let name = t[1]
                let bal = balances[name]
                balances[name] = bal + amt
                print("OK")
            }
        } elif cmd == "WITHDRAW" and len(t) == 3 {
            let amt = parse_amount(t[2]) ?? 0
            if amt == 0 {
                print("ERR invalid amount")
            } elif not (t[1] in balances) {
                print("ERR no such account")
            } else {
                let name = t[1]
                let bal = balances[name]
                if amt > bal {
                    print("ERR insufficient funds")
                } else {
                    balances[name] = bal - amt
                    print("OK")
                }
            }
        } elif cmd == "TRANSFER" and len(t) == 4 {
            let src = t[1]
            let dst = t[2]
            let amt = parse_amount(t[3]) ?? 0
            if amt == 0 {
                print("ERR invalid amount")
            } elif not (src in balances) or not (dst in balances) {
                print("ERR no such account")
            } elif src == dst {
                print("ERR same account")
            } else {
                let sb = balances[src]
                if amt > sb {
                    print("ERR insufficient funds")
                } else {
                    let db = balances[dst]
                    balances[src] = sb - amt
                    balances[dst] = db + amt
                    print("OK")
                }
            }
        } else {
            print("ERR bad command")
        }
    }
    print("BALANCES")
    let names = balances.keys()
    names.sort()
    for n in names {
        let b = balances[n]
        print(f"{n} {b // 100}.{b % 100:02d}")
    }
}
```