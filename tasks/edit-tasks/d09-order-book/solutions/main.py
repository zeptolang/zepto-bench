# Second solution, written from the statement only. No price levels: one sorted list of orders per side.
import bisect
import sys

info = {}  # id -> dict
books = {"buy": [], "sell": []}  # sorted lists of (key price, time, id); the best order is first
waiting = []
trades = []
clock = 0


def sgn(side):
    return 1 if side == "sell" else -1


def other(side):
    return "buy" if side == "sell" else "sell"


def accepts(o, limit, price):
    """Would order o with this limit (None: any) trade at price?"""
    if limit is None:
        return True
    return price <= limit if o["side"] == "buy" else price >= limit


def unbook(o):
    b = books[o["side"]]
    i = bisect.bisect_left(b, (sgn(o["side"]) * o["price"], o["time"], o["id"]))
    assert b[i][2] == o["id"]
    b.pop(i)


def fill(o):
    """moves as much as allowed from the hidden to the visible part, as the newest order of the book"""
    global clock
    whole = o["rem"] + o["hidden"]
    o["rem"] = min(whole, o["top"] or whole)
    o["hidden"] = whole - o["rem"]
    clock += 1
    o["time"] = clock
    bisect.insort(books[o["side"]], (sgn(o["side"]) * o["price"], clock, o["id"]))


def run(o, limit, final):
    b = books[other(o["side"])]
    while o["rem"] > 0 and b:
        m = info[b[0][2]]
        if not accepts(o, limit, m["price"]):
            break
        q = min(o["rem"], m["rem"])
        pair = (o["id"], m["id"]) if o["side"] == "buy" else (m["id"], o["id"])
        print("trade", *pair, q, m["price"])
        trades.append((q, m["price"]))
        for x in (o, m):
            x["rem"] -= q
            x["done"] += q
        if m["rem"] == 0:
            b.pop(0)
            if m["hidden"]:
                fill(m)
            else:
                m["state"] = "filled"
    if o["rem"] == 0:
        o["state"] = "filled"
    elif final == "open":
        print("open", o["id"], o["rem"])
        o.update(state="open", price=limit)
        fill(o)
    else:
        o["state"] = "cancelled"
        print("expired", o["id"], o["rem"])


def do(cmd, a):
    if cmd in ("buy", "sell"):
        oid, qty = a[0], int(a[1])
        limit = None if a[2] == "market" else int(a[2])
        flag = a[3] if len(a) >= 4 else None
        if oid in info:
            return print("reject", oid, "duplicate")
        o = dict(id=oid, side=cmd, rem=qty, done=0, state="cancelled", hidden=0, top=int(a[4]) if flag == "show" else 0)
        opposite = [info[x[2]] for x in books[other(cmd)]] if flag == "fok" else [info[x[2]] for x in books[other(cmd)][:1]]
        if flag == "post" and opposite and accepts(o, limit, opposite[0]["price"]):
            return print("reject", oid, "would trade")
        info[oid] = o
        if flag == "fok" and sum(m["rem"] + m["hidden"] for m in opposite if accepts(o, limit, m["price"])) < qty:
            return print("killed", oid)
        run(o, limit, "expired" if limit is None or flag == "ioc" else "open")
    elif cmd in ("stopbuy", "stopsell"):
        if a[0] in info:
            return print("reject", a[0], "duplicate")
        info[a[0]] = dict(id=a[0], side=cmd[4:], rem=int(a[1]), done=0, state="pending", hidden=0, top=0, trigger=int(a[2]))
        waiting.append(a[0])
        print("pending", a[0])
    elif cmd in ("cancel", "reduce", "reprice"):
        o = info.get(a[0])
        if not o or o["state"] in ("filled", "cancelled"):
            return print("reject", a[0], "not active")
        if cmd == "reprice":
            if o["state"] == "pending":
                return print("reject", a[0], "is a stop")
            unbook(o)
            o["rem"] += o.pop("hidden")
            o["hidden"] = 0
            return run(o, int(a[1]), "open")
        if cmd == "reduce" and int(a[1]) < o["rem"] + o["hidden"]:
            first = min(o["hidden"], int(a[1]))
            o["hidden"] -= first
            o["rem"] -= int(a[1]) - first
            return print("reduced", a[0], o["rem"] + o["hidden"])
        if o["state"] == "open":
            unbook(o)
        else:
            waiting.remove(a[0])
        o["state"] = "cancelled"
        print("cancelled", a[0], o["rem"] + o["hidden"])
    elif cmd == "order":
        o = info.get(a[0])
        if not o:
            return print("reject", a[0], "unknown")
        print("order", a[0], o["state"], "filled", o["done"], "remaining", o["rem"] + o["hidden"] if o["state"] in ("open", "pending") else 0)
    elif cmd == "book":
        for side in ("sell", "buy"):
            levels = {}
            for _, _, oid in books[side]:
                o = info[oid]
                lv = levels.setdefault(o["price"], [0, 0])
                lv[0] += o["rem"]
                lv[1] += 1
            best = sorted(levels, reverse=side == "buy")[: int(a[0])]
            for p in sorted(best, reverse=True):
                print(side[0].upper(), p, *levels[p])
            if not best:
                print(side[0].upper(), "-")
    else:
        v = sum(q for q, _ in trades)
        x = sum(q * p for q, p in trades)
        avg = "-"
        if v:
            whole, rest = divmod(x, v)
            f = 0
            rest *= 10000
            f, rest = divmod(rest, v)
            if 2 * rest >= v:
                f += 1
            if f == 10000:
                whole, f = whole + 1, 0
            avg = f"{whole}." + str(f).rjust(4, "0")
        print("trades", len(trades), "volume", v, "notional", x, "last", trades[-1][1] if trades else "-", "vwap", avg)


def main():
    for line in sys.stdin:
        t = line.split()
        if not t:
            continue
        do(t[0], t[1:])
        while trades:
            last = trades[-1][1]
            hit = [i for i in waiting if (last >= info[i]["trigger"] if info[i]["side"] == "buy" else last <= info[i]["trigger"])]
            if not hit:
                break
            waiting.remove(hit[0])
            print("triggered", hit[0])
            run(info[hit[0]], None, "expired")


main()
