import sys


class Bad(Exception):
    pass


def parse_address(s: str) -> int:
    parts = s.split(".")
    if len(parts) != 4:
        raise Bad("bad address")
    v = 0
    for p in parts:
        if not (1 <= len(p) <= 3 and all("0" <= c <= "9" for c in p)) or (len(p) > 1 and p[0] == "0") or int(p) > 255:
            raise Bad("bad address")
        v = v * 256 + int(p)
    return v


def mask(length: int) -> int:
    return (0xFFFFFFFF << (32 - length)) & 0xFFFFFFFF


def parse_network(s: str):
    x, slash, y = s.partition("/")
    if not slash or not y or not all("0" <= c <= "9" for c in y):
        raise Bad("bad network")
    a = parse_address(x)
    if (len(y) > 1 and y[0] == "0") or int(y) > 32:
        raise Bad("bad length")
    n = int(y)
    if a & ~mask(n):
        raise Bad("host bits set")
    return a, n


def show(a: int, n: int) -> str:
    return f"{a >> 24}.{a >> 16 & 255}.{a >> 8 & 255}.{a & 255}/{n}"


def solve(data: str) -> str:
    routes = [{} for _ in range(33)]
    out = []
    for line in data.split("\n"):
        if not line:
            continue
        cmd, *arg = line.split(" ")
        try:
            if cmd == "list":
                rows = sorted((a, n, hop) for n, t in enumerate(routes) for a, hop in t.items())
                out.extend(f"{show(a, n)} {hop}" for a, n, hop in rows)
                out.append(f"total {len(rows)}")
            elif cmd == "get":
                a = parse_address(arg[0])
                for n in range(32, -1, -1):
                    hop = routes[n].get(a & mask(n))
                    if hop is not None:
                        out.append(f"{show(a & mask(n), n)} {hop}")
                        break
                else:
                    out.append("unreachable")
            else:
                a, n = parse_network(arg[0])
                if cmd == "add":
                    if a in routes[n]:
                        out.append(f"replaced {routes[n][a]}")
                    routes[n][a] = arg[1]
                elif a not in routes[n]:
                    out.append("no route")
                elif cmd == "del":
                    del routes[n][a]
                elif n == 32:
                    out.append("cannot split")
                else:
                    hop = routes[n].pop(a)
                    routes[n + 1].setdefault(a, hop)
                    routes[n + 1].setdefault(a | 1 << (31 - n), hop)
        except Bad as e:
            out.append(str(e))
    return "".join(x + "\n" for x in out)


if __name__ == "__main__":
    sys.stdout.write(solve(sys.stdin.read()))
