```zepto
# Route table: an IPv4 router's routing table with add, del, get, split and list.

fn all_digits(s: str) -> bool {
    if len(s) == 0 { return false }
    for c in s {
        if c < "0" or c > "9" { return false }
    }
    return true
}

fn parse_addr(s: str) -> int? {
    let parts = s.split(".")
    if len(parts) != 4 { return none }
    let v = 0
    for p in parts {
        if not all_digits(p) or len(p) > 3 { return none }
        if len(p) > 1 and p[0] == "0" { return none }
        let o = int(p)
        if o > 255 { return none }
        v = v * 256 + o
    }
    return v
}

fn host_mask(l: int) -> int {
    return (1 << (32 - l)) - 1
}

fn net_mask(l: int) -> int {
    return 4294967295 - host_mask(l)
}

fn fmt_addr(v: int) -> str {
    let a = v // 16777216
    let b = (v // 65536) % 256
    let c = (v // 256) % 256
    let d = v % 256
    return f"{a}.{b}.{c}.{d}"
}

# Returns (error message, address, length). The error message is "" when the network is valid.
fn check_net(s: str) -> (str, int, int) {
    let parts = s.split("/")
    if len(parts) != 2 or not all_digits(parts[1]) {
        return ("bad network", 0, 0)
    }
    let a = parse_addr(parts[0])
    if a == none {
        return ("bad address", 0, 0)
    }
    let y = parts[1]
    if (len(y) > 1 and y[0] == "0") or len(y) > 2 {
        return ("bad length", 0, 0)
    }
    let l = int(y)
    if l > 32 {
        return ("bad length", 0, 0)
    }
    let addr = a!
    if (addr & host_mask(l)) != 0 {
        return ("host bits set", 0, 0)
    }
    return ("", addr, l)
}

fn main() {
    let routes: {(int, int): str} = {}
    for line in read_lines() {
        let t = line.split(" ")
        let cmd = t[0]
        if cmd == "add" {
            let err, a, l = check_net(t[1])
            if err != "" {
                print(err)
            } else {
                let key = (a, l)
                if key in routes {
                    print(f"replaced {routes[key]}")
                }
                routes[key] = t[2]
            }
        } elif cmd == "del" {
            let err, a, l = check_net(t[1])
            if err != "" {
                print(err)
            } elif (a, l) not in routes {
                print("no route")
            } else {
                routes.pop((a, l))
            }
        } elif cmd == "get" {
            let p = parse_addr(t[1])
            if p == none {
                print("bad address")
            } else {
                let addr = p!
                let answer = "unreachable"
                for i in range(33) {
                    let l = 32 - i
                    let na = addr & net_mask(l)
                    if (na, l) in routes {
                        answer = f"{fmt_addr(na)}/{l} {routes[(na, l)]}"
                        break
                    }
                }
                print(answer)
            }
        } elif cmd == "split" {
            let err, a, l = check_net(t[1])
            if err != "" {
                print(err)
            } elif (a, l) not in routes {
                print("no route")
            } elif l == 32 {
                print("cannot split")
            } else {
                let hop = routes[(a, l)]
                routes.pop((a, l))
                let nl = l + 1
                if (a, nl) not in routes {
                    routes[(a, nl)] = hop
                }
                let b = a + (1 << (31 - l))
                if (b, nl) not in routes {
                    routes[(b, nl)] = hop
                }
            }
        } elif cmd == "list" {
            for a, l in sorted(routes.keys()) {
                print(f"{fmt_addr(a)}/{l} {routes[(a, l)]}")
            }
            print(f"total {len(routes)}")
        }
    }
}
```