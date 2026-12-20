This program stores routes in a map keyed by `(network address, length)`. A lookup masks the address for each length from 32 down to 0 and returns the first match. `list` sorts the keys by `addr * 64 + len`, which gives the required order. I have not compiled or run it.

```zepto
let routes: {(int, int): str} = {}

fn all_digits(s: str) -> bool {
    if s == "" { return false }
    for c in s {
        if not c.isdigit() { return false }
    }
    return true
}

fn parse_addr(s: str) -> int? {
    let p = s.split(".")
    if len(p) != 4 { return none }
    let v = 0
    for part in p {
        if not all_digits(part) or len(part) > 3 { return none }
        if len(part) > 1 and part[0] == "0" { return none }
        let n = int(part)
        if n > 255 { return none }
        v = v * 256 + n
    }
    return v
}

fn parse_net(s: str) -> (str, int, int) {
    let p = s.split("/")
    if len(p) != 2 { return ("bad network", 0, 0) }
    let xs = p[0]
    let ys = p[1]
    if not all_digits(ys) { return ("bad network", 0, 0) }
    let a = parse_addr(xs)
    if a == none { return ("bad address", 0, 0) }
    if len(ys) > 2 or (len(ys) > 1 and ys[0] == "0") { return ("bad length", 0, 0) }
    let n = int(ys)
    if n > 32 { return ("bad length", 0, 0) }
    let addr = a!
    let hostmask = (1 << (32 - n)) - 1
    if (addr & hostmask) != 0 { return ("host bits set", 0, 0) }
    return ("", addr, n)
}

fn mask(l: int) -> int {
    return ((1 << l) - 1) << (32 - l)
}

fn ip_str(a: int) -> str {
    let p = a >> 24
    let q = (a >> 16) & 255
    let r = (a >> 8) & 255
    let s = a & 255
    return f"{p}.{q}.{r}.{s}"
}

fn best(a: int) -> int {
    let l = 32
    while l >= 0 {
        let key = (a & mask(l), l)
        if key in routes { return l }
        l -= 1
    }
    return -1
}

fn main() {
    for line in read_lines() {
        let parts = line.split(" ")
        let cmd = parts[0]
        if cmd == "add" {
            let err, a, n = parse_net(parts[1])
            if err != "" {
                print(err)
            } else {
                let key = (a, n)
                if key in routes {
                    let old = routes[key]
                    print(f"replaced {old}")
                }
                routes[key] = parts[2]
            }
        } elif cmd == "del" {
            let err, a, n = parse_net(parts[1])
            if err != "" {
                print(err)
            } else {
                let key = (a, n)
                if key in routes {
                    routes.pop(key)
                } else {
                    print("no route")
                }
            }
        } elif cmd == "get" {
            let a = parse_addr(parts[1])
            if a == none {
                print("bad address")
            } else {
                let v = a!
                let l = best(v)
                if l < 0 {
                    print("unreachable")
                } else {
                    let net = v & mask(l)
                    let hop = routes[(net, l)]
                    let ns = ip_str(net)
                    print(f"{ns}/{l} {hop}")
                }
            }
        } elif cmd == "split" {
            let err, a, n = parse_net(parts[1])
            if err != "" {
                print(err)
            } else {
                let key = (a, n)
                if not (key in routes) {
                    print("no route")
                } elif n == 32 {
                    print("cannot split")
                } else {
                    let hop = routes.pop(key)
                    let half = n + 1
                    let hi = a + (1 << (31 - n))
                    if not ((a, half) in routes) {
                        routes[(a, half)] = hop
                    }
                    if not ((hi, half) in routes) {
                        routes[(hi, half)] = hop
                    }
                }
            }
        } elif cmd == "list" {
            let ks = routes.keys()
            ks.sort(key=k => k[0] * 64 + k[1])
            for k in ks {
                let ns = ip_str(k[0])
                let hop = routes[k]
                print(f"{ns}/{k[1]} {hop}")
            }
            print(f"total {len(ks)}")
        }
    }
}
```