```zepto
fn parse_addr(s: str) -> int? {
    let parts = s.split(".")
    if len(parts) != 4 {
        return none
    }
    let v = 0
    for p in parts {
        if len(p) == 0 or len(p) > 3 {
            return none
        }
        if not p.isdigit() {
            return none
        }
        if len(p) > 1 and p[0] == "0" {
            return none
        }
        let n = int(p)
        if n > 255 {
            return none
        }
        v = v * 256 + n
    }
    return v
}

fn mask(l: int) -> int {
    return ((1 << l) - 1) << (32 - l)
}

fn fmt_addr(a: int) -> str {
    return str(a >> 24) + "." + str((a >> 16) & 255) + "." + str((a >> 8) & 255) + "." + str(a & 255)
}

fn parse_net(s: str) -> (str, int, int) {
    let parts = s.split("/")
    if len(parts) != 2 {
        return ("bad network", 0, 0)
    }
    let xs = parts[0]
    let ys = parts[1]
    if len(ys) == 0 or not ys.isdigit() {
        return ("bad network", 0, 0)
    }
    let a = parse_addr(xs)
    if a == none {
        return ("bad address", 0, 0)
    }
    if len(ys) > 1 and ys[0] == "0" {
        return ("bad length", 0, 0)
    }
    if len(ys) > 2 {
        return ("bad length", 0, 0)
    }
    let n = int(ys)
    if n > 32 {
        return ("bad length", 0, 0)
    }
    let host = (1 << (32 - n)) - 1
    let addr = a!
    if (addr & host) != 0 {
        return ("host bits set", 0, 0)
    }
    return ("", addr, n)
}

fn best(routes: {(int, int): str}, v: int) -> int {
    let l = 32
    while l >= 0 {
        let key = (v & mask(l), l)
        if key in routes {
            return l
        }
        l -= 1
    }
    return -1
}

fn main() {
    let routes: {(int, int): str} = {}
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
                    print(f"replaced {routes[key]}")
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
            let ip = parse_addr(parts[1])
            if ip == none {
                print("bad address")
            } else {
                let v = ip!
                let l = best(routes, v)
                if l < 0 {
                    print("unreachable")
                } else {
                    let key = (v & mask(l), l)
                    print(fmt_addr(key[0]) + "/" + str(key[1]) + " " + routes[key])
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
                    let bit = 1 << (31 - n)
                    let k1 = (a, n + 1)
                    let k2 = (a | bit, n + 1)
                    if not (k1 in routes) {
                        routes[k1] = hop
                    }
                    if not (k2 in routes) {
                        routes[k2] = hop
                    }
                }
            }
        } elif cmd == "list" {
            let ks = routes.keys()
            ks.sort()
            for k in ks {
                print(fmt_addr(k[0]) + "/" + str(k[1]) + " " + routes[k])
            }
            print(f"total {len(ks)}")
        }
    }
}
```